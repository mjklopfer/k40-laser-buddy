"""Offline, bounded G-code/RD -> MeerK40t Lihuiyu -> framed execution plan.
No USB imports or device construction. Unsupported input fails closed.
"""
import base64
import hashlib
import json
import math
import re
import sys
from egv_export import export_records
from types import SimpleNamespace

MAX_SEGMENTS = 100000
TOKEN = re.compile(r'([A-Z])([+-]?(?:\d+(?:\.\d*)?|\.\d+))')


def words(line):
    line = re.sub(r'\([^()]*\)', '', line.upper()).split(';',1)[0].strip()
    if not line or line == '%':
        return []
    tokens = TOKEN.findall(line)
    if TOKEN.sub('',line).strip():
        raise ValueError('Unsupported syntax: '+line[:100])
    return [(k,float(v)) for k,v in tokens]


def gcode_segments(data, smax=1000, m4_policy='reject', air_assist_policy='reject', allow_overdrive=False):
    if m4_policy not in ('reject','segment_power') or air_assist_policy not in ('reject','external'):
        raise ValueError('Unsupported postprocessing policy')
    text = data.decode('ascii')
    x=y=0.; units=1.; absolute=True; motion=0; feed=None; power=0.; enabled=False
    ended=False; segments=[]; warnings=set()
    for number,line in enumerate(text.splitlines(),1):
        if len(line)>4096:
            raise ValueError(f'Line {number}: exceeds 4096 characters')
        try:
            tokens=words(line)
            if not tokens: continue
            if ended: raise ValueError('commands after M2/M30')
            values={}; gs=[]; ms=[]
            for k,v in tokens:
                if not math.isfinite(v): raise ValueError('non-finite value')
                if k=='G': gs.append(v)
                elif k=='M': ms.append(v)
                elif k=='N': continue
                elif k in 'XYIJSF':
                    if k in values: raise ValueError('duplicate '+k)
                    values[k]=v
                else: raise ValueError('unsupported word '+k)
            for g in gs:
                if g in (0,1,2,3): motion=int(g)
                elif g==20: units=25.4
                elif g==21: units=1.
                elif g==90: absolute=True
                elif g==91: absolute=False
                elif g in (17,40,49,54,94,91.1): pass
                else: raise ValueError(f'unsupported G{g:g}; homing/offsets/probing are disabled')
            for m in ms:
                if m in (3,4):
                    enabled=True
                    if m==4:
                        if m4_policy=='reject': raise ValueError('M4 dynamic power unsupported; explicitly accept segment-power conversion')
                        warnings.add('M4 mapped to commanded segment power; velocity-dependent PWM is not reproduced.')
                elif m==5: enabled=False
                elif m in (2,30): ended=True;enabled=False
                elif m in (8,9):
                    if air_assist_policy=='reject': raise ValueError('M8/M9 output unsupported; explicitly confirm external air-assist handling')
                    warnings.add('Air-assist M8/M9 recorded only; external air supply required.')
                else: raise ValueError(f'unsupported M{m:g}')
            if 'F' in values:
                feed=values['F']*units/60
                if not 0.1<=feed<=500: raise ValueError('feed must be 0.1–500 mm/s')
            if 'S' in values:
                if values['S']<0 or (values['S']>smax and not allow_overdrive): raise ValueError('S exceeds configured maximum')
                power=values['S']/smax*1000
            if not any(k in values for k in 'XYIJ'): continue
            if ended: raise ValueError('motion on end-of-program line')
            nx=values.get('X',x/units if absolute else 0)*units+(0 if absolute else x)
            ny=values.get('Y',y/units if absolute else 0)*units+(0 if absolute else y)
            if max(abs(nx),abs(ny))>2000: raise ValueError('coordinate exceeds 2000 mm limit')
            on=power if enabled and motion!=0 else 0
            if motion!=0 and feed is None: raise ValueError('feed F required before G1/G2/G3')
            if motion in (0,1):
                if 'I' in values or 'J' in values: raise ValueError('I/J require an arc')
                points=[(nx,ny)]
            else:
                if not ('I' in values or 'J' in values): raise ValueError('arcs require relative I/J centers')
                cx=x+values.get('I',0)*units;cy=y+values.get('J',0)*units
                radius=math.hypot(x-cx,y-cy)
                if radius<=0 or abs(math.hypot(nx-cx,ny-cy)-radius)>.05:
                    raise ValueError('invalid arc radius/end point')
                a0=math.atan2(y-cy,x-cx);a1=math.atan2(ny-cy,nx-cx)
                sweep=(a1-a0)%(2*math.pi) if motion==3 else -((a0-a1)%(2*math.pi))
                if abs(sweep)<1e-12: sweep=2*math.pi if motion==3 else -2*math.pi
                step=2*math.acos(max(-1,min(1,1-.025/radius)))
                count=max(1,math.ceil(abs(sweep)/max(.001,step)))
                if len(segments)+count>MAX_SEGMENTS: raise ValueError('arc expansion limit exceeded')
                points=[(cx+radius*math.cos(a0+sweep*i/count),cy+radius*math.sin(a0+sweep*i/count)) for i in range(1,count+1)]
                points[-1]=(nx,ny)
            for px,py in points:
                if (x,y)!=(px,py): segments.append((x,y,px,py,feed or 20,on,motion==0))
                x,y=px,py
            if len(segments)>MAX_SEGMENTS: raise ValueError('segment limit exceeded')
        except ValueError as exc:
            raise ValueError(f'Line {number}: {exc}') from exc
    if not segments: raise ValueError('No motion in G-code')
    return segments,sorted(warnings)


def rd_segments(data, magic=None):
    from meerk40t.ruida.rdjob import RDJob, parse_commands, determine_magic_via_histogram
    from meerk40t.core.units import UNITS_PER_MM
    j=RDJob(driver=None,magic=magic if magic is not None else determine_magic_via_histogram(data))
    commands=list(parse_commands(j.unswizzle(data)))
    if not commands or commands[-1]!=b'\xd7': raise ValueError('RD requires terminal EOF')
    segments=[];unknown=[]
    def location(x,y,on):
        if on and (j.speed is None or j.power is None):
            raise ValueError('RD must specify speed and power before cutting')
        speed=float(j.speed) if j.speed is not None else 20
        power=float(j.power) if on else 0
        if not .1<=speed<=500 or not 0<=power<=1000: raise ValueError('RD speed/power outside supported range')
        if len(segments)>=MAX_SEGMENTS: raise ValueError('segment limit exceeded')
        segments.append((j.x/UNITS_PER_MM,j.y/UNITS_PER_MM,x/UNITS_PER_MM,y/UNITS_PER_MM,speed,power,not bool(on)))
        j.x,j.y=x,y
    j.plot_location=location
    j.channel=lambda msg: unknown.append(msg[:100]) if 'Unknown Command!' in msg else None
    for c in commands:
        if (c[0] in (0xa5,0xd9) or (c[0]==0xd8 and c[:2] not in
            (b'\xd8\x00',b'\xd8\x10',b'\xd8\x11',b'\xd8\x12'))):
            raise ValueError('RD manual/homing control is forbidden')
        j.process(list(c))
    if unknown: raise ValueError('Unrecognized RD commands: '+str(unknown[:3]))
    if not segments: raise ValueError('RD has no supported motion')
    return segments,['RD interpretation must be checked against the source preview; raster/power behavior is not hardware-validated.']


class Capture:
    def __init__(self): self.lines=[];self.pending=bytearray()
    def __len__(self): return 0
    def write(self,data):
        # AT PWM is binary: a duty byte may itself equal newline.
        if data.startswith(b'AT'):
            if self.pending: raise ValueError('PWM inside an unfinished stream')
            if len(data)!=6 or not data.endswith(b'\n'): raise ValueError('Unexpected PWM format')
            self.lines.append((bytes(data[:-1]),False,True));return
        self.pending.extend(data)
        while b'\n' in self.pending:
            line,_,tail=self.pending.partition(b'\n');self.pending=bytearray(tail)
            drain=line.endswith(b'-')
            if drain:line=line[:-1]
            self.lines.append((bytes(line),drain,False))


def compile_job(data,format,board='M3',pwm=True,smax=1000,y_scale=1.0,magic=None,
                m4_policy='reject',air_assist_policy='reject',power_mapping=None,end_action='return_to_start',bed_size=None):
    # DESIGN_REVIEW.md: custom-token input can share this compiler later, but
    # horizontal G1 alone is not raster evidence. Preserve speed/power/order
    # before considering lossless span merging or opt-in power quantization.
    if end_action not in ('return_to_start','stay_at_endpoint'):raise ValueError('Invalid end action')
    from machine_config import BedSize
    bed=BedSize.model_validate(bed_size or {}).model_dump()
    if board not in ('M2','M3') or not .01<=y_scale<=100 or not 1<=smax<=100000:
        raise ValueError('Invalid compilation profile')
    if format=='gcode': segments,warnings=gcode_segments(data,smax,m4_policy,air_assist_policy,bool(power_mapping and power_mapping.get('allow_overdrive')))
    elif format=='rd': segments,warnings=rd_segments(data,magic)
    else: raise ValueError('Compile supports G-code and RD; EGV/raw execution requires separate validation')
    from meerk40t.lihuiyu.driver import LihuiyuDriver
    # Reuse the version-tested speed/distance/direction and binary AT1 encoder;
    # supplied PWxxx/8-bit PWM and hand-written CV examples are not authoritative.
    # POWER_CALIBRATION.md describes pending 48%-panel mapping/overdrive limits.
    # This version does NOT apply them; PWM selection does not imply calibration.
    from meerk40t.lihuiyu.controller import onewire_crc_lookup
    service=SimpleNamespace(board=board,plot_shift=False,plot_phase_type=0,plot_phase_value=0,
        supports_pwm=board=='M3' and pwm,power_scale=100,pwm_speedcode=False,
        autolock=True,strict=False,twitches=False,fix_speeds=False,buffer_limit=False,
        buffer_max=900,rapid_override=False,opt_jog_mode=0,current=(0,0),
        controller=SimpleNamespace(state='idle'),signal=lambda *a:None,
        setting=lambda typ,name,default:False if name=='signal_updates' else default)
    driver=LihuiyuDriver(service);out=Capture();driver.out_pipe=out
    bounds=[0.,0.,0.,0.];laser=False;last_settings=None
    power_examples={}
    power_mapper=None
    if pwm and power_mapping is not None:
        from power_mapping import make_mapper
        power_mapper=make_mapper(power_mapping)
    if pwm and power_mapping is not None:
        warnings.append('PWM uses inverse monotone cubic current calibration (0.1% lookup); M3/panel equivalence is assumed, not measured.')
    for x0,y0,x,y,speed,power,rapid in segments:
        y*=y_scale
        if pwm and power_mapping is not None:
            from power_mapping import map_power
            mapped=map_power(power/10,power_mapping)
            if mapped['pwm_capped'] and 'PWM limited by configured ceiling; target current clipped.' not in warnings: warnings.append('PWM limited by configured ceiling; target current clipped.')
            if len(power_examples)<32:power_examples[str(power/10)]=mapped
            power=mapped['m3_pwm_percent']*10
        if not all(math.isfinite(v) for v in (x,y,speed,power)) or max(abs(x),abs(y))>2000:
            raise ValueError('Transformed coordinate outside supported limits')
        bounds=[min(bounds[0],x),min(bounds[1],y),max(bounds[2],x),max(bounds[3],y)]
        nx,ny=round(x/.0254),round(y/.0254)
        if nx==driver.native_x and ny==driver.native_y: continue
        if power<=0 and rapid:
            driver.laser_off();driver.rapid_mode();driver._move_absolute(nx,ny)
        else:
            if power>0 and (board=='M2' or not pwm):
                if power!=1000:
                    notice='Front-panel control: positive layer power is laser ON at the physical panel setting; layer percentages are not reproduced.'
                    if notice not in warnings:warnings.append(notice)
                power=1000
            if last_settings!=(speed,power):
                driver.laser_off();driver.rapid_mode()
                driver._set_speed(speed)
                if power>0: driver._set_power(power)
                last_settings=(speed,power)
            if power<=0:driver.laser_off()
            driver.program_mode();driver._goto_absolute(nx,ny,power>0);laser=laser or power>0
    driver.laser_off();driver.rapid_mode()
    # Return to this job's coordinate origin, not a limit-switch home.
    # Driver coordinates include Y scaling and Nano tick rounding already.
    return_from=[driver.native_x*.0254,driver.native_y*.0254]
    returned_to_start=end_action=='return_to_start' and (driver.native_x!=0 or driver.native_y!=0)
    if returned_to_start:
        driver._move_absolute(0,0)
    if out.pending: raise ValueError('Compiler left an unterminated stream')
    packets=[];raw=bytearray()
    for payload,drain,binary in out.lines:
        if not payload: continue
        raw.extend(payload)
        if binary:
            chunks=[payload.ljust(30,b'\0')]
        else:
            if any(c not in b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789|@' for c in payload):
                raise ValueError('Unexpected host-control bytes in Nano output')
            if b'PP' in payload: raise ValueError('Homing output blocked')
            chunks=[payload[i:i+30].ljust(30,b'F') for i in range(0,len(payload),30)]
            if len(payload)%30==0: chunks.append(b'F'*30)
        for i,chunk in enumerate(chunks):
            frame=b'\xa6\0'+chunk+b'\xa6'+bytes([onewire_crc_lookup(chunk)])
            packets.append({'hex':frame.hex(),'drain': bool(i==len(chunks)-1 and (drain or payload.endswith(b'P')))})
    if not packets: raise ValueError('No movement remains at Nano resolution')
    packets[-1]['drain']=True
    negative_axes=[axis for axis,minimum in zip(('X','Y'),bounds[:2]) if round(minimum/.0254)*.0254 < -0.1]
    coordinate_warnings=[]
    if negative_axes:
        coordinate_warnings.append({
            'code':'negative_job_position','axes':negative_axes,
            'min_x_mm':bounds[0],'min_y_mm':bounds[1],
            'message':'Job travels below zero on '+', '.join(negative_axes)+'. Check the starting position and available travel before running.'})
    far_axes=[axis for axis,maximum,limit in zip(('X','Y'),bounds[2:],(bed['width_mm'],bed['height_mm'])) if round(maximum/.0254)*.0254 > round(limit/.0254)*.0254 + 0.1]
    if far_axes:
        coordinate_warnings.append({
            'code':'beyond_bed_size','axes':far_axes,'max_x_mm':bounds[2],'max_y_mm':bounds[3],
            'message':'Job coordinates exceed configured bed size on '+', '.join(far_axes)+'. Check origin placement and available travel.'})
    return {'version':1,'compiler':'MeerK40t LihuiyuDriver','source_sha256':hashlib.sha256(data).hexdigest(),
        'format':format,'board':board,'pwm':pwm,'smax':smax,'y_scale':y_scale,
        'postprocessing':{'m4_policy':m4_policy,'air_assist_policy':air_assist_policy},
        'origin':'file (0,0) is the job start position; optional home-before-job changes that position to home',
        'end_action':end_action,'return_to_start':end_action=='return_to_start','return_move_added':returned_to_start,
        'return_from_mm':return_from,'final_position_mm':[driver.native_x*.0254,driver.native_y*.0254],
        'bounds_mm':bounds,'bed_size':bed,'position_warning_tolerance_mm':0.1,'coordinate_warnings':coordinate_warnings,'segments':len(segments),'laser_commands':laser,
        'warnings':warnings,'packets':packets,'raw_b64':base64.b64encode(raw).decode(),
        'egv_b64':base64.b64encode(export_records(out.lines)).decode(),
        'power_mapping':power_mapping if pwm else None,'power_examples':list(power_examples.values()),
        'hardware_validated':False}


if __name__=='__main__':
    try:
        options=json.loads(sys.argv[1]);data=sys.stdin.buffer.read(8*1024*1024+1)
        if len(data)>8*1024*1024:raise ValueError('8 MiB input limit')
        print(json.dumps(compile_job(data,**options)))
    except Exception as exc:
        print(json.dumps({'error':f'{type(exc).__name__}: {exc}'}));sys.exit(1)
