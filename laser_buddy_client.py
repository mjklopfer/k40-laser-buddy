"""Standard-library client for K40 Laser Buddy. Upload never starts a job."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request
import uuid


class LaserBuddyClient:
    def __init__(self, url='http://192.168.1.149:8080', timeout=35):
        self.url, self.timeout = url.rstrip('/'), timeout

    def request(self, path, method='GET', data=None, headers=None, binary=False):
        req = urllib.request.Request(self.url+'/api/v1/'+path, data=data, method=method,
            headers={'X-K40-Client': 'bench-v1', **(headers or {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            content = response.read()
            if binary:
                expected = response.headers.get('X-Content-SHA256')
                if not expected or hashlib.sha256(content).hexdigest() != expected:
                    raise ValueError('Download checksum missing or mismatched')
                return content
            return json.loads(content)

    def upload(self, file, format=None, request_id=None, source='Desktop API connector'):
        file = Path(file)
        format = format or {'.egv':'egv', '.rd':'rd', '.gcode':'gcode', '.gc':'gcode', '.nc':'gcode', '.tap':'gcode'}.get(file.suffix.lower(), 'raw')
        if format not in ('egv', 'raw', 'rd', 'gcode'):
            raise ValueError('Format must be egv, raw, rd or gcode')
        if file.stat().st_size > 8*1024*1024:
            raise ValueError('Maximum job size is 8 MiB')
        data = file.read_bytes()
        # Same content+format defaults to the same upload. Supply a new UUID to
        # intentionally create another copy. Network failures never auto-start.
        request_id = request_id or hashlib.sha256(format.encode()+b'\0'+data).hexdigest()
        return self.request('jobs?format='+format, 'POST', data, {
            'Content-Type':'application/octet-stream', 'Idempotency-Key':request_id,
            'X-Job-Name':file.name.encode('ascii','replace').decode(), 'X-Job-Source':source})

    def job(self, jid):
        return self.request('jobs/'+str(uuid.UUID(jid)))

    def action(self, jid, action, body=None):
        if action not in ('inspect', 'prepare', 'simulate', 'start', 'abort', 'cancel', 'replay'):
            raise ValueError('Unsupported job action')
        return self.request('jobs/'+str(uuid.UUID(jid))+'/'+action, 'POST',
            None if body is None else json.dumps(body).encode(), {'Content-Type':'application/json'})

    def download(self, jid, destination):
        data = self.request('jobs/'+str(uuid.UUID(jid))+'/download', binary=True)
        # Never overwrite a working job accidentally.
        with Path(destination).open('xb') as out:
            out.write(data)
        return {'saved':str(destination), 'sha256':hashlib.sha256(data).hexdigest()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url', default=os.environ.get('K40_URL','http://192.168.1.149:8080'))
    sub = p.add_subparsers(dest='command', required=True)
    for cmd in ('status','connectors','jobs'):
        sub.add_parser(cmd)
    u = sub.add_parser('upload'); u.add_argument('file'); u.add_argument('--format', choices=['egv','raw','rd','gcode'])
    u.add_argument('--request-id'); u.add_argument('--new-copy', action='store_true')
    d = sub.add_parser('download'); d.add_argument('job_id'); d.add_argument('destination')
    for cmd in ('job','inspect','simulate','abort','cancel','replay'):
        sub.add_parser(cmd).add_argument('job_id')
    prep=sub.add_parser('prepare');prep.add_argument('job_id');prep.add_argument('--smax',type=float,default=1000);prep.add_argument('--y-scale',type=float,default=1)
    start=sub.add_parser('start');start.add_argument('job_id');start.add_argument('--confirm-setup',action='store_true')
    a = p.parse_args(); c = LaserBuddyClient(a.url)
    try:
        if a.command == 'upload':
            if a.new_copy and a.request_id:
                p.error('Choose --new-copy or --request-id')
            result = c.upload(a.file, a.format, str(uuid.uuid4()) if a.new_copy else a.request_id)
        elif a.command == 'download':
            result = c.download(a.job_id, a.destination)
        elif a.command == 'job':
            result = c.job(a.job_id)
        elif a.command in ('status','connectors','jobs'):
            result = c.request('controller' if a.command=='status' else a.command)
        elif a.command == 'prepare':
            result=c.action(a.job_id,'prepare',{'smax':a.smax,'y_scale':a.y_scale})
        elif a.command == 'start':
            if not a.confirm_setup:p.error('Start requires --confirm-setup after checking physical origin, clearance and machine setup')
            result=c.action(a.job_id,'start',{'position_and_setup_confirmed':True})
        else:
            result = c.action(a.job_id, a.command)
        print(json.dumps(result, indent=2))
    except urllib.error.HTTPError as exc:
        p.exit(1, f'HTTP {exc.code}: '+exc.read().decode(errors='replace')+'\n')
    except (OSError, ValueError) as exc:
        p.exit(1, str(exc)+'\n')


if __name__ == '__main__':
    main()
