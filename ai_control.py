"""Opt-in bearer API access and stateless MCP Streamable HTTP (JSON responses).

No shell/file tools: MCP routes through the same guarded application API.
Protocol: https://modelcontextprotocol.io/specification/2025-06-18/basic/transports
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

_lock=threading.RLock()
DATA=None


def settings():
    path=DATA/'ai-access.json'
    return json.loads(path.read_bytes()) if path.exists() else {'enabled':False,'key_hash':None}


def authenticate(header):
    cfg=settings()
    if not cfg.get('enabled') or not header.startswith('Bearer '):return False
    digest=hashlib.sha256(header[7:].encode()).hexdigest()
    return bool(cfg.get('key_hash')) and hmac.compare_digest(cfg['key_hash'],digest)


def audit(actor,action,status):
    # Never record tokens, headers, request bodies, or camera data here.
    with _lock:
        target=DATA/'actions.jsonl'
        if target.exists() and target.stat().st_size>2*1024*1024:
            target.replace(DATA/'actions.previous.jsonl')
        with target.open('a',encoding='utf-8') as out:
            out.write(json.dumps({'timestamp':time.time(),'actor':actor,'action':action,'status':status})+'\n')


class AccessUpdate(BaseModel):
    enabled:bool
    rotate_key:bool=False


def install(app,data):
    global DATA
    DATA=Path(data)

    @app.get('/api/v1/ai-control')
    def access_status():
        cfg=settings()
        return {'enabled':cfg['enabled'],'key_configured':bool(cfg.get('key_hash')),
                'mcp_path':'/mcp','api_prefix':'/api/v1','protocol':'2025-06-18'}

    @app.put('/api/v1/ai-control')
    def access_update(p:AccessUpdate,request:Request):
        # Activation/key rotation stays a portal operation, not an AI tool.
        if request.headers.get('authorization'):raise HTTPException(403,'Manage access in the portal')
        with _lock:
            cfg=settings();token=None
            if p.rotate_key or (p.enabled and not cfg.get('key_hash')):
                token=secrets.token_urlsafe(32)
                cfg['key_hash']=hashlib.sha256(token.encode()).hexdigest()
            cfg['enabled']=p.enabled
            target=DATA/'ai-access.json';temporary=target.with_suffix('.tmp')
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
            with os.fdopen(fd,'w') as out:
                json.dump(cfg,out);out.flush();os.fsync(out.fileno())
            temporary.replace(target)
            return dict(access_status(),access_key=token)

    @app.get('/api/v1/diagnostics/logs')
    def logs(kind:str='actions',limit:int=100):
        if kind not in ('actions','gcode'):raise HTTPException(422,'Unknown log kind')
        limit=max(1,min(limit,200));path=DATA/('actions.jsonl' if kind=='actions' else 'gcode-exchanges.jsonl')
        if not path.exists():return {'kind':kind,'entries':[],'bounded_retention':True}
        with path.open('rb') as f:
            f.seek(0,2);size=f.tell();f.seek(max(0,size-256*1024));raw=f.read()
        lines=raw.splitlines()
        if size>256*1024:lines=lines[1:]
        entries=[]
        for line in lines[-limit:]:
            try:entries.append(json.loads(line))
            except ValueError:continue
        return {'kind':kind,'entries':entries,'bounded_retention':True}

    tools=[
        {'name':'laser_buddy_api','description':
         'Use Laser Buddy API with existing machine guards. Routes: GET controller, connectors, jobs, jobs/{id}, calibration, machine-config, camera/status, diagnostics/logs; POST jobs (base64 upload), jobs/{id}/prepare, start, abort, cancel, replay, simulate, controller/check, controller/home, controller/recover; PUT calibration, calibration/presets via POST, machine-config, camera/config, controller/profile, controller/mode; DELETE jobs/{id}. Start requires position_and_setup_confirmed. Prepare requires postprocessing_confirmed and current machine_revision. Upload never starts. Home follows saved mode. No physical safety bypass.',
         'inputSchema':{'type':'object','properties':{
             'method':{'type':'string','enum':['GET','POST','PUT','DELETE']},
             'path':{'type':'string','description':'Path beginning /api/v1/'},
             'body':{'type':'object'},'query':{'type':'object'},
             'upload_base64':{'type':'string'},'job_name':{'type':'string'},
             'idempotency_key':{'type':'string'}},'required':['method','path'],'additionalProperties':False},
         'annotations':{'readOnlyHint':False,'destructiveHint':True,'openWorldHint':False}},
        {'name':'camera_snapshot','description':'Read the current camera frame; disabled camera returns a quiet informational result.',
         'inputSchema':{'type':'object','properties':{},'additionalProperties':False},'annotations':{'readOnlyHint':True}},
        {'name':'api_schema','description':'Get the exact API endpoint and request schemas.',
         'inputSchema':{'type':'object','properties':{},'additionalProperties':False},'annotations':{'readOnlyHint':True}}
    ]

    @app.api_route('/mcp',methods=['GET','POST','DELETE'])
    async def mcp(request:Request):
        if not authenticate(request.headers.get('authorization','')):
            return Response('MCP disabled or invalid access key',401,headers={'WWW-Authenticate':'Bearer'})
        origin=request.headers.get('origin')
        if origin and origin!=f"{request.url.scheme}://{request.headers.get('host')}":
            return Response('Origin rejected',403)
        if request.method!='POST':return Response(status_code=405,headers={'Allow':'POST'})
        if request.headers.get('mcp-protocol-version','2025-03-26') not in ('2025-03-26','2025-06-18'):
            return Response('Unsupported MCP protocol version',400)
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>12*1024*1024:return Response('Request too large',413)
        try:msg=json.loads(raw)
        except ValueError:return JSONResponse({'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid JSON'}},400)
        if not isinstance(msg,dict) or msg.get('jsonrpc')!='2.0':return Response('Invalid JSON-RPC request',400)
        if 'id' not in msg:return Response(status_code=202)
        rid=msg['id'];method=msg.get('method');params=msg.get('params') or {}
        def result(value):return JSONResponse({'jsonrpc':'2.0','id':rid,'result':value})
        if method=='initialize':return result({'protocolVersion':'2025-06-18','capabilities':{'tools':{}},'serverInfo':{'name':'K40 Laser Buddy','version':'0.5.0'}})
        if method=='ping':return result({})
        if method=='tools/list':return result({'tools':tools})
        if method!='tools/call':return JSONResponse({'jsonrpc':'2.0','id':rid,'error':{'code':-32601,'message':'Method not supported'}})
        name=params.get('name');args=params.get('arguments') or {}
        try:
            if name=='camera_snapshot':verb,path='GET','/api/v1/camera/frame.jpg'
            elif name=='api_schema':verb,path='GET','/openapi.json'
            elif name=='laser_buddy_api':
                verb=args['method'];path=args['path']
                if verb not in ('GET','POST','PUT','DELETE') or not isinstance(path,str):raise ValueError('Invalid method/path')
                if any(x in path for x in ('..','?','#','%','\\')):raise ValueError('Invalid path')
                if not path.startswith('/api/v1/') or path.split('/')[3] not in ('controller','connectors','jobs','calibration','machine-config','camera','diagnostics','activity'):
                    raise ValueError('Endpoint not exposed to AI')
                if path.endswith('/stream.mjpg'):raise ValueError('Use camera_snapshot for images')
            else:raise ValueError('Unknown tool')
            headers={'Authorization':request.headers['authorization'],'X-K40-Client':'bench-v1'}
            payload={}
            if 'upload_base64' in args:
                if verb!='POST' or path!='/api/v1/jobs':raise ValueError('Binary upload is only allowed for job creation')
                payload['content']=base64.b64decode(args['upload_base64'],validate=True)
                headers.update({'Content-Type':'application/octet-stream','Idempotency-Key':args.get('idempotency_key',''),
                                'X-Job-Name':args.get('job_name','AI upload'),'X-Job-Source':'MCP'})
            elif 'body' in args:payload['json']=args['body']
            transport=httpx.ASGITransport(app=app,client=(request.client.host if request.client else 'mcp',0))
            async with httpx.AsyncClient(transport=transport,base_url='http://localhost') as client:
                response=await client.request(verb,path,headers=headers,params=args.get('query'),**payload)
            audit('mcp',name+': '+verb+' '+path,response.status_code)
            if name=='camera_snapshot' and response.status_code==200:
                content=[{'type':'image','mimeType':'image/jpeg','data':base64.b64encode(response.content).decode()}]
            elif response.status_code==204:content=[{'type':'text','text':'Camera disabled; no capture requested.'}]
            elif response.headers.get('content-type','').startswith('application/octet-stream'):
                content=[{'type':'text','text':json.dumps({'base64':base64.b64encode(response.content).decode(),'disposition':response.headers.get('content-disposition')})}]
            else:content=[{'type':'text','text':response.text}]
            return result({'content':content,'isError':response.status_code>=400})
        except (ValueError,KeyError,TypeError) as exc:
            audit('mcp',str(name),422)
            return result({'content':[{'type':'text','text':str(exc)}],'isError':True})
