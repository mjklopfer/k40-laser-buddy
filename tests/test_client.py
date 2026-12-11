import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import json
import pytest
from laser_buddy_client import LaserBuddyClient


def test_client_upload_download_and_no_overwrite(tmp_path):
    received=[]
    content=b'exact binary\0\xff'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_POST(self):
            data=self.rfile.read(int(self.headers['Content-Length']))
            received.append((self.path,data,dict(self.headers)))
            self.send_response(201); self.end_headers()
            self.wfile.write(json.dumps({'state':'awaiting_translation'}).encode())
        def do_GET(self):
            self.send_response(200)
            self.send_header('X-Content-SHA256',hashlib.sha256(content).hexdigest())
            self.end_headers(); self.wfile.write(content)
    server=HTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        c=LaserBuddyClient('http://127.0.0.1:'+str(server.server_port))
        source=tmp_path/'demo.rd';source.write_bytes(content)
        assert c.upload(source)['state']=='awaiting_translation'
        assert received[0][0]=='/api/v1/jobs?format=rd' and received[0][1]==content
        assert len(received)==1  # no implicit start
        assert received[0][2]['X-K40-Client']=='bench-v1'
        target=tmp_path/'download.rd'
        c.download('00000000-0000-0000-0000-000000000001',target)
        assert target.read_bytes()==content
        with pytest.raises(FileExistsError):
            c.download('00000000-0000-0000-0000-000000000001',target)
    finally:
        server.shutdown();server.server_close();thread.join()
