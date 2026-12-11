"""K40 Laser Buddy portal; USB output is owned by the separate local worker."""
import asyncio
import base64
import hashlib
import importlib.metadata
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
import worker_client
import ai_control
from egv_export import from_plan as export_egv
from calibration import Calibration, Preset
from machine_config import MachineConfig, CameraConfig, capabilities as accessory_capabilities

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("K40_DATA", ROOT / "data"))
CAMERA = Path(os.environ.get("K40_CAMERA_DIR", DATA))
DATA.mkdir(parents=True, exist_ok=True)
(DATA / "jobs").mkdir(exist_ok=True)
LOCK = threading.RLock()
MAX_UPLOAD = 8 * 1024 * 1024
SIM_SECONDS = float(os.environ.get("K40_SIM_SECONDS", "5"))
RUIDA = None
GCODE = None


def usb_present():
    """Read kernel enumeration only; never open, claim or write the device."""
    for device in Path('/sys/bus/usb/devices').glob('*'):
        try:
            if (device/'idVendor').read_text().strip() == '1a86' and (device/'idProduct').read_text().strip() == '5512':
                return True
        except OSError:
            continue
    return False


def usb_identity():
    """Kernel descriptors only. VID/PID and bus location are not a UUID."""
    for device in Path('/sys/bus/usb/devices').glob('*'):
        def read(name):
            try:return (device/name).read_text().strip()
            except OSError:return None
        if read('idVendor')=='1a86' and read('idProduct')=='5512':
            return {'name':read('product') or 'Lihuiyu Nano CH341 USB bridge',
                    'usb_id':'1a86:5512','serial':read('serial'),
                    'location':device.name,'manufacturer':read('manufacturer')}
    return None


USB_MISSING = 'Laser USB controller not detected. Power on the controller, connect its USB cable to the Pi, then try Online again.'


def db():
    c = sqlite3.connect(DATA / "portal.sqlite3", timeout=10)
    c.row_factory = sqlite3.Row
    return c


def event(c, kind, detail):
    c.execute("INSERT INTO events(ts,kind,detail) VALUES(?,?,?)", (time.time(), kind, detail))
    c.execute("DELETE FROM events WHERE id < (SELECT COALESCE(MAX(id),0)-1000 FROM events)")


def initialize():
    with LOCK, db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY, board TEXT, pwm INTEGER);
        INSERT OR IGNORE INTO config(id,board,pwm) VALUES(1,'M3',1);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,name TEXT,source TEXT,format TEXT,
          sha256 TEXT,bytes INTEGER,board TEXT,state TEXT,created REAL,started REAL,ended REAL,
          summary TEXT,upload_key TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,ts REAL,kind TEXT,detail TEXT);
        CREATE TABLE IF NOT EXISTS calibration(name TEXT PRIMARY KEY,settings TEXT);
        """)
        c.execute('INSERT OR IGNORE INTO calibration VALUES(?,?)',('@active',Calibration().model_dump_json()))
        c.execute('INSERT OR IGNORE INTO calibration VALUES(?,?)',('Rotary — uncalibrated',Calibration(rotary_mode=True).model_dump_json()))
        c.execute('INSERT OR IGNORE INTO calibration VALUES(?,?)',('Flat bed — uncalibrated',Calibration(rotary_mode=False).model_dump_json()))
        if 'mode' not in [r[1] for r in c.execute('PRAGMA table_info(config)')]:
            c.execute("ALTER TABLE config ADD COLUMN mode TEXT NOT NULL DEFAULT 'online'")
        if 'power_control' not in [r[1] for r in c.execute('PRAGMA table_info(config)')]:
            c.execute("ALTER TABLE config ADD COLUMN power_control TEXT NOT NULL DEFAULT 'front_panel'")
        for row in c.execute("SELECT id FROM jobs WHERE state='receiving'").fetchall():
            path=DATA/'jobs'/row[0]
            if path.exists():
                original=path.read_bytes()
                c.execute('UPDATE jobs SET bytes=?,sha256=? WHERE id=?',
                    (len(original),hashlib.sha256(original).hexdigest(),row[0]))
        c.execute("UPDATE jobs SET state='interrupted', ended=? WHERE state IN ('simulating','starting','running','draining','abort_requested','receiving')", (time.time(),))
        c.execute("UPDATE jobs SET state='queued' WHERE state='ready'")
        event(c, "service", "Portal started; uploads are held; hardware actions require the separate worker and explicit Start")


@asynccontextmanager
async def lifespan(app):
    global RUIDA, GCODE
    initialize()
    if os.environ.get('K40_RUIDA_ENABLED', '0') == '1':
        from ruida_bridge import RuidaReceiver, RuidaUDP
        receiver = RuidaReceiver(DATA/'ruida-transfers', receive_ruida, record_event)
        RUIDA = RuidaUDP(receiver, os.environ.get('K40_RUIDA_BIND', '0.0.0.0'))
        RUIDA.start()
    if os.environ.get("K40_GCODE_ENABLED", "0") == "1":
        from gcode_bridge import GcodeTCP
        GCODE = GcodeTCP(begin_stream, append_stream, finish_stream, interrupt_stream,
                         os.environ.get("K40_GCODE_BIND", "0.0.0.0"), homing_notice=dispatch_home_notice)
        GCODE.start()
    monitor = asyncio.create_task(monitor_worker())
    automation = asyncio.create_task(monitor_automation())
    try:
        yield
    finally:
        monitor.cancel()
        automation.cancel()
        if GCODE: GCODE.close()
        GCODE = None
        if RUIDA:
            RUIDA.close()
        RUIDA = None


app = FastAPI(title="K40 Laser Buddy API", version="0.5.0", lifespan=lifespan)
ai_control.install(app,DATA)


def homing_notice():
    rotary=calibration_settings()['active']['rotary_mode']
    if rotary:
        return 'Rotary mode enabled: Y homing blocked. X-only homing is not implemented; no axes moved. Turn off Auto-home on startup.'
    return 'Flat-bed mode selected: normal XY homing requires worker commissioning; no axes moved.'


def dispatch_home_notice():
    try:
        result = request_home()
        return result['message']
    except HTTPException as exc:
        return 'Home not started: '+str(exc.detail)


@app.post('/api/v1/controller/home')
def request_home(normal_xy: bool = False):
    with LOCK, db() as c:
        rotary=json.loads(c.execute("SELECT settings FROM calibration WHERE name='@active'").fetchone()[0])['rotary_mode']
        if rotary and not normal_xy:
            return {'started':False,'mode':'rotary','message':homing_notice()}
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested','receiving')").fetchone():
            raise HTTPException(409,'Controller busy; homing is only available while idle')
        cfg=c.execute('SELECT * FROM config WHERE id=1').fetchone()
        if cfg['mode']!='online':raise HTTPException(409,'Switch Online to home the machine')
        if not usb_present():raise HTTPException(409,USB_MISSING)
        state=worker_client.status()
        if not state.get('homing_enabled'):
            return {'started':False,'mode':'flat_bed','message':homing_notice()}
        jid=str(uuid.uuid4())
        item=store_job(b'IPP','Normal XY homing','Home control','raw',jid,cfg['board'],
                       {'operation':'home','axes':['X','Y']})
        c.execute("UPDATE jobs SET state='starting',started=? WHERE id=?",(time.time(),item['id']))
        event(c,'home',f"Normal XY homing requested: {item['id']}")
    try:
        worker_client.call('/home/'+item['id'],'POST',{'mode':'flat_bed'})
    except Exception as exc:
        with LOCK,db() as c:
            c.execute("UPDATE jobs SET state='fault',ended=? WHERE id=?",(time.time(),item['id']))
            event(c,'fault',f"Homing response uncertain: {exc}; no automatic retry")
        raise HTTPException(409,'Homing response uncertain; check worker status before retrying')
    return {'started':True,'mode':'flat_bed','job_id':item['id'],
            'message':'Normal XY homing started; completion is shown in the portal.'}


def record_event(kind, detail):
    with LOCK, db() as c:
        event(c, kind, detail)


def receive_ruida(content, name, transfer_id, magic, peer):
    with db() as c:
        board = c.execute('SELECT board FROM config WHERE id=1').fetchone()[0]
    summary = {'interpretation': 'Not interpreted', 'translation_required': True,
               'ruida_magic': magic, 'transfer_id': transfer_id, 'peer': peer,
               'warning': 'Received over UDP; held for translation. No motion or laser execution.'}
    return store_job(content, name, 'LightBurn/Ruida UDP', 'rd',
                     'ruida:'+transfer_id, board, summary)['id']


@app.get('/api/v1/connectors')
def connectors():
    return {'ruida': RUIDA.status() if RUIDA else {
                'listening': False, 'mode': 'queue_only', 'hardware_execution': False,
                'data_port': 50200, 'realtime_port': 50207},
            'gcode': GCODE.status() if GCODE else {'listening':False,'port':2323},
            'ai_control':{'enabled':ai_control.settings()['enabled'],'path':'/mcp'},
            'whisperer': {'mode': 'export_upload', 'formats': ['egv', 'raw'],
                         'virtual_usb': False, 'in_application_bridge': False},
            'api': {'version': '0.4.0', 'schema': '/openapi.json', 'docs': '/docs',
                    'upload': '/api/v1/jobs', 'events': '/api/v1/events'},
            'homing': {'enabled': False, 'reason': 'Rotary-aware homing remains a TODO'}}


@app.middleware("http")
async def browser_origin_guard(request: Request, call_next):
    # Basic cross-site browser protection; NOT authentication or Phase 2 security.
    bearer=request.headers.get('authorization','')
    authenticated=ai_control.authenticate(bearer) if bearer else False
    if bearer and not authenticated:
        return Response('Invalid or disabled API access key',status_code=401)
    if request.method in ("POST", "PUT", "DELETE", "PATCH"):
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
            return Response("Cross-origin writes disabled", status_code=403)
        if request.url.path!='/mcp' and not authenticated and request.headers.get("x-k40-client") != "bench-v1":
            return Response("X-K40-Client: bench-v1 required", status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith('/api/v1/') and request.method in ('POST','PUT','DELETE','PATCH'):
        ai_control.audit('authenticated-api' if authenticated else 'portal/lan',
                         request.method+' '+request.url.path,response.status_code)
    return response


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


def job_dict(row):
    j = dict(row)
    j["summary"] = json.loads(j["summary"])
    j.pop("upload_key", None)
    return j


@app.get("/api/v1/controller")
def controller():
    with db() as c:
        present = usb_present()
        cfg = dict(c.execute("SELECT * FROM config WHERE id=1").fetchone())
        active = c.execute("SELECT id,name,started FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone()
    try:
        temperature = int(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
    except OSError:
        temperature = None
    worker = worker_client.status()
    available = worker.get('enabled', False) and not worker.get('fault_latched', False)
    return {"mode": cfg['mode'] if present else 'offline', "requested_mode":cfg['mode'], "execution_available": cfg['mode']=='online' and present and available,
            'worker': worker,
            "mode_status": ('Worker available' if available else 'Hardware worker unavailable or faulted') if cfg['mode']=='online' else 'Disconnected — intake only',
            "usb_enabled": available and present and cfg["mode"]=="online", "hardware_connected": present,
            "connection_message": "Nano USB bridge detected" if present else USB_MISSING,
            "usb_device": usb_identity() if present else None,
            "board_model": cfg["board"], "board_evidence": "user configured",
            "power_control": cfg["power_control"], "pwm_connected_reported": bool(cfg["pwm"]), "pwm_verified": False,
            "meerk40t_version": importlib.metadata.version("meerk40t"),
            "ruida": "queue-only UDP listener" if RUIDA and RUIDA.status()['listening'] else "listener not enabled", "temperature_c": temperature,
            "active": dict(active) if active else None,
            "capabilities": {"egv_upload": True, "offline_parse": True, "simulate": True,
                             "hardware_start": available and present and cfg["mode"]=="online", "jog": False, "pause": False}}


class Profile(BaseModel):
    board_model: Literal["M2", "M3"]
    pwm_connected_reported: bool = False
    power_control: Literal["front_panel", "m3_pwm"] = "front_panel"


class LaserEnable(BaseModel):
    enabled: bool = False


@app.put('/api/v1/controller/laser-enable')
def set_laser_enable(p: LaserEnable):
    with LOCK, db() as c:
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone():
            raise HTTPException(409, 'Use Abort for an active job; laser enable can only change while idle')
        try:
            result = worker_client.call('/laser-enable', 'PUT', {'enabled': p.enabled})
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc))
        event(c, 'laser_enable', f'Software laser permission enabled={p.enabled}')
    return result


class Mode(BaseModel):
    mode: Literal['online', 'offline']


@app.post('/api/v1/controller/check')
def check_connection():
    result = controller()
    result['controller_responding'] = 'not tested by this check'
    with db() as c:
        event(c, 'connection', result['connection_message'])
    return result


@app.put('/api/v1/controller/mode')
def set_mode(p: Mode):
    with LOCK, db() as c:
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone():
            raise HTTPException(409, 'Abort the active simulation before changing mode')
        if p.mode == 'online' and not usb_present():
            raise HTTPException(409, USB_MISSING)
        if p.mode=='online' and worker_client.status().get('stop_latched'):
            try:worker_client.call('/release-stop','POST')
            except Exception as exc:raise HTTPException(409,str(exc))
        c.execute('UPDATE config SET mode=? WHERE id=1', (p.mode,))
        event(c, 'mode', f"Selected {p.mode}; disconnected mode accepts jobs without execution")
    return controller()


@app.put("/api/v1/controller/profile")
def profile(p: Profile):
    if p.power_control == "m3_pwm" and (p.board_model != "M3" or not p.pwm_connected_reported):
        raise HTTPException(422, "M3 PWM control requires an M3 board with PWM capability")
    if p.board_model == "M2" and p.pwm_connected_reported:
        raise HTTPException(422, "M2 profile does not support M3 PWM")
    with LOCK, db() as c:
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone():
            raise HTTPException(409, "Cannot change profile during an active simulation")
        c.execute("UPDATE config SET board=?,pwm=?,power_control=? WHERE id=1", (p.board_model, int(p.pwm_connected_reported), p.power_control))
        event(c, "profile", f"Profile changed to {p.board_model}; hardware behavior unverified")
    return controller()


@app.post("/api/v1/jobs", status_code=201)
async def upload(request: Request, format: Literal["egv", "raw", "rd", "gcode"] = "egv"):
    name = request.headers.get("x-job-name", "Untitled EGV")[:160]
    source = request.headers.get("x-job-source", "API")[:80]
    key = request.headers.get("idempotency-key", "")
    if not key or len(key) > 128:
        raise HTTPException(422, "Idempotency-Key (1-128 characters) required")
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_UPLOAD:
            raise HTTPException(413, "Maximum job size is 8 MiB")
    if not content:
        raise HTTPException(422, "Empty job")
    digest = hashlib.sha256(content).hexdigest()
    with db() as c:
        board = c.execute("SELECT board FROM config WHERE id=1").fetchone()[0]
    # Only exact exports produced on this Pi can recover an execution plan.
    # Never infer trusted packets from arbitrary uploaded EGV/PWM bytes.
    archived = DATA / 'exports' / (digest + '.json')
    if format == 'egv' and archived.exists():
        plan = json.loads(archived.read_bytes())
        if export_egv(plan) != bytes(content):
            raise HTTPException(409, 'Export archive checksum mismatch')
        if plan['board'] != board:
            raise HTTPException(409, 'Export board profile differs from the selected controller')
        plan['source_sha256'] = digest
        plan['format'] = 'egv'
        plan['restored_from_export'] = True
        plan_bytes = json.dumps(plan, separators=(',', ':')).encode()
        brief = {k:v for k,v in plan.items() if k not in ('packets','raw_b64','egv_b64')}
        with LOCK:
            restored = store_job(bytes(content), name, source, format, key, board, {})
            if restored['summary'].get('compiled'):
                return restored
            target = DATA/'jobs'/(restored['id']+'.plan.json')
            temporary = target.with_suffix('.tmp')
            with temporary.open('wb') as out:
                out.write(plan_bytes);out.flush();os.fsync(out.fileno())
            temporary.replace(target)
            summary = dict(compiled=brief, plan_sha256=hashlib.sha256(plan_bytes).hexdigest(),
                           packet_count=len(plan['packets']), restored_from_export=True)
            with db() as c:
                c.execute('UPDATE jobs SET summary=? WHERE id=?', (json.dumps(summary), restored['id']))
                event(c, 'restore', f"Restored exact EGV export {restored['id']}; held for explicit Start")
        return job(restored['id'])
    # Parser gets no USB object. Bound execution time to contain malformed input.
    try:
        if format in ("rd", "gcode"):
            summary = {"interpretation": "Not interpreted", "translation_required": True,
                       "warning": "Ruida bytes stored unchanged. MeerK40t translation and M3 PWM validation pending."}
        else:
            result = await asyncio.to_thread(subprocess.run,
                [sys.executable, str(ROOT / "egv_inspect.py"), board, format], input=bytes(content),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
            summary = json.loads(result.stdout)
            if result.returncode:
                raise ValueError(summary.get("error", "Parser rejected input"))
    except (ValueError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(422, f"Offline interpretation failed: {exc}")
    return store_job(bytes(content), name, source, format, key, board, summary)


def store_job(content, name, source, format, key, board, summary):
    digest = hashlib.sha256(content).hexdigest()
    with LOCK, db() as c:
        old = c.execute("SELECT * FROM jobs WHERE upload_key=?", (key,)).fetchone()
        if old:
            if old["sha256"] != digest or old["format"] != format:
                raise HTTPException(409, "Idempotency key already belongs to different content")
            return job_dict(old)
        if c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] >= 100:
            raise HTTPException(409, "Bench storage limit reached: delete inactive jobs")
        jid = str(uuid.uuid4())
        path = DATA / 'jobs' / jid
        with path.open('xb') as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (jid, name, source, format, digest, len(content), board, "awaiting_translation" if format in ("rd", "gcode") else "queued", time.time(),
                   None, None, json.dumps(summary), key))
        event(c, "upload", f"Received {name}; bytes preserved; no execution")
        return job_dict(c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())


@app.post('/api/v1/jobs/{jid}/inspect')
async def inspect_rd(jid: str):
    j = job(jid)
    if j['format'] != 'rd':
        raise HTTPException(409, 'This action inspects Ruida RD files only')
    original = download(jid).body  # checksum verification before parsing
    args = [sys.executable, str(ROOT/'rd_inspect.py')]
    if 'ruida_magic' in j['summary']:
        args += [str(j['summary']['ruida_magic'])]
    try:
        result = await asyncio.to_thread(subprocess.run, args, input=original,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        summary = json.loads(result.stdout)
        if result.returncode:
            raise ValueError(summary.get('error', 'RD inspection failed'))
    except (ValueError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(422, f'Offline RD inspection failed: {exc}')
    with LOCK, db() as c:
        row = c.execute('SELECT summary FROM jobs WHERE id=?', (jid,)).fetchone()
        if row is None:
            raise HTTPException(404, 'Job removed during inspection')
        merged = dict(json.loads(row[0]), inspection=summary)
        c.execute('UPDATE jobs SET summary=? WHERE id=?', (json.dumps(merged), jid))
        event(c, 'inspection', f'Inspected RD job {jid} offline; still held for Nano translation')
    return job(jid)


@app.get("/api/v1/jobs")
def jobs(compact: bool = False):
    with db() as c:
        items = [job_dict(r) for r in c.execute("SELECT * FROM jobs ORDER BY CASE WHEN state='queued' THEN COALESCE(json_extract(summary,'$.returned_to_queue_at'),0) ELSE 0 END DESC, created DESC")]
    if compact:
        for item in items:
            summary=item['summary']
            small={k:summary[k] for k in ('operation','reprepared_after_run','returned_to_queue_at') if k in summary}
            plan=summary.get('compiled')
            if plan:
                small['compiled']={k:plan[k] for k in ('laser_commands','bounds_mm') if k in plan}
                small['compiled']['prepared']=True
            item['summary']=small
    return items


@app.get("/api/v1/jobs/{jid}")
def job(jid: str):
    with db() as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
    if not row:
        raise HTTPException(404, "Job not found")
    return job_dict(row)


@app.get("/api/v1/jobs/{jid}/download")
def download(jid: str):
    j = job(jid)
    if j['state']=='receiving':raise HTTPException(409,'Transfer still receiving; download after completion or interruption')
    path = DATA / "jobs" / str(uuid.UUID(j["id"]))
    try:
        content = path.read_bytes()
    except OSError:
        raise HTTPException(404, "Cached job bytes are unavailable")
    if hashlib.sha256(content).hexdigest() != j["sha256"]:
        raise HTTPException(409, "Cached job checksum mismatch; download refused")
    name = re.sub(r'[^A-Za-z0-9._ -]', '_', j['name']).strip(' .')[:140] or 'job'
    suffix = {'egv': '.egv', 'raw': '.bin', 'rd': '.rd', 'gcode': '.gcode'}[j['format']]
    if not name.lower().endswith(suffix):
        name += suffix
    return Response(content, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Content-SHA256": j['sha256'], "X-K40-Format": j['format'],
        "X-K40-Board-Profile": j['board']})


def finish_simulation(jid,started):
    time.sleep(SIM_SECONDS)
    with LOCK, db() as c:
        changed = c.execute("UPDATE jobs SET state='simulated', ended=? WHERE id=? AND state='simulating' AND started=?",
                            (time.time(), jid,started)).rowcount
        if changed:
            event(c, "simulation", f"Simulation finished for {jid}; no hardware commands sent")


@app.post("/api/v1/jobs/{jid}/simulate")
def simulate(jid: str):
    with LOCK, db() as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row:
            raise HTTPException(404, "Job not found")
        if c.execute('SELECT mode FROM config WHERE id=1').fetchone()[0] != 'offline':
            raise HTTPException(409, 'Select Offline mode to run simulations')
        if row["format"] in ("rd", "gcode") and not json.loads(row["summary"]).get("compiled"):
            raise HTTPException(409, "Prepare this job before simulation")
        if row["state"] != "queued":
            return job_dict(row)  # Retries never replay a completed/canceled job.
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone():
            raise HTTPException(409, "Another simulation owns the controller")
        board = c.execute("SELECT board FROM config WHERE id=1").fetchone()[0]
        if row["board"] != board:
            raise HTTPException(409, "Job profile differs from current controller profile")
        started=time.time()
        c.execute("UPDATE jobs SET state='simulating',started=?,ended=NULL WHERE id=?", (started, jid))
        event(c, "simulation", f"Started lifecycle simulation: {row['name']} (not a duration estimate)")
    threading.Thread(target=finish_simulation, args=(jid,started), daemon=True).start()
    return job(jid)


class StartConfirmation(BaseModel):
    position_and_setup_confirmed: bool = False


@app.post("/api/v1/jobs/{jid}/start")
def hardware_start(jid: str, confirmation: StartConfirmation = StartConfirmation()):
    worker=worker_client.status()
    if not worker.get('enabled'):
        raise HTTPException(403, 'Hardware worker unavailable')
    if worker.get('fault_latched'):
        raise HTTPException(409, 'Physical recovery required before restarting from the beginning')
    if not confirmation.position_and_setup_confirmed:
        raise HTTPException(409, 'Confirm physical job origin, clearance and machine setup before Start')
    with LOCK, db() as c:
        row=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
        if not row: raise HTTPException(404,'Job not found')
        if row['state']!='queued': raise HTTPException(409,'Only a queued job can start; replay creates a new entry')
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone():
            raise HTTPException(409,'Another job owns the controller')
        cfg=c.execute('SELECT * FROM config WHERE id=1').fetchone()
        if cfg['mode']!='online' or not usb_present(): raise HTTPException(409,USB_MISSING)
        if cfg['board']!=row['board']: raise HTTPException(409,'Controller profile changed')
        summary=json.loads(row['summary'])
        if not summary.get('compiled'): raise HTTPException(409,'Prepare this job before Start')
        plan_bytes=(DATA/'jobs'/(jid+'.plan.json')).read_bytes()
        if hashlib.sha256(plan_bytes).hexdigest()!=summary['plan_sha256']: raise HTTPException(409,'Plan checksum mismatch')
        plan=json.loads(plan_bytes)
        if plan['source_sha256']!=row['sha256'] or hashlib.sha256((DATA/'jobs'/jid).read_bytes()).hexdigest()!=row['sha256']:
            raise HTTPException(409,'Source checksum mismatch')
        if plan['pwm'] and (cfg['board']!='M3' or not cfg['pwm']):raise HTTPException(409,'Prepared job requires M3 PWM capability; prepare again')
        if plan['laser_commands'] and not worker.get('laser_allowed'):
            raise HTTPException(409,'Software laser control is off; enable it explicitly before starting a firing job')
        dangerous=read_machine_config().dangerous_options
        rotary=json.loads(c.execute("SELECT settings FROM calibration WHERE name='@active'").fetchone()[0])['rotary_mode']
        plan['home_before_job']=dangerous.home_before_job_rotary if rotary else dangerous.home_before_job_flatbed
        if plan['home_before_job']:
            event(c,'automation',f'Home before job enabled for {jid}; rotary={rotary}; job waits for normal XY homing')
        plan['execution_token']=str(uuid.uuid4())
        summary['execution_token']=plan['execution_token']
        c.execute("UPDATE jobs SET state='starting',started=?,ended=NULL,summary=? WHERE id=?",(time.time(),json.dumps(summary),jid))
        event(c,'start',f'Explicit Start requested for {jid}')
    try:
        worker_client.call('/start/'+jid,'POST',plan)
    except Exception as exc:
        with LOCK,db() as c:
            c.execute("UPDATE jobs SET state='fault',ended=? WHERE id=?",(time.time(),jid))
            event(c,'fault',f'Start response uncertain for {jid}: {exc}; never auto-replayed')
        raise HTTPException(503,'Worker start failed or response uncertain; check controller status before recovery')
    return job(jid)


@app.post("/api/v1/jobs/{jid}/cancel")
def cancel(jid: str):
    if job(jid)['state'] in ('starting','running','draining','abort_requested'):
        return abort(jid)
    with LOCK, db() as c:
        if not c.execute("SELECT 1 FROM jobs WHERE id=?", (jid,)).fetchone():
            raise HTTPException(404, "Job not found")
        changed = c.execute("UPDATE jobs SET state='canceled',ended=? WHERE id=? AND state IN ('queued','simulating','awaiting_translation')",
                            (time.time(), jid)).rowcount
        if changed:
            event(c, "cancel", f"Canceled bench job {jid}; this is not a hardware stop")
    return job(jid)


@app.post('/api/v1/controller/stop')
def stop_all_jobs():
    # Persist intake-only before requesting worker stop: automation cannot restart.
    with LOCK, db() as c:
        c.execute("UPDATE config SET mode='offline' WHERE id=1")
        rows=c.execute("SELECT id,state FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchall()
        for row in rows:
            if row['state']=='simulating':
                requeue_aborted(c,row['id'],{'state':'aborted','simulation':True,'fault_latched':False})
            else:
                c.execute("UPDATE jobs SET state='abort_requested' WHERE id=?",(row['id'],))
        event(c,'stop','Global software stop requested; live connection disabled')
    try:
        result=worker_client.call('/stop','POST')
    except Exception as exc:
        raise HTTPException(503,'Live connection disabled, but controller stop was not confirmed. Use the physical stop if needed. '+str(exc))
    return {'requested':True,'mode':'offline','worker':result,
            'message':'Stop requested. Live connection disabled; software laser permission off.'}


@app.post("/api/v1/jobs/{jid}/abort")
def abort(jid: str):
    """Abort active job; hardware stop remains unconfirmed until physical check."""
    j=job(jid)
    if j['state'] in ('starting','running','draining','abort_requested'):
        try: result=worker_client.call('/abort/'+jid,'POST')
        except Exception as exc: raise HTTPException(503,'Stop request unconfirmed: '+str(exc))
        with LOCK,db() as c:
            if result['state']=='aborted_unconfirmed':
                requeue_aborted(c,jid,result)
            else:c.execute("UPDATE jobs SET state=? WHERE id=?",(result['state'],jid))
            event(c,'abort',f'Software stop requested for {jid}; physical stop unconfirmed')
        return job(jid)
    with LOCK, db() as c:
        if not c.execute("SELECT 1 FROM jobs WHERE id=?", (jid,)).fetchone():
            raise HTTPException(404, "Job not found")
        if job(jid)['state']=='simulating':
            requeue_aborted(c,jid,{'state':'aborted','fault_latched':False,'simulation':True})
            event(c, "abort", f"Aborted simulation {jid}; no hardware was controlled")
    return job(jid)


def requeue_aborted(c,jid,execution):
    row=c.execute('SELECT summary FROM jobs WHERE id=?',(jid,)).fetchone()
    if not row:return
    summary=json.loads(row[0])
    summary.update(execution=execution,returned_to_queue_at=time.time(),
                   restart_behavior='Start restarts the entire job from its original origin; never resumes a partial stream')
    c.execute("UPDATE jobs SET state='queued',ended=?,summary=? WHERE id=?",
              (time.time(),json.dumps(summary),jid))
    event(c,'queue',f'{jid}: aborted and returned to top of queue; no automatic restart')


@app.delete("/api/v1/jobs/{jid}")
def delete(jid: str):
    with LOCK, db() as c:
        row = c.execute("SELECT state FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row:
            raise HTTPException(404, "Job not found")
        if row[0] in ("simulating","starting","running","draining","abort_requested","receiving"):
            raise HTTPException(409, "Cancel active simulation before deleting")
        c.execute("DELETE FROM jobs WHERE id=?", (jid,))
        # Only use the DB-verified UUID as a filesystem name.
        (DATA / "jobs" / str(uuid.UUID(jid))).unlink(missing_ok=True)
        (DATA / "jobs" / (jid+".plan.json")).unlink(missing_ok=True)
        event(c, "delete", f"Removed bench job {jid}")
    return {"deleted": jid}


@app.get("/api/v1/activity")
def activity():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 50")]


@app.get("/api/v1/events")
async def events(request: Request):
    async def stream():
        while not await request.is_disconnected():
            yield "event: status\ndata: " + json.dumps({"controller": controller(), "camera": camera_status()}) + "\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@app.get("/api/v1/camera/status")
def camera_status():
    configured=read_machine_config().camera
    if not configured.enabled:
        return {'enabled':False,'configured':configured.model_dump(),'live':False,
                'ok':True,'error':None,'frame_age_s':None}
    try:
        state = json.loads((CAMERA / "camera.json").read_text())
        state["frame_age_s"] = round(time.time() - state.get("frame_time", 0), 1)
        state['enabled']=True
        state['configured']=configured.model_dump()
        state["live"] = state.get("ok", False) and state["frame_age_s"] < 3 and state.get('camera_index',0)==configured.camera_index
        return state
    except (OSError, ValueError):
        return {"enabled":True,"configured":configured.model_dump(),"live": False, "ok": False, "error": "Camera worker not running", "frame_age_s": None}


@app.put('/api/v1/camera/config')
def configure_camera(config:CameraConfig):
    with LOCK:
        machine=read_machine_config()
        machine.camera=config
        set_machine_config(machine)
    return camera_status()


@app.get("/api/v1/camera/frame.jpg")
def camera_frame():
    if not camera_status()['enabled']:return Response(status_code=204)
    if not camera_status()["live"]:
        raise HTTPException(503, "No fresh camera frame")
    try:
        return Response((CAMERA / "camera.jpg").read_bytes(), media_type="image/jpeg")
    except OSError:
        raise HTTPException(503, "Frame unavailable")


@app.get('/api/v1/camera/stream.mjpg')
async def camera_stream(request: Request):
    if not camera_status()['enabled']:return Response(status_code=204)
    if not camera_status()['live']:
        raise HTTPException(503, 'No fresh camera stream')
    async def frames():
        previous = None
        while not await request.is_disconnected():
            state = camera_status()
            if not state['live']:
                return  # End the connection rather than loop a stale image.
            if state.get('frame_time') != previous:
                try:
                    jpeg = (CAMERA / 'camera.jpg').read_bytes()
                except OSError:
                    return
                previous = state['frame_time']
                yield (b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ' +
                       str(len(jpeg)).encode() + b'\r\n\r\n' + jpeg + b'\r\n')
            await asyncio.sleep(.2)
    return StreamingResponse(frames(), media_type='multipart/x-mixed-replace; boundary=frame',
                             headers={'X-Accel-Buffering':'no'})


def begin_stream(name,peer):
    with db() as c:board=c.execute('SELECT board FROM config WHERE id=1').fetchone()[0]
    j=store_job(b'',name,'G-code TCP '+peer,'gcode',str(uuid.uuid4()),board,
                {'translation_required':True,'transfer':'receiving'})
    with LOCK,db() as c:
        c.execute("UPDATE jobs SET state='receiving' WHERE id=?",(j['id'],))
    return j['id']


def append_stream(jid,data):
    with LOCK,db() as c:
        j=c.execute('SELECT state,bytes FROM jobs WHERE id=?',(jid,)).fetchone()
        if not j or j['state']!='receiving':raise ValueError('Transfer is not receiving')
        if j['bytes']+len(data)>MAX_UPLOAD:raise ValueError('8 MiB transfer limit')
        with (DATA/'jobs'/jid).open('ab') as out:
            out.write(data);out.flush();os.fsync(out.fileno())
        c.execute('UPDATE jobs SET bytes=? WHERE id=?',(j['bytes']+len(data),jid))


def finalize_stream(jid,state,detail):
    with LOCK,db() as c:
        row=c.execute('SELECT state,summary FROM jobs WHERE id=?',(jid,)).fetchone()
        if not row or row['state']!='receiving':return
        data=(DATA/'jobs'/jid).read_bytes()
        summary=dict(json.loads(row['summary']),transfer=state,transfer_detail=detail)
        c.execute('UPDATE jobs SET state=?,bytes=?,sha256=?,summary=? WHERE id=?',
            (state,len(data),hashlib.sha256(data).hexdigest(),json.dumps(summary),jid))
        event(c,'transfer',f'{jid}: {detail}')


def finish_stream(jid):
    finalize_stream(jid,'awaiting_translation','Transfer complete; held for preparation and explicit Start')


def interrupt_stream(jid,detail):
    finalize_stream(jid,'interrupted','Incomplete transfer: '+detail)


class CompileOptions(BaseModel):
    end_action: Literal['return_to_start','stay_at_endpoint'] = 'return_to_start'
    power_control: Literal['front_panel','m3_pwm'] = 'front_panel'
    smax: float = Field(default=1000,ge=1,le=100000)
    y_scale: float = Field(default=1,ge=.01,le=100)
    m4_policy: Literal['reject','segment_power'] = 'reject'
    air_assist_policy: Literal['reject','external'] = 'reject'
    postprocessing_confirmed: bool = False
    machine_revision: str = ''


def read_machine_config():
    path = DATA/'machine-config.json'
    return MachineConfig.model_validate_json(path.read_bytes()) if path.exists() else MachineConfig()


def machine_revision(config):
    return hashlib.sha256(config.model_dump_json().encode()).hexdigest()


@app.get('/api/v1/machine-config')
def get_machine_config():
    with LOCK:
        cfg = read_machine_config()
        from power_mapping import map_power
        return {'power_preview':map_power(100,cfg.power_mapping.model_dump()), 'settings':cfg.model_dump(), 'revision':machine_revision(cfg),
                'capabilities':accessory_capabilities(cfg)}


@app.put('/api/v1/machine-config')
def set_machine_config(config:MachineConfig):
    from power_mapping import power_lut
    try: power_lut(settings=config.power_mapping.model_dump())
    except ValueError as exc: raise HTTPException(422,str(exc))
    with LOCK, db() as c:
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone():
            raise HTTPException(409, 'Cannot change machine configuration during execution')
        target = DATA/'machine-config.json'
        temporary = target.with_suffix('.tmp')
        with temporary.open('w', encoding='utf-8') as out:
            out.write(config.model_dump_json(indent=2));out.flush();os.fsync(out.fileno())
        temporary.replace(target)
        event(c, 'configuration', 'Master machine configuration saved; dangerous options='+json.dumps(config.dangerous_options.model_dump()))
    return get_machine_config()


@app.get('/api/v1/power-lut')
def download_power_lut():
    from power_mapping import export_lut
    with LOCK:
        document=export_lut(read_machine_config().power_mapping.model_dump())
    return Response(json.dumps(document,allow_nan=False),media_type='application/json',headers={'Content-Disposition':'attachment; filename=power-lut.json'})

@app.get('/api/v1/power-calibration')
def download_power_calibration():
    with LOCK:
        p=read_machine_config().power_mapping
        document={'schema':'k40-laser-buddy.power-calibration','version':1,'reference_current_ma':p.reference_current_ma,'calibration_points':p.calibration_points}
    return Response(json.dumps(document,allow_nan=False),media_type='application/json',headers={'Content-Disposition':'attachment; filename=power-calibration.json'})

@app.post('/api/v1/power-lut')
async def upload_power_lut(request:Request,max_overdrive_percent:float|None=None):
    from power_mapping import import_lut, PowerMapping, power_lut
    content=bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content)>4*1024*1024:raise HTTPException(413,'Calibration JSON maximum is 4 MiB')
    try:
        document=json.loads(content)
        with LOCK:
            cfg=read_machine_config()
            if max_overdrive_percent is not None:
                values=cfg.power_mapping.model_dump()
                values.update(max_overdrive_percent=max_overdrive_percent,mode='spline_lut',uploaded_pwm=None)
                cfg.power_mapping=PowerMapping.model_validate(values)
            if isinstance(document,dict) and document.get('schema')=='k40-laser-buddy.power-calibration':
                if document.get('version')!=1:raise ValueError('Unsupported calibration version')
                values=cfg.power_mapping.model_dump()
                values.update(mode='spline_lut',uploaded_pwm=None,reference_current_ma=document['reference_current_ma'],calibration_points=document['calibration_points'])
                cfg.power_mapping=PowerMapping.model_validate(values)
                power_lut(settings=cfg.power_mapping.model_dump())
            else:cfg.power_mapping=import_lut(document,cfg.power_mapping.model_dump())
            return set_machine_config(cfg)
    except (ValueError,TypeError,KeyError) as exc:
        raise HTTPException(422,str(exc))

@app.post('/api/v1/jobs/{jid}/prepare')
async def prepare(jid:str,options:CompileOptions=CompileOptions()):
    machine = get_machine_config()
    if not options.postprocessing_confirmed:
        raise HTTPException(409, 'Review and confirm postprocessing settings before conversion')
    if options.machine_revision != machine['revision']:
        raise HTTPException(409, 'Machine configuration changed; review postprocessing settings again')
    j=job(jid)
    if j['state'] not in ('queued','awaiting_translation','completed'):
        raise HTTPException(409,'Only queued or completed jobs can be prepared')
    if j['format'] not in ('gcode','rd'):
        raise HTTPException(409,'This compiler supports G-code and RD; direct EGV/raw execution is not commissioned')
    data=download(jid).body
    with db() as c:
        cfg=c.execute('SELECT board,pwm,power_control FROM config WHERE id=1').fetchone()
        calibration_snapshot=json.loads(c.execute("SELECT settings FROM calibration WHERE name='@active'").fetchone()[0])
    if j['board']!=cfg['board']:raise HTTPException(409,'Job/controller profiles differ')
    kwargs={'format':j['format'],'board':cfg['board'],'pwm':options.power_control=='m3_pwm' and cfg['board']=='M3' and bool(cfg['pwm']),
            **options.model_dump(exclude={'postprocessing_confirmed','machine_revision','power_control'})}
    kwargs['bed_size']=machine['settings']['bed_size']
    if kwargs['pwm']:kwargs['power_mapping']=machine['settings']['power_mapping']
    else:kwargs['m4_policy']='segment_power'  # Front panel sets current; M4 becomes on/off intent.
    if 'ruida_magic' in j['summary']:kwargs['magic']=j['summary']['ruida_magic']
    try:
        result=await asyncio.to_thread(subprocess.run,
            [sys.executable,str(ROOT/'job_compile.py'),json.dumps(kwargs)],input=data,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60)
        plan=json.loads(result.stdout)
        if result.returncode:raise ValueError(plan.get('error','Compilation failed'))
        if len(result.stdout)>32*1024*1024:raise ValueError('Compiled plan exceeds 32 MiB')
    except (ValueError,subprocess.TimeoutExpired) as exc:
        raise HTTPException(422,'Preparation failed: '+str(exc))
    plan['power_control']='m3_pwm' if plan['pwm'] else 'front_panel'
    plan['calibration_snapshot']=calibration_snapshot
    plan['calibration_applied']=False
    plan['machine_snapshot']=machine
    plan['postprocessing_confirmed']=True
    # Bind exported bytes to this plan's configuration, not just identical motion.
    fingerprint=hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()
    egv=export_egv(plan).replace(b'\n', b'\nLaser-Buddy-Plan: '+fingerprint.encode()+b'\n', 1)
    plan['egv_b64']=base64.b64encode(egv).decode()
    plan_bytes=json.dumps(plan,separators=(',',':')).encode()
    brief={k:v for k,v in plan.items() if k not in ('packets','raw_b64','egv_b64')}
    with LOCK,db() as c:
        if machine_revision(read_machine_config()) != machine['revision']:
            raise HTTPException(409, 'Machine configuration changed during preparation; review again')
        row=c.execute('SELECT state FROM jobs WHERE id=?',(jid,)).fetchone()
        if not row or row[0]!=j['state']:raise HTTPException(409,'Job changed during preparation')
        cfg2=c.execute('SELECT board,pwm,power_control FROM config WHERE id=1').fetchone()
        if tuple(cfg2)!=tuple(cfg):raise HTTPException(409,'Profile changed during preparation')
        target=DATA/'jobs'/(jid+'.plan.json');temporary=target.with_suffix('.tmp')
        with temporary.open('wb') as out:
            out.write(plan_bytes);out.flush();os.fsync(out.fileno())
        temporary.replace(target)
        exported = export_egv(plan)
        archive_dir = DATA/'exports'
        archive_dir.mkdir(exist_ok=True)
        archive = archive_dir/(hashlib.sha256(exported).hexdigest()+'.json')
        archive_temp = archive.with_suffix('.tmp')
        with archive_temp.open('wb') as out:
            out.write(plan_bytes);out.flush();os.fsync(out.fileno())
        archive_temp.replace(archive)
        summary=dict(j['summary'],compiled=brief,plan_sha256=hashlib.sha256(plan_bytes).hexdigest(),
                     translation_required=False,packet_count=len(plan['packets']))
        if j['state']=='completed':
            prior=list(summary.get('prior_runs',[]))
            prior.append({'started':j['started'],'ended':j['ended'],'plan_sha256':j['summary'].get('plan_sha256'),'execution':summary.get('execution')})
            summary['prior_runs']=prior[-20:]
            summary['reprepared_after_run']=True
        for key in ('execution','execution_token','returned_to_queue_at'):summary.pop(key,None)
        c.execute("UPDATE jobs SET summary=?,state='queued',started=NULL,ended=NULL WHERE id=?",(json.dumps(summary),jid))
        event(c,'prepare',f'Prepared {j["name"]}: {len(plan["packets"])} Nano packets; no execution')
    return job(jid)


@app.get('/api/v1/jobs/{jid}/compiled')
def compiled_download(jid:str):
    j=job(jid)
    if not j['summary'].get('compiled'):raise HTTPException(409,'Job not prepared')
    data=(DATA/'jobs'/(jid+'.plan.json')).read_bytes()
    if hashlib.sha256(data).hexdigest()!=j['summary']['plan_sha256']:raise HTTPException(409,'Plan checksum mismatch')
    return Response(data,media_type='application/json',headers={
        'Content-Disposition':f'attachment; filename="{jid}.nano-plan.json"',
        'X-Content-SHA256':j['summary']['plan_sha256']})


@app.get('/api/v1/jobs/{jid}/converted.egv')
def converted_egv_download(jid:str):
    plan = json.loads(compiled_download(jid).body)
    try:
        content = export_egv(plan)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    name = re.sub(r'[^A-Za-z0-9._ -]', '_', job(jid)['name']).strip(' .')[:120] or 'job'
    name = Path(name).stem + '.converted.egv'
    return Response(content, media_type='application/octet-stream', headers={
        'Content-Disposition':f'attachment; filename="{name}"',
        'X-Content-SHA256':hashlib.sha256(content).hexdigest()})


@app.post('/api/v1/jobs/{jid}/replay',status_code=201)
def replay(jid:str,reuse_plan:bool=False):
    j=job(jid)
    if j['state'] in ('receiving','starting','running','draining','abort_requested','simulating','interrupted'):
        raise HTTPException(409,'Cannot replay active or interrupted jobs')
    data=download(jid).body
    summary={k:v for k,v in j['summary'].items() if k not in ('compiled','plan_sha256','packet_count')}
    summary['replay_of']=jid
    plan_bytes=None
    if reuse_plan:
        if j['state']!='completed' or not j['summary'].get('compiled'):
            raise HTTPException(409,'Rerun requires a completed prepared job')
        plan_bytes=(DATA/'jobs'/(jid+'.plan.json')).read_bytes()
        if hashlib.sha256(plan_bytes).hexdigest()!=j['summary']['plan_sha256']:
            raise HTTPException(409,'Saved plan checksum mismatch')
        if hashlib.sha256(data).hexdigest()!=j['sha256']:
            raise HTTPException(409,'Saved source checksum mismatch')
    result=store_job(data,j['name']+' (replay)','Replay',j['format'],str(uuid.uuid4()),j['board'],summary)
    if plan_bytes is not None:
        (DATA/'jobs'/(result['id']+'.plan.json')).write_bytes(plan_bytes)
        for key in ('compiled','plan_sha256','packet_count'):summary[key]=j['summary'][key]
        for key in ('execution','returned_to_queue_at'):summary.pop(key,None)
        summary['translation_required']=False
        with LOCK,db() as c:
            c.execute("UPDATE jobs SET state='queued',summary=? WHERE id=?",(json.dumps(summary),result['id']))
            event(c,'replay','Copied saved prepared plan for rerun '+result['id'])
        return job(result['id'])
    return result


class Recovery(BaseModel):
    physical_stop_and_origin_confirmed:bool=False


@app.post('/api/v1/controller/recover')
def recover(p:Recovery):
    try:
        result=worker_client.call('/recover','POST',p.model_dump())
        if read_machine_config().dangerous_options.laser_after_worker_reset:
            state=controller()
            if state['mode']=='online' and state['hardware_connected']:
                set_laser_enable(LaserEnable(enabled=True))
                record_event('automation','Restored laser permission after worker recovery')
        return result
    except Exception as exc:raise HTTPException(409,str(exc))


def automation_claim(key):
    # Persist before action: a restart or ambiguous response must not replay it.
    with LOCK,db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS automation_claims (key TEXT PRIMARY KEY)')
        return c.execute('INSERT OR IGNORE INTO automation_claims VALUES (?)',(key,)).rowcount==1


async def automation_tick(previous):
    config=read_machine_config();opts=config.dangerous_options
    if not any(opts.model_dump().values()):
        previous.clear();return
    state=await asyncio.to_thread(controller)
    worker=state['worker'];connected=state['mode']=='online' and state['hardware_connected']
    with db() as c:
        busy=c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested','receiving')").fetchone()
    if busy or worker.get('state') in ('starting','running','draining','abort_requested'):return
    if not connected or not worker.get('enabled'):
        previous['connected']=False;return
    instance=worker.get('instance_id','unknown')
    recovered=False
    if worker.get('fault_latched'):
        key='recover:'+str(worker.get('job_id'))+':'+str(worker.get('ended'))
        if not opts.auto_recover_worker or not automation_claim(key):return
        await asyncio.to_thread(worker_client.call,'/recover','POST',{'automated':True})
        record_event('automation','Automatically cleared worker fault; physical state unverified; failed job not replayed')
        recovered=True
    enable=(opts.laser_on_connect and (not previous.get('connected') or not previous.get('laser_on_connect')))
    enable=enable or (opts.laser_after_worker_reset and (recovered or previous.get('instance')!=instance))
    previous.update(connected=True,instance=instance,laser_on_connect=opts.laser_on_connect)
    if enable:
        await asyncio.to_thread(set_laser_enable,LaserEnable(enabled=True))
        record_event('automation','Automatically enabled software laser permission; no firing command sent')
    if not opts.auto_process_latest_job:return
    with db() as c:
        # Latest input only, never silently fall back to older queued jobs.
        row=c.execute("SELECT * FROM jobs WHERE source!='Home control' ORDER BY created DESC LIMIT 1").fetchone()
    if not row or row['state'] not in ('queued','awaiting_translation'):return
    j=job_dict(row)
    if j['summary'].get('execution') or j['summary'].get('replay_of'):return
    if not automation_claim('process:'+j['id']):return
    try:
        record_event('automation','Auto-processing latest completed input '+j['id'])
        if not j['summary'].get('compiled'):
            values=config.preparation_defaults.model_dump()
            values.update(m4_policy=config.m4_policy,postprocessing_confirmed=True,machine_revision=machine_revision(config))
            await prepare(j['id'],CompileOptions(**values))
        # Disabling/changing automation during compilation cancels automatic Start.
        latest=read_machine_config()
        if machine_revision(latest)!=machine_revision(config):
            raise ValueError('Configuration changed during automatic preparation; explicit Start required')
        with db() as c:
            newest=c.execute("SELECT id FROM jobs WHERE source!='Home control' ORDER BY created DESC LIMIT 1").fetchone()
        if not newest or newest[0]!=j['id']:
            raise ValueError('A newer input arrived during preparation; older job left queued')
        await asyncio.to_thread(hardware_start,j['id'],StartConfirmation(position_and_setup_confirmed=True))
    except Exception as exc:
        record_event('automation','Auto-processing stopped; manual action required for '+j['id']+': '+str(getattr(exc,'detail',exc)))


async def monitor_automation():
    previous={}
    while True:
        await asyncio.sleep(1)
        try:await automation_tick(previous)
        except Exception as exc:
            record_event('automation','Automation action failed; no automatic job replay: '+str(exc))
            await asyncio.sleep(5)


async def monitor_worker():
    while True:
        await asyncio.sleep(.5)
        with db() as c:
            active=c.execute("SELECT id FROM jobs WHERE state IN ('starting','running','draining','abort_requested')").fetchone()
        if not active:continue
        state=await asyncio.to_thread(worker_client.status)
        if state.get('job_id')!=active[0]:continue
        with LOCK,db() as c:
            row=c.execute('SELECT summary,state FROM jobs WHERE id=?',(active[0],)).fetchone()
            if not row or row['state'] not in ('starting','running','draining','abort_requested'):continue
            expected=json.loads(row['summary']).get('execution_token')
            if expected and state.get('execution_token')!=expected:continue
            newstate=state['state']
            if newstate=='aborted_unconfirmed':
                requeue_aborted(c,active[0],state)
                continue
            terminal=newstate in ('completed','fault','aborted_unconfirmed','interrupted_unknown')
            summary=dict(json.loads(row['summary']),execution=state)
            c.execute('UPDATE jobs SET state=?,ended=?,summary=? WHERE id=?',
                (newstate,time.time() if terminal else None,json.dumps(summary),active[0]))
            if terminal:event(c,'execution',f'{active[0]}: {newstate}; {state.get("completion_evidence","")}')


@app.get('/api/v1/calibration')
def calibration_settings():
    with db() as c:rows=c.execute('SELECT name,settings FROM calibration').fetchall()
    values={r[0]:json.loads(r[1]) for r in rows}
    active=values.pop('@active')
    return {'active':active,'presets':values,'processing_enabled':False,
            'reason':'Experimental compensation disabled pending measurement and algorithm validation; settings are stored only.'}


def check_calibration(p):
    if p.enabled:raise HTTPException(409,'Experimental calibration processing is disabled in this release')
    if p.min_strike_power>p.max_power:raise HTTPException(422,'Minimum strike power exceeds maximum')


@app.put('/api/v1/calibration')
def save_calibration(p:Calibration):
    check_calibration(p)
    with LOCK,db() as c:
        if c.execute("SELECT 1 FROM jobs WHERE state IN ('simulating','starting','running','draining','abort_requested')").fetchone():
            raise HTTPException(409, 'Cannot change active calibration or machine mode during execution')
        c.execute("UPDATE calibration SET settings=? WHERE name='@active'",(p.model_dump_json(),))
        event(c,'calibration','Saved disabled calibration settings; existing prepared plans unchanged')
    return calibration_settings()


@app.post('/api/v1/calibration/presets')
def save_preset(p:Preset):
    check_calibration(p.settings)
    if p.name.startswith('@'):raise HTTPException(422,'Reserved preset name')
    with LOCK,db() as c:
        if c.execute('SELECT COUNT(*) FROM calibration').fetchone()[0]>=21 and not c.execute('SELECT 1 FROM calibration WHERE name=?',(p.name,)).fetchone():
            raise HTTPException(409,'Maximum 20 presets')
        c.execute('INSERT OR REPLACE INTO calibration VALUES(?,?)',(p.name,p.settings.model_dump_json()))
    return calibration_settings()
