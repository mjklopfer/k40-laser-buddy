"""Single-owner Nano worker, available only on a local Unix socket.
No automatic restart/replay. Stop is a best-effort software request, not an ESTOP.
"""
import json
from collections import deque
import os
from pathlib import Path
import sys
import threading
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

DATA=Path(os.environ.get('K40_WORKER_DATA','/home/mklopfer/k40-controller/worker-data'))
ENABLED=os.environ.get('K40_USB_ENABLED','0')=='1'
# Runtime operator opt-in only; never restore firing permission after restart.
ALLOW_LASER=False
ALLOW_HOME=os.environ.get('K40_ALLOW_HOME','0')=='1'


class Cancelled(Exception):pass


class UsbTransport:
    def __init__(self):
        sys.path.insert(0,os.environ.get('K40_WHISPERER_SOURCE',
            '/home/mklopfer/k40-controller/whisperer-source/K40_Whisperer-0.71_src'))
        from nano_library import K40_CLASS
        self.driver=K40_CLASS();self.driver.timeout=250;self.driver.n_timeouts=2
    def open(self):self.driver.initialize_device()
    def status(self):return self.driver.say_hello()
    def write(self,packet):self.driver.send_packet(list(packet))
    def stop(self):self.driver.e_stop()  # official I/F-padded stop, never home
    def close(self):
        if self.driver.dev is not None:self.driver.release_usb()


def crc8(data):
    c=0
    for b in data:
        c^=b
        for _ in range(8):c=(c>>1)^0x8c if c&1 else c>>1
    return c


def validate_plan(plan,allow_laser):
    if plan.get('version')!=1 or plan.get('board') not in ('M2','M3'):
        raise ValueError('Unsupported plan/profile')
    items=plan.get('packets',[])
    if not 1<=len(items)<=300000:raise ValueError('Invalid packet count')
    packets=[];previous_p=False
    for item in items:
        p=bytes.fromhex(item['hex'])
        if len(p)!=34 or p[:2]!=b'\xa6\0' or p[32]!=0xa6 or crc8(p[2:32])!=p[33]:
            raise ValueError('Bad frame/CRC')
        payload=p[2:32]
        if payload.startswith(b'AT'):
            if payload[2]!=ord('1') or any(payload[5:]):raise ValueError('Unsupported AT command')
            if not allow_laser:raise ValueError('PWM programming requires laser commissioning')
        else:
            if any(c not in b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789|@' for c in payload):
                raise ValueError('Unsupported Nano bytes')
            # Only compiler-generated plans reach this worker; additionally
            # reject paired P homing even if it crosses a packet boundary.
            significant=payload.rstrip(b'F')
            if b'PP' in payload or previous_p and significant.startswith(b'P'):
                raise ValueError('Homing blocked')
            previous_p=significant.endswith(b'P')
            if b'D' in payload and not allow_laser:raise ValueError('Laser output is not commissioned')
        packets.append((p,bool(item.get('drain'))))
    return packets


class Engine:
    # DESIGN_REVIEW.md: status-ready is not physical motion/laser telemetry.
    # Software stop and clear-halt cannot guarantee immediate hardware ESTOP.
    # Never turn ambiguous delivery into an automatic motion retransmission.
    def __init__(self,directory,transport=UsbTransport,enabled=False,allow_laser=False,allow_home=False):
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.usb_events=deque(maxlen=32)
        self.instance_id=os.urandom(16).hex()
        self.transport=transport;self.enabled=enabled;self.allow_laser=allow_laser
        self.allow_home=allow_home
        self.lock=threading.RLock();self.cancel=threading.Event();self.thread=None
        self.state={'state':'idle','job_id':None,'sent_packets':0,'fault_latched':False}
        try:
            self.state=json.loads((self.directory/'state.json').read_text())
            if self.state['state'] in ('starting','running','draining','abort_requested'):
                self.state.update(state='interrupted_unknown',fault_latched=True,
                    error='Worker restarted during execution. No automatic replay; physical state unknown.')
        except FileNotFoundError:pass
        except (ValueError,KeyError):self.state.update(state='fault',fault_latched=True,error='Worker state unreadable')
        if self.state.get('fault_latched'):
            self.allow_laser=False
        elif 'laser_permission' in self.state:
            self.allow_laser=self.state['laser_permission'] is True
        if not self.state.get('fault_latched') and self.state.get('state')=='idle':
            for key in ('error','stop_error','stop_command_sent','completion_evidence'):
                self.state.pop(key,None)
        self.persist()

    def persist(self):
        self.state['laser_permission']=self.allow_laser
        temp=self.directory/'state.tmp'
        with temp.open('w') as out:
            json.dump(self.state,out);out.flush();os.fsync(out.fileno())
        temp.replace(self.directory/'state.json')

    def update(self,**values):
        with self.lock:self.state.update(values);self.persist()

    def status(self):
        with self.lock:return dict(self.state,enabled=self.enabled,laser_allowed=self.allow_laser,homing_enabled=self.enabled,usb_activity=list(self.usb_events),instance_id=self.instance_id)

    def set_laser_enable(self,enabled):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError('Use Abort for an active job; cannot change laser enable during execution')
            if enabled and self.state.get('stop_latched'):raise ValueError('Reconnect live control before enabling laser permission')
            self.allow_laser=bool(enabled)
            self.persist()
            return self.status()

    def usb_event(self,direction,detail,packet=None):
        with self.lock:
            item={'time':time.time(),'direction':direction,'detail':detail}
            if packet is not None:
                item['hex']=packet.hex()
                item['payload_ascii']=''.join(chr(b) if 32<=b<127 else '.' for b in packet[2:32])
            self.usb_events.append(item)

    def start(self,jid,plan):
        with self.lock:
            packets=validate_plan(plan,self.allow_laser)
            return self.launch(jid,packets,home_before_job=plan.get('home_before_job') is True,execution_token=plan.get('execution_token'))

    def home(self,jid,mode):
        if mode!='flat_bed':raise ValueError('Rotary X-only homing is not implemented; Y must not move')
        # Fixed Whisperer/MeerK40t normal XY home packet. This is a dedicated
        # operation; uploaded jobs still cannot inject the paired-P command.
        payload=b'IPP'.ljust(30,b'F')
        packet=b'\xa6\0'+payload+b'\xa6'+bytes([crc8(payload)])
        return self.launch(jid,[(packet,True)],homing=True)

    def launch(self,jid,packets,homing=False,home_before_job=False,execution_token=None):
        with self.lock:
            if not self.enabled:raise ValueError('USB worker disabled')
            if self.state.get('stop_latched'):raise ValueError('Global stop active; reconnect live control before starting')
            if self.state['job_id']==jid and self.state.get('execution_token')==execution_token:return self.status()
            if self.thread and self.thread.is_alive():raise ValueError('Controller owned by an active job')
            if self.state.get('fault_latched'):raise ValueError('Fault latched; physically check machine and acknowledge first')
            self.cancel.clear()
            self.state={'job_id':jid,'execution_token':execution_token,'state':'starting','sent_packets':0,'total_packets':len(packets),
                        'fault_latched':False,'started':time.time(),'last_status':None}
            self.persist()
            self.thread=threading.Thread(target=self.run,args=(packets,homing,home_before_job),daemon=True);self.thread.start()
            return self.status()

    def wait_status(self,t,complete=False,timeout=30,homing=False):
        deadline=time.monotonic()+timeout
        saw_busy=False
        while time.monotonic()<deadline:
            if self.cancel.is_set():raise Cancelled()
            status=t.status()
            with self.lock:
                previous=self.state.get('last_status')
                self.state['last_status']=status
            if status!=previous or not self.usb_events:
                self.usb_event('RX', 'No status response' if status is None else f'Status {status} (0x{status:02X})')
            # Observed M3 homing completes with BUSY -> READY, without FINISH.
            # Require BUSY after this write; an initial READY is not completion.
            if status==238:saw_busy=True
            if complete and homing and saw_busy and status==206:return status
            if status in ((204,236) if complete else (206,204,236)):return status
            if status not in (206,238):raise RuntimeError(f'Unexpected/missing status {status}; delivery uncertain, no replay')
            time.sleep(.02)
        raise TimeoutError('Controller wait deadline exceeded; no replay')

    def run(self,packets,homing=False,home_before_job=False):
        import fcntl
        t=None;lockfile=None;owned=False
        try:
            lockfile=(self.directory/'usb.lock').open('a')
            fcntl.flock(lockfile,fcntl.LOCK_EX|fcntl.LOCK_NB)
            owned=True;t=self.transport();t.open()
            self.wait_status(t)
            self.update(state='running')
            if home_before_job:
                self.update(phase='homing_before_job')
                payload=b'IPP'.ljust(30,b'F')
                packet=b'\xa6\0'+payload+b'\xa6'+bytes([crc8(payload)])
                self.usb_event('TX attempt','Home before job; normal XY homing',packet)
                t.write(packet)
                self.wait_status(t,complete=True,timeout=120,homing=True)
                self.update(phase='job',homing_completed=True)
            for i,(packet,drain) in enumerate(packets):
                self.wait_status(t)
                if self.cancel.is_set():raise Cancelled()
                # Exactly one write. Timeouts and CRC rejection are never
                # interpreted as permission to replay a possibly delivered move.
                self.usb_event('TX attempt','Sending Nano bulk packet',packet)
                t.write(packet)
                self.usb_event('TX','Nano bulk packet sent',packet)
                self.update(sent_packets=i+1,state='draining' if drain else 'running')
                self.wait_status(t,complete=drain,timeout=120 if drain else 30,homing=homing)
            if self.cancel.is_set():raise Cancelled()
            self.update(state='completed',ended=time.time(),completion_evidence='Homing completed' if homing else 'Controller finished job')
        except Exception as exc:
            with self.lock:
                self.allow_laser=False
            stopped=False;stop_error=None
            if owned and t is not None:
                try:
                    self.usb_event('TX attempt','Controller stop request')
                    t.stop();stopped=True
                    self.usb_event('TX','Stop request sent')
                except Exception as stop_exc:stop_error=str(stop_exc)
            self.update(state='aborted_unconfirmed' if isinstance(exc,Cancelled) else 'fault',
                error='User requested abort' if isinstance(exc,Cancelled) else str(exc),
                stop_command_sent=stopped,stop_error=stop_error,fault_latched=True,ended=time.time(),
                completion_evidence='Physical stop unconfirmed; check the machine before recovery')
        finally:
            if t:
                try:t.close()
                except Exception:pass
            if lockfile:lockfile.close()

    def stop_all(self):
        with self.lock:
            self.allow_laser=False
            self.cancel.set()
            self.state['stop_latched']=True
            if self.thread and self.thread.is_alive():
                self.state['state']='abort_requested'
            self.persist()
            return self.status()

    def release_stop(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError('Stop sequence still active')
            if self.state.get('fault_latched'):
                raise ValueError('Resolve worker fault before reconnecting')
            self.state['stop_latched']=False
            self.persist()
            return self.status()

    def abort(self,jid):
        with self.lock:
            if self.state['job_id']!=jid:raise ValueError('Job does not own controller')
            if self.thread and self.thread.is_alive():
                self.cancel.set();self.state['state']='abort_requested';self.persist()
            return self.status()

    def recover(self,confirmed,automated=False):
        with self.lock:
            if not confirmed and not automated:raise ValueError('Physical machine check required')
            if self.thread and self.thread.is_alive():raise ValueError('Worker still active')
            self.state.update(state='idle',job_id=None,fault_latched=False,
                recovery_note='Automatic recovery explicitly configured; physical state unverified; failed job not replayed' if automated else 'Operator confirmed physical stop, emission disabled, and origin reset')
            for key in ('error','stop_error','stop_command_sent','completion_evidence'):
                self.state.pop(key,None)
            self.persist();return self.status()


engine=None
@asynccontextmanager
async def lifespan(app):
    global engine
    engine=Engine(DATA,enabled=ENABLED,allow_laser=ALLOW_LASER,allow_home=ALLOW_HOME)
    yield
    engine.cancel.set()
    if engine.thread:engine.thread.join(timeout=3)

app=FastAPI(lifespan=lifespan)
@app.get('/status')
def status():return engine.status()

@app.post('/start/{jid}')
async def start(jid:str,request:Request):
    import uuid
    try:
        uuid.UUID(jid)
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>32*1024*1024:raise ValueError('Plan exceeds 32 MiB')
        return engine.start(jid,json.loads(data))
    except (ValueError,KeyError,TypeError) as exc:raise HTTPException(409,str(exc))

@app.post('/stop')
def stop_all():return engine.stop_all()

@app.post('/release-stop')
def release_stop():
    try:return engine.release_stop()
    except ValueError as exc:raise HTTPException(409,str(exc))

@app.post('/abort/{jid}')
def abort(jid:str):
    try:return engine.abort(jid)
    except ValueError as exc:raise HTTPException(409,str(exc))


class HomeRequest(BaseModel):mode:str
@app.post('/home/{jid}')
def home(jid:str,p:HomeRequest):
    import uuid
    try:
        uuid.UUID(jid)
        return engine.home(jid,p.mode)
    except ValueError as exc:raise HTTPException(409,str(exc))

class Recovery(BaseModel):
    physical_stop_and_origin_confirmed:bool=False
    automated:bool=False
@app.post('/recover')
def recover(p:Recovery):
    try:return engine.recover(p.physical_stop_and_origin_confirmed,p.automated)
    except ValueError as exc:raise HTTPException(409,str(exc))


class LaserEnableRequest(BaseModel):enabled:bool=False
@app.put('/laser-enable')
def laser_enable(p:LaserEnableRequest):
    try:return engine.set_laser_enable(p.enabled)
    except ValueError as exc:raise HTTPException(409,str(exc))
