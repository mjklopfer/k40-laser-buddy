import http.client
import json
import os
import socket


class UnixHTTP(http.client.HTTPConnection):
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(os.environ.get('K40_WORKER_SOCKET','/run/k40-worker/api.sock'))


def call(path,method='GET',body=None):
    connection=UnixHTTP('localhost',timeout=3)
    try:
        data=None if body is None else json.dumps(body).encode()
        connection.request(method,path,body=data,headers={'Content-Type':'application/json'})
        response=connection.getresponse();result=json.loads(response.read())
        if response.status>=400:raise ValueError(result.get('detail','Worker rejected request'))
        return result
    finally:connection.close()


def status():
    try:return call('/status')
    except (OSError,ValueError,http.client.HTTPException) as exc:
        return {'enabled':False,'state':'unavailable','error':str(exc),'laser_allowed':False}
