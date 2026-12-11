from test_api import client


def test_mcp_opt_in_key_rotation_and_calibration(client):
    init={'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18'}}
    assert client.post('/mcp',json=init).status_code==401
    access=client.put('/api/v1/ai-control',json={'enabled':True}).json()
    token=access['access_key']
    assert token and 'access_key' not in client.get('/api/v1/ai-control').json()
    headers={'Authorization':'Bearer '+token,'MCP-Protocol-Version':'2025-06-18'}
    assert client.post('/mcp',json=init,headers=headers).json()['result']['protocolVersion']=='2025-06-18'
    assert client.get('/mcp',headers=headers).status_code==405
    assert client.post('/mcp',json={'jsonrpc':'2.0','method':'notifications/initialized'},headers=headers).status_code==202
    tools=client.post('/mcp',json={'jsonrpc':'2.0','id':2,'method':'tools/list'},headers=headers).json()['result']['tools']
    assert {x['name'] for x in tools}=={'laser_buddy_api','camera_snapshot','api_schema'}
    call={'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'laser_buddy_api','arguments':{'method':'GET','path':'/api/v1/calibration'}}}
    response=client.post('/mcp',json=call,headers=headers)
    assert response.status_code==200 and response.json()['result']['isError'] is False
    call['params']['arguments']={'method':'PUT','path':'/api/v1/ai-control','body':{'enabled':False}}
    assert client.post('/mcp',json=call,headers=headers).json()['result']['isError'] is True
    assert client.post('/mcp',json=init,headers={**headers,'Origin':'https://foreign.example'}).status_code==403
    logs=client.get('/api/v1/diagnostics/logs').text
    assert token not in logs and 'laser_buddy_api' in logs
    client.put('/api/v1/ai-control',json={'enabled':True,'rotate_key':True})
    assert client.post('/mcp',json=init,headers=headers).status_code==401
    client.put('/api/v1/ai-control',json={'enabled':False})
    assert client.get('/api/v1/ai-control').json()['enabled'] is False


def test_authenticated_api_uses_same_guards(client):
    token=client.put('/api/v1/ai-control',json={'enabled':True}).json()['access_key']
    client.headers.pop('X-K40-Client')
    headers={'Authorization':'Bearer '+token}
    response=client.post('/api/v1/jobs/not-a-job/start',headers=headers,
                         json={'position_and_setup_confirmed':True})
    assert response.status_code==403  # worker unavailable, not bypassed by token
    assert client.put('/api/v1/ai-control',headers=headers,json={'enabled':False}).status_code==403
