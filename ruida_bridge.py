"""Queue-only Ruida UDP ingress. No USB driver or executable spooler is constructed.

Uses MeerK40t's codec and read-only memory map. Never calls the emulator's write,
realtime or spooler methods (those can move, home, fire, or delete local files).
"""
import json
import os
from pathlib import Path
import socket
import threading
import time
import uuid
from types import SimpleNamespace

from meerk40t.ruida.emulator import RuidaEmulator
from meerk40t.ruida.rdjob import encode32, magic_keys, parse_commands, parse_mem, swizzles_lut
from meerk40t.svgelements import Matrix


class TransferError(ValueError):
    pass


class RuidaReceiver:
    # DESIGN_REVIEW.md: do not substitute the sample rotate-bit "discovery"
    # responder or ACK before checksum/storage checks. Manual setup remains the
    # baseline; virtual register responses do not prove automatic discovery.
    def __init__(self, directory, submit, report, max_bytes=8*1024*1024, timeout=30):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.submit, self.report = submit, report
        self.max_bytes, self.timeout = max_bytes, timeout
        self.lock = threading.RLock()
        self.active = None
        self.last_job = None
        self.last_error = None
        self.received = 0
        self.rejected = 0
        self.replays = {}
        self.completed_packets = {}
        self.magic = 0x88
        self.keys = magic_keys()
        # This object supplies virtual query responses only, not actual position.
        device = SimpleNamespace(driver=SimpleNamespace(status=lambda: ((0, 0), 'idle', '')),
                                 current=(0, 0))
        self.queries = RuidaEmulator(device, Matrix())
        # Interrupted transfers stay downloadable as evidence, never become jobs.
        for path in self.directory.glob('*.part'):
            path.rename(path.with_suffix('.interrupted'))

    def status(self):
        with self.lock:
            self.expire()
            a = self.active
            return {'mode': 'queue_only', 'hardware_execution': False,
                    'homing': False, 'realtime_controls': False,
                    'position_source': 'virtual; not machine position',
                    'active_transfer': None if a is None else {
                        'id': a['id'], 'peer': a['peer'][0], 'bytes': a['size'],
                        'name': a['name'], 'started': a['started']},
                    'last_job_id': self.last_job, 'last_error': self.last_error,
                    'accepted_datagrams': self.received, 'rejected_datagrams': self.rejected}

    def abandon(self, reason):
        if self.active:
            path = self.active['path']
            if path.exists():
                path.rename(path.with_suffix('.interrupted'))
            self.active = None
        self.last_error = reason
        self.replays.clear()
        self.report('ruida', reason)

    def expire(self):
        if self.active and time.monotonic()-self.active['last'] > self.timeout:
            self.abandon('Ruida transfer timed out; incomplete bytes held, no job started')

    def memory(self, mem):
        # Do not expose upstream local-filesystem enumeration/disk queries.
        if mem in (0x0205, 0x0206, 0x0207):
            return 0
        if mem == 0x0400:
            return 0  # virtual idle, never a claim about physical machine state
        return self.queries.mem_lookup(mem)[1]

    def datagram(self, packet, peer, realtime=False):
        with self.lock:
            self.expire()
            if realtime:
                self.rejected += 1
                self.last_error = 'LightBurn realtime control rejected: queue-only connector'
                return [b'\xcd']
            sw, un = swizzles_lut(self.magic)
            wire = lambda data: bytes(sw[b] for b in data)
            if not 3 <= len(packet) <= 1472 or sum(packet[2:]) & 65535 != int.from_bytes(packet[:2], 'big'):
                self.rejected += 1
                return [wire(b'\xcf')]
            payload = packet[2:]
            detected = self.keys.get(payload)
            if detected is not None:
                if self.active and detected != self.magic:
                    return [wire(b'\xcd')]
                self.magic = detected
                sw, un = swizzles_lut(self.magic)
            decoded = bytes(un[b] for b in payload)
            commands = list(parse_commands(decoded))
            # Answer only explicit read-only queries. Never call _process_realtime.
            if commands and all(c[:2] == b'\xda\x00' and len(c) == 4 for c in commands):
                replies = [wire(b'\xcc')]
                for c in commands:
                    value = self.memory(parse_mem(c[2:4]))
                    value = bytes(encode32(value)) if isinstance(value, int) else bytes(value)
                    replies.append(wire(b'\xda\x01'+c[2:4]+value))
                return replies
            if decoded in (b'\xce', b'\xcc', b'\xe5'):
                return [wire(b'\xcc')]
            # Reject all external manual control, reset/stop-to-home, document
            # deletion/start, and settings queries mixed with transfer bytes.
            for c in commands:
                if (c[0] in (0xa5, 0xd9) or
                    (c[0] == 0xd8 and c[:2] not in (b'\xd8\x00', b'\xd8\x10', b'\xd8\x11', b'\xd8\x12')) or
                    (c[0] == 0xe8 and c[:2] != b'\xe8\x02') or c[:2] == b'\xda\x00'):
                    self.rejected += 1
                    self.last_error = 'Control command rejected; use portal queue (no motion or homing)'
                    return [wire(b'\xcd')]
            now = time.monotonic()
            self.replays = {k:v for k,v in self.replays.items() if now-v < self.timeout}
            self.completed_packets = {k:v for k,v in self.completed_packets.items() if now-v < self.timeout}
            key = (peer, packet)
            if self.active is None and key in self.completed_packets:
                return [wire(b'\xcc')]  # final ACK lost, original job already durable
            # A repeated UDP block is ambiguous (no sequence number). Fail the
            # active transfer instead of silently dropping or doubling geometry.
            if key in self.replays:
                if self.active:
                    self.abandon('Repeated UDP block is ambiguous; transfer held for review. Resend the complete job.')
                    self.rejected += 1
                    return [wire(b'\xcd')]
                return [wire(b'\xcd')]
            if self.active and self.active['peer'] != peer:
                self.rejected += 1
                return [wire(b'\xcd')]
            if self.active is None:
                # Require an explicit transfer/header; jog coordinates alone
                # must never accidentally become a job.
                if not any(c[:2] in (b'\xe8\x02', b'\xe7\x01', b'\xd8\x00', b'\xd8\x10', b'\xd8\x11', b'\xd8\x12') for c in commands):
                    self.rejected += 1
                    return [wire(b'\xcd')]
                if len(list(self.directory.glob('*'))) >= 100:
                    self.last_error = 'Ruida transfer evidence limit reached (100); archive old captures first'
                    return [wire(b'\xcd')]
                tid = str(uuid.uuid4())
                self.active = {'id': tid, 'peer': peer, 'path': self.directory/(tid+'.part'),
                               'size': 0, 'started': time.time(), 'last': now,
                               'name': 'LightBurn job', 'decoded': bytearray()}
            a = self.active
            if a['size'] + len(payload) > self.max_bytes:
                self.abandon('Ruida transfer exceeded 8 MiB; not queued')
                return [wire(b'\xcd')]
            try:
                # ACK only after the exact accepted wire payload is durable.
                with a['path'].open('ab') as out:
                    out.write(payload); out.flush(); os.fsync(out.fileno())
                a['size'] += len(payload)
                a['last'] = now
                a['decoded'].extend(decoded)
                self.received += 1
                self.replays[key] = now
                # Reparse the accumulated data only at EOF so split commands and
                # filenames across UDP boundaries remain intact.
                if 0xd7 in decoded:
                    full = bytes(a['decoded'])
                    all_commands = list(parse_commands(full))
                    if all_commands[-1] != b'\xd7':
                        raise TransferError('EOF must terminate the transfer; trailing data refused')
                    for c in all_commands:
                        if c[:2] == b'\xe7\x01':
                            a['name'] = c[2:].split(b'\0')[0].decode('ascii', 'replace')[:160] or 'LightBurn job'
                    content = a['path'].read_bytes()
                    jid = self.submit(content, a['name'], a['id'], self.magic, peer[0])
                    a['path'].rename(a['path'].with_suffix('.received'))
                    self.last_job = jid
                    self.active = None
                    self.replays.clear()
                    self.completed_packets[key] = now
                    self.last_error = None
                    self.report('ruida', f'Received {a["name"]}; job {jid} held for translation; no execution')
                return [wire(b'\xcc')]
            except Exception as exc:
                self.abandon(f'Ruida transfer not acknowledged: {type(exc).__name__}: {exc}')
                return [wire(b'\xcd')]


class RuidaUDP:
    def __init__(self, receiver, host='0.0.0.0', data_port=50200, realtime_port=50207):
        self.receiver, self.host = receiver, host
        self.ports = (data_port, realtime_port)
        self.sockets = []
        self.threads = []
        self.stop = threading.Event()
        self.error = None

    def start(self):
        try:
            for port in self.ports:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.sockets.append(s)
                s.bind((self.host, port)); s.settimeout(.5)
            for i, s in enumerate(self.sockets):
                t = threading.Thread(target=self.run, args=(s, bool(i)), daemon=True)
                t.start(); self.threads.append(t)
        except OSError as exc:
            self.error = str(exc)
            self.close()

    def run(self, sock, realtime):
        while not self.stop.is_set():
            try:
                data, peer = sock.recvfrom(65535)
                for reply in self.receiver.datagram(data, peer, realtime):
                    sock.sendto(reply, peer)
            except socket.timeout:
                with self.receiver.lock:
                    self.receiver.expire()
            except OSError:
                if not self.stop.is_set():
                    self.error = 'UDP socket failed'
                break
            except Exception as exc:
                self.error = f'{type(exc).__name__}: {exc}'

    def close(self):
        self.stop.set()
        for s in self.sockets:
            s.close()
        for t in self.threads:
            t.join(timeout=2)
        with self.receiver.lock:
            if self.receiver.active:
                self.receiver.abandon('Service stopped during Ruida transfer; not queued')

    def status(self):
        return dict(self.receiver.status(), listening=bool(self.threads) and not self.stop.is_set(),
                    bind=self.host, data_port=self.ports[0], realtime_port=self.ports[1],
                    listener_error=self.error)
