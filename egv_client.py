"""Bridge for EGV exported by Whisperer. Does not patch Whisperer or emulate USB."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.error
import urllib.request


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url', default='http://192.168.1.149:8080')
    p.add_argument('--raw', action='store_true', help='Input is headerless Lhymicro-GL')
    p.add_argument('--request-id', help='Reuse when retrying; defaults to the content SHA256')
    p.add_argument('file', type=Path)
    a = p.parse_args()
    data = a.file.read_bytes()
    if len(data) > 8 * 1024 * 1024:
        p.error('Maximum file size is 8 MiB')
    req = urllib.request.Request(a.url.rstrip('/')+'/api/v1/jobs?format='+('raw' if a.raw else 'egv'),
        data=data, method='POST', headers={'Content-Type':'application/octet-stream',
        'X-K40-Client':'bench-v1', 'X-Job-Name':a.file.name.encode('ascii','replace').decode(),
        'X-Job-Source':'Whisperer EGV export',
        'Idempotency-Key':a.request_id or hashlib.sha256(data).hexdigest()})
    try:
        with urllib.request.urlopen(req, timeout=35) as r:
            print(json.dumps(json.load(r), indent=2))
    except urllib.error.HTTPError as exc:
        p.exit(1, exc.read().decode(errors='replace')+'\n')


if __name__ == '__main__':
    main()
