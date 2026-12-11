"""GRBL-like TCP capture endpoint. 'ok' means durably cached, never executed."""
import socket
import socketserver
import threading
import time
import json
import os
import uuid
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from job_compile import words


class GcodeTCP:
    # See DESIGN_REVIEW.md: a future live stream needs separate execution and
    # abort semantics. Here ACK is durable intake, not GRBL motion completion.
    # Capability replies are virtual; never advertise homing for the rotary.
    def __init__(self, begin, append, finish, interrupt, host='0.0.0.0', port=2323, timeout=30, trace_path=None, homing_notice=None):
        self.begin,self.append,self.finish,self.interrupt=begin,append,finish,interrupt
        self.host,self.port,self.timeout=host,port,timeout
        self.owner=threading.Lock();self.server=None;self.thread=None
        self.active=None;self.last_error=None;self.last_job=None
        self.connected_peer=None;self.reset_count=0
        self.last_rejected_query=None
        self.notice=None
        self.homing_notice=homing_notice or (lambda: 'Homing was not performed; turn off Auto-home on startup in LightBurn. Rotary Y cannot home.')
        self.stopping=threading.Event()
        self.trace_log=None
        if trace_path is None and os.environ.get('K40_DATA') and os.environ.get('K40_GCODE_TRACE','1')=='1':
            trace_path=Path(os.environ['K40_DATA'])/'gcode-exchanges.jsonl'
        if trace_path:
            path=Path(trace_path);path.parent.mkdir(parents=True,exist_ok=True)
            self.trace_log=logging.Logger('gcode-'+uuid.uuid4().hex)
            self.trace_log.addHandler(RotatingFileHandler(path,maxBytes=2*1024*1024,backupCount=2,encoding='utf-8'))

    def trace(self,connection,peer,direction,data=b'',**fields):
        if self.trace_log:
            self.trace_log.info(json.dumps(dict(timestamp=time.time(),connection=connection,
                peer=peer,direction=direction,hex=data.hex(),text=data.decode('ascii',errors='backslashreplace'),**fields)))

    def status(self):
        return {'listening':self.server is not None,'port':self.port,'bind':self.host,
            'mode':'capture_then_start','acknowledgment':'durably cached, not executed',
            'completion':'M2, M30 or ;LB:END required; disconnect is interruption',
            'active_transfer':self.active,'last_job_id':self.last_job,'last_error':self.last_error,
            'connected_peer':self.connected_peer,'reset_count':self.reset_count,
            'last_rejected_query':self.last_rejected_query,'notice':self.notice,
            'exchange_logging':self.trace_log is not None}

    def start(self):
        bridge=self
        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address=True
            daemon_threads=True
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                connection=uuid.uuid4().hex;peer=f'{self.client_address[0]}:{self.client_address[1]}'
                bridge.trace(connection,peer,'connect')
                if not bridge.owner.acquire(False):
                    self.request.sendall(b'error:8\r\n')
                    bridge.trace(connection,peer,'tx',b'error:8\r\n')
                    bridge.trace(connection,peer,'disconnect',reason='busy');return
                jid=None;buffer=bytearray();last=time.monotonic();name='G-code stream'
                def send(text):
                    data=text.encode('ascii');self.request.sendall(data)
                    bridge.trace(connection,peer,'tx',data)
                def banner():send("Grbl 1.1h ['$' for help]\r\n[MSG:Laser Buddy capture only; Start in portal]\r\n")
                try:
                    self.request.settimeout(1)
                    self.request.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                    bridge.connected_peer=self.client_address[0]
                    banner()
                    while not bridge.stopping.is_set():
                        try:data=self.request.recv(4096)
                        except TimeoutError:
                            if jid and time.monotonic()-last>bridge.timeout:
                                raise ValueError('Transfer timeout before end marker')
                            continue
                        if not data:break
                        bridge.trace(connection,peer,'rx',data)
                        for value in data:
                            if value==0x18:
                                # Reset capture state only, never the Nano or its worker.
                                # Persist interruption before acknowledging reset; retaining
                                # the old job here would concatenate unrelated transfers.
                                if jid:bridge.interrupt(jid,'Capture reset by client before end marker')
                                jid=None;buffer.clear();bridge.active=None
                                name='G-code stream';last=time.monotonic()
                                bridge.reset_count+=1
                                banner();continue
                            if value==ord('?'):
                                send('<Idle|MPos:0.000,0.000,0.000|FS:0,0>\r\n');continue
                            if value in (ord('!'),ord('~')):
                                raise ValueError('Realtime control is not supported by the capture connector')
                            if value>127:raise ValueError('ASCII G-code required')
                            buffer.append(value)
                            if len(buffer)>4096:raise ValueError('G-code line exceeds 4096 bytes')
                            if value!=10:continue
                            raw=bytes(buffer);buffer.clear();line=raw.decode('ascii').strip()
                            upper=line.upper()
                            if upper=='$$':
                                send('$30=1000\r\n$31=0\r\n$32=1\r\n$22=0\r\nok\r\n');continue
                            if upper=='$I':send('[VER:1.1h:LaserBuddyCapture]\r\nok\r\n');continue
                            if upper=='$G':send('[GC:G0 G54 G17 G21 G90 G94 M5 M9 T0 F0 S0]\r\nok\r\n');continue
                            if upper=='$#':
                                # Virtual capture coordinates only. No offsets or
                                # homed position are read from / written to hardware.
                                for coord in ('G54','G55','G56','G57','G58','G59','G28','G30','G92'):
                                    send(f'[{coord}:0.000,0.000,0.000]\r\n')
                                send('[TLO:0.000]\r\n[PRB:0.000,0.000,0.000:0]\r\nok\r\n');continue
                            if upper=='$X':send('ok\r\n');continue
                            if upper=='$H':
                                # This capture endpoint acknowledges handling, not motion.
                                # User requested an informational no-op instead of a fault.
                                # Do not zero coordinates, enqueue motion or claim homed.
                                bridge.notice=bridge.homing_notice()
                                send('[MSG:K40 Laser Buddy: '+bridge.notice+']\r\nok\r\n')
                                continue
                            if upper.startswith('$'):
                                bridge.last_rejected_query=upper[:100]
                                send('error:20\r\n');continue
                            # LightBurn sends bare G0 during connection setup.
                            # It is the compiler's initial mode, has no movement,
                            # and must not create an unfinished job on connect.
                            if jid is None and upper=='G0':
                                send('ok\r\n');continue
                            if upper.startswith(';LB:BEGIN'):
                                if jid:raise ValueError('Nested transfer start')
                                name=line[len(';LB:BEGIN'):].strip()[:160] or name
                            if jid is None:
                                if not line or (upper.startswith(';') and not upper.startswith(';LB:BEGIN')):
                                    send('ok\r\n');continue
                                jid=bridge.begin(name,self.client_address[0])
                                bridge.active={'id':jid,'name':name,'bytes':0,'peer':self.client_address[0]}
                            bridge.append(jid,raw)
                            last=time.monotonic();bridge.active=dict(bridge.active,bytes=bridge.active['bytes']+len(raw))
                            tokens=words(line)
                            if upper==';LB:END' or any(k=='M' and v in (2,30) for k,v in tokens):
                                bridge.finish(jid);bridge.last_job=jid;jid=None;bridge.active=None
                                send('ok\r\n[MSG:Job received and placed in the queue. Use the K40 Laser Buddy portal to finish processing.]\r\n')
                                continue
                            send('ok\r\n')
                except Exception as exc:
                    bridge.last_error=str(exc)
                    bridge.trace(connection,peer,'error',reason=str(exc))
                    try:send('error:20\r\n')
                    except OSError:pass
                finally:
                    if jid:
                        bridge.interrupt(jid,bridge.last_error or 'Disconnected before end marker')
                    bridge.active=None;bridge.connected_peer=None;bridge.owner.release()
                    bridge.trace(connection,peer,'disconnect')
        try:
            self.server=Server((self.host,self.port),Handler)
            self.port=self.server.server_address[1]
            self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        except OSError as exc:self.last_error=str(exc);self.server=None

    def close(self):
        self.stopping.set()
        if self.server:
            self.server.shutdown();self.server.server_close();self.server=None
        if self.thread:self.thread.join(timeout=2)
