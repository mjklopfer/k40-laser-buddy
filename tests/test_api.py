import importlib
import json
import os
import sys
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def client(tmp_path):
    os.environ['K40_DATA'] = str(tmp_path)
    os.environ['K40_SIM_SECONDS'] = '0.25'
    os.environ['K40_WORKER_SOCKET'] = str(tmp_path/'no-hardware.sock')
    import app
    importlib.reload(app)
    with TestClient(app.app) as c:
        c.headers['X-K40-Client'] = 'bench-v1'
        c.put('/api/v1/controller/mode',json={'mode':'offline'})
        yield c
    time.sleep(.3)


def put_job(c, key='one', body=b'IBaNUFNSE'):
    return c.post('/api/v1/jobs?format=raw', content=body,
                  headers={'Idempotency-Key':key,'X-Job-Name':'test.egv'})


def test_no_hardware_execution(client):
    assert client.get('/api/v1/controller').json()['usb_enabled'] is False
    assert client.post('/api/v1/jobs/anything/start').status_code == 403


def test_preserves_bytes_and_idempotency(client):
    r=put_job(client); assert r.status_code == 201
    j=r.json()
    assert (Path(os.environ['K40_DATA'])/'jobs'/j['id']).read_bytes()==b'IBaNUFNSE'
    assert put_job(client).json()['id']==j['id']
    assert put_job(client,body=b'IFNSE').status_code==409
    assert j['state']=='queued'


def test_cancel_and_no_replay(client):
    j=put_job(client).json()['id']
    path='/api/v1/jobs/'+j
    assert client.post(path+'/simulate').json()['state']=='simulating'
    assert client.put('/api/v1/controller/profile',json={'board_model':'M2'}).status_code==409
    assert client.post(path+'/cancel').json()['state']=='canceled'
    time.sleep(.3)
    assert client.post(path+'/simulate').json()['state']=='canceled'


def test_single_owner_and_completed_no_replay(client):
    a=put_job(client,'a').json()['id']; b=put_job(client,'b').json()['id']
    assert client.post(f'/api/v1/jobs/{a}/simulate').status_code==200
    assert client.post(f'/api/v1/jobs/{b}/simulate').status_code==409
    time.sleep(.3)
    assert client.post(f'/api/v1/jobs/{a}/simulate').json()['state']=='simulated'
    assert client.get(f'/api/v1/jobs/{b}').json()['state']=='queued'


def test_profile_mismatch(client):
    a=put_job(client).json()['id']
    assert client.put('/api/v1/controller/profile',json={'board_model':'M2','pwm_connected_reported':True}).status_code==422
    assert client.put('/api/v1/controller/profile',json={'board_model':'M2'}).status_code==200
    assert client.post(f'/api/v1/jobs/{a}/simulate').status_code==409


def test_restart_marks_interrupted(client):
    import app
    a=put_job(client).json()['id']
    with app.db() as db:
        db.execute("UPDATE jobs SET state='simulating' WHERE id=?",(a,))
    app.initialize()
    assert client.get(f'/api/v1/jobs/{a}').json()['state']=='interrupted'


def test_invalid_input_and_browser_writes(client):
    assert put_job(client,body=b'').status_code==422
    assert client.post('/api/v1/jobs',content=b'not an egv',headers={'Idempotency-Key':'bad'}).status_code==422
    assert client.put('/api/v1/controller/profile',json={'board_model':'M3'},headers={'Origin':'https://foreign.example'}).status_code==403
    assert client.get('/api/v1/camera/frame.jpg').status_code==503


def test_stale_camera(client):
    import json
    d=Path(os.environ['K40_DATA'])
    (d/'camera.json').write_text(json.dumps({'ok':True,'frame_time':time.time()-30}))
    assert client.get('/api/v1/camera/status').json()['live'] is False


def test_download_preserves_original_all_states(client):
    import app
    data=b'IBaNUFNSE'
    j=put_job(client,body=data).json()
    for state in ['queued','simulating','simulated','canceled','interrupted']:
        with app.db() as c:
            c.execute('UPDATE jobs SET state=? WHERE id=?',(state,j['id']))
        r=client.get('/api/v1/jobs/'+j['id']+'/download')
        assert r.status_code==200 and r.content==data
        assert r.headers['x-content-sha256']==j['sha256']
        assert r.headers['x-k40-format']=='raw'
        assert 'attachment' in r.headers['content-disposition']
    (Path(os.environ['K40_DATA'])/'jobs'/j['id']).write_bytes(b'corrupt')
    assert client.get('/api/v1/jobs/'+j['id']+'/download').status_code==409
    assert client.get('/api/v1/jobs/not-an-id/download').status_code==404


def test_rd_storage_never_sends_to_nano_parser(client):
    body=b'\x88\x00\xff\xD7'
    r=client.post('/api/v1/jobs?format=rd',content=body,headers={'Idempotency-Key':'rd','X-Job-Name':'sample.rd'})
    assert r.status_code==201
    j=r.json()
    assert j['state']=='awaiting_translation'
    assert client.get('/api/v1/jobs/'+j['id']+'/download').content==body
    assert client.post('/api/v1/jobs/'+j['id']+'/simulate').status_code==409


def test_abort_prevents_late_completion_and_replay(client):
    j=put_job(client).json()['id']
    path='/api/v1/jobs/'+j
    assert client.post(path+'/simulate').json()['state']=='simulating'
    assert client.post(path+'/abort').json()['state']=='queued'
    time.sleep(.3)
    assert client.get(path).json()['state']=='queued'
    assert client.delete(path).status_code==200


def test_online_requires_usb_and_does_not_enable_sender(client, monkeypatch):
    import app
    monkeypatch.setattr(app,'usb_present',lambda:False)
    r=client.put('/api/v1/controller/mode',json={'mode':'online'})
    assert r.status_code==409 and 'connect its USB cable' in r.json()['detail']
    assert client.get('/api/v1/controller').json()['mode']=='offline'
    monkeypatch.setattr(app,'usb_present',lambda:True)
    assert client.put('/api/v1/controller/mode',json={'mode':'online'}).status_code==200
    assert client.get('/api/v1/controller').json()['usb_enabled'] is False
    monkeypatch.setattr(app,'usb_present',lambda:False)
    assert client.get('/api/v1/controller').json()['mode']=='offline'


def test_connectors_and_ruida_ingress(client):
    import app
    from test_ruida import BODY, wire
    status=client.get('/api/v1/connectors').json()
    assert status['ruida']['hardware_execution'] is False
    assert status['homing']['enabled'] is False
    jid=app.receive_ruida(wire(BODY),'test','transfer-1',0x88,'127.0.0.1')
    assert app.receive_ruida(wire(BODY),'test','transfer-1',0x88,'127.0.0.1')==jid
    j=client.get('/api/v1/jobs/'+jid).json()
    assert j['state']=='awaiting_translation' and j['source']=='LightBurn/Ruida UDP'
    inspected=client.post('/api/v1/jobs/'+jid+'/inspect')
    assert inspected.status_code==200
    assert inspected.json()['summary']['inspection']['laser_on_moves']==1
    assert inspected.json()['state']=='awaiting_translation'
    assert client.get('/api/v1/jobs/'+jid+'/download').content==wire(BODY)


def gcode_job(client,key='gcode',body=None):
    from test_execution import MOTION
    return client.post('/api/v1/jobs?format=gcode',content=body or MOTION,
        headers={'Idempotency-Key':key,'X-Job-Name':'motion.gcode'}).json()


def test_gcode_prepare_download_and_replay_hold(client):
    from test_execution import MOTION
    j=gcode_job(client);jid=j['id']
    assert j['state']=='awaiting_translation'
    assert client.get(f'/api/v1/jobs/{jid}/download').content==MOTION
    r=client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client))
    assert r.status_code==200,r.text
    assert r.json()['state']=='queued' and r.json()['summary']['compiled']['laser_commands'] is False
    plan=client.get(f'/api/v1/jobs/{jid}/compiled')
    assert plan.status_code==200 and len(plan.json()['packets'])==2
    copy=client.post(f'/api/v1/jobs/{jid}/replay').json()
    assert copy['id']!=jid and copy['state']=='awaiting_translation' and 'compiled' not in copy['summary']
    assert client.post(f'/api/v1/jobs/{jid}/simulate').status_code==200


def test_invalid_gcode_is_held_and_preparation_fails(client):
    j=gcode_job(client,body=b'G28\n')
    r=client.post('/api/v1/jobs/'+j['id']+'/prepare',json=prepare_options(client))
    assert r.status_code==422 and 'unsupported G28' in r.text
    assert client.get('/api/v1/jobs/'+j['id']).json()['state']=='awaiting_translation'


def test_stream_queue_progress_interruption_and_download(client):
    import app
    jid=app.begin_stream('test','127.0.0.1')
    app.append_stream(jid,b'G0 X1\n')
    assert client.get('/api/v1/jobs/'+jid).json()['state']=='receiving'
    assert client.delete('/api/v1/jobs/'+jid).status_code==409
    assert client.get('/api/v1/jobs/'+jid+'/download').status_code==409
    app.interrupt_stream(jid,'disconnect')
    assert client.get('/api/v1/jobs/'+jid+'/download').content==b'G0 X1\n'
    assert client.post('/api/v1/jobs/'+jid+'/prepare',json=prepare_options(client)).status_code==409


def test_worker_start_confirmation_ownership_abort(client,monkeypatch):
    import app
    state={'enabled':True,'laser_allowed':False,'state':'idle'}
    calls=[]
    def rpc(path,method='GET',body=None):
        calls.append(path)
        if path.startswith('/start/'):
            state.update(job_id=path.split('/')[-1],state='running')
        elif path.startswith('/abort/'):state['state']='abort_requested'
        return state.copy()
    monkeypatch.setattr(app.worker_client,'status',lambda:state.copy())
    monkeypatch.setattr(app.worker_client,'call',rpc)
    monkeypatch.setattr(app,'usb_present',lambda:True)
    j=gcode_job(client);jid=j['id']
    assert client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client)).status_code==200
    assert client.put('/api/v1/controller/mode',json={'mode':'online'}).status_code==200
    assert client.post(f'/api/v1/jobs/{jid}/start').status_code==409
    assert not calls
    assert client.post(f'/api/v1/jobs/{jid}/start',json={'position_and_setup_confirmed':True}).status_code==200
    assert client.post(f'/api/v1/jobs/{jid}/start',json={'position_and_setup_confirmed':True}).status_code==409
    assert client.put('/api/v1/controller/profile',json={'board_model':'M2'}).status_code==409
    assert client.post(f'/api/v1/jobs/{jid}/abort').json()['state']=='abort_requested'
    assert calls==['/start/'+jid,'/abort/'+jid]


def test_rd_compilation_keeps_original(client):
    import app
    from test_ruida import BODY,wire
    from meerk40t.ruida.rdjob import encode32,encode14
    body=BODY.replace(b'\xd8\x00',b'\xd8\x00\xc9\x02'+bytes(encode32(10000))+b'\xc6\x02'+bytes(encode14(8192)))
    jid=app.receive_ruida(wire(body),'RD compile','rd-compile',0x88,'127.0.0.1')
    response=client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client))
    assert response.status_code==200,response.text
    assert client.get(f'/api/v1/jobs/{jid}/download').content==wire(body)


def prepare_options(client, **overrides):
    return dict(postprocessing_confirmed=True,
                machine_revision=client.get('/api/v1/machine-config').json()['revision'], **overrides)


def test_homing_notice_tracks_saved_mode_without_claiming_motion(client):
    import app
    settings=client.get('/api/v1/calibration').json()['active']
    settings['rotary_mode']=False
    assert client.put('/api/v1/calibration',json=settings).status_code==200
    assert 'Flat-bed mode selected' in app.homing_notice()
    settings['rotary_mode']=True
    assert client.put('/api/v1/calibration',json=settings).status_code==200
    assert 'Rotary mode enabled' in app.homing_notice()
    assert 'no axes moved' in app.homing_notice()


def test_disabled_camera_is_quiet_and_persisted(client):
    settings=client.get('/api/v1/machine-config').json()['settings']
    assert settings['camera']=={'enabled':True,'source':'picamera2','camera_index':0,'rotation':0,'flip_horizontal':False,'flip_vertical':False}
    result=client.put('/api/v1/camera/config',json={'enabled':False,'source':'picamera2','camera_index':0})
    assert result.status_code==200 and result.json()['error'] is None
    assert result.json()['enabled'] is False
    assert client.get('/api/v1/camera/frame.jpg').status_code==204
    assert client.get('/api/v1/camera/stream.mjpg').status_code==204
    saved=json.loads((Path(os.environ['K40_DATA'])/'machine-config.json').read_text())
    assert saved['camera']['enabled'] is False


def test_abort_requeues_before_newer_jobs_and_retains_submission_time(client):
    a=put_job(client,'older').json()
    b=put_job(client,'newer').json()
    assert client.post('/api/v1/jobs/'+a['id']+'/simulate').status_code==200
    result=client.post('/api/v1/jobs/'+a['id']+'/abort').json()
    assert result['state']=='queued' and result['created']==a['created']
    time.sleep(.3)
    assert client.get('/api/v1/jobs').json()[0]['id']==a['id']
    assert client.get('/api/v1/jobs/'+a['id']).json()['state']=='queued'
    assert client.delete('/api/v1/jobs/'+a['id']).status_code==200


def test_prepare_requires_confirmation_and_current_configuration(client):
    jid=gcode_job(client)['id']
    path=f'/api/v1/jobs/{jid}/prepare'
    assert client.post(path).status_code==409
    old=prepare_options(client)
    settings=client.get('/api/v1/machine-config').json()['settings']
    settings['air_assist']={'installed':True,'connection':'gpio','port':'17'}
    saved=client.put('/api/v1/machine-config',json=settings)
    assert saved.status_code==200
    assert saved.json()['capabilities']['air_assist']['controllable'] is False
    assert client.post(path,json=old).status_code==409
    settings['air_assist']['port']='not-a-pin'
    assert client.put('/api/v1/machine-config',json=settings).status_code==422


def test_egv_export_roundtrip_retains_exact_plan_and_is_held(client):
    jid=gcode_job(client)['id']
    assert client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client)).status_code==200
    plan=client.get(f'/api/v1/jobs/{jid}/compiled').json()
    download=client.get(f'/api/v1/jobs/{jid}/converted.egv')
    assert download.status_code==200 and '.converted.egv' in download.headers['content-disposition']
    assert download.content.startswith(b'Document type : LHYMICRO-GL file')
    assert b'%0%0%0%0%' in download.content
    assert client.delete(f'/api/v1/jobs/{jid}').status_code==200
    result=client.post('/api/v1/jobs?format=egv',content=download.content,
                       headers={'Idempotency-Key':'restored','X-Job-Name':'restored.egv'})
    assert result.status_code==201,result.text
    restored=result.json()
    assert restored['state']=='queued' and restored['started'] is None
    restored_plan=client.get('/api/v1/jobs/'+restored['id']+'/compiled').json()
    assert restored_plan['packets']==plan['packets']
    assert restored_plan['machine_snapshot']==plan['machine_snapshot']
    assert client.get('/api/v1/jobs/'+restored['id']+'/converted.egv').content==download.content


def test_preparation_front_panel_m4_and_pwm_mapping(client):
    from test_execution import CUT
    body=CUT.replace(b'M3',b'M4')
    j=gcode_job(client,body=body)
    path='/api/v1/jobs/'+j['id']
    response=client.post(path+'/prepare',json=prepare_options(client))
    assert response.status_code==200,response.text
    plan=client.get(path+'/compiled').json()
    assert not plan['pwm'] and plan['power_control']=='front_panel'
    assert plan['postprocessing']['m4_policy']=='segment_power'
    response=client.post(path+'/prepare',json=prepare_options(client,power_control='m3_pwm',m4_policy='segment_power'))
    assert response.status_code==200,response.text
    plan=client.get(path+'/compiled').json()
    assert plan['pwm'] and plan['power_mapping']['reference_current_ma']==19
    assert any(x['target_current_ma']==pytest.approx(9.5) and x['estimated_current_ma']==pytest.approx(9.5) and 23<x['m3_pwm_percent']<24 for x in plan['power_examples'])
    assert client.put('/api/v1/controller/profile',json={'board_model':'M3','pwm_connected_reported':False}).status_code==200
    response=client.post(path+'/prepare',json=prepare_options(client,power_control='m3_pwm'))
    assert response.status_code==200,response.text
    assert client.get(path+'/compiled').json()['power_control']=='front_panel'

def test_dangerous_defaults_and_disabled_automation(client,monkeypatch):
    import app,asyncio
    settings=client.get('/api/v1/machine-config').json()['settings']
    assert len(settings['dangerous_options'])==6
    assert not any(settings['dangerous_options'].values())
    monkeypatch.setattr(app,'controller',lambda: (_ for _ in ()).throw(AssertionError('disabled automation touched controller')))
    asyncio.run(app.automation_tick({}))


def test_automatic_latest_job_is_claimed_once_and_uses_saved_defaults(client,monkeypatch):
    import app,asyncio
    settings=client.get('/api/v1/machine-config').json()['settings']
    settings['dangerous_options']['auto_process_latest_job']=True
    settings['preparation_defaults']['smax']=255
    assert client.put('/api/v1/machine-config',json=settings).status_code==200
    one=put_job(client,'old').json();two=put_job(client,'new').json()
    monkeypatch.setattr(app,'controller',lambda:dict(mode='online',hardware_connected=True,worker=dict(enabled=True,state='idle',fault_latched=False,instance_id='test')))
    calls=[]
    async def prepare(jid,options):calls.append(('prepare',jid,options.smax))
    monkeypatch.setattr(app,'prepare',prepare)
    monkeypatch.setattr(app,'hardware_start',lambda jid,confirmation:calls.append(('start',jid,confirmation.position_and_setup_confirmed)))
    previous={}
    asyncio.run(app.automation_tick(previous));asyncio.run(app.automation_tick(previous))
    assert calls==[('prepare',two['id'],255),('start',two['id'],True)]


def test_laser_automation_is_transition_based(client,monkeypatch):
    import app,asyncio
    settings=client.get('/api/v1/machine-config').json()['settings']
    settings['dangerous_options']['laser_on_connect']=True
    settings['dangerous_options']['laser_after_worker_reset']=True
    client.put('/api/v1/machine-config',json=settings)
    state=dict(mode='online',hardware_connected=True,worker=dict(enabled=True,state='idle',fault_latched=False,instance_id='one'))
    monkeypatch.setattr(app,'controller',lambda:state)
    calls=[];monkeypatch.setattr(app,'set_laser_enable',lambda p:calls.append(p.enabled))
    previous={}
    asyncio.run(app.automation_tick(previous));asyncio.run(app.automation_tick(previous))
    assert calls==[True]
    state['worker']['instance_id']='two'
    asyncio.run(app.automation_tick(previous))
    assert calls==[True,True]

def test_completed_rerun_preserves_plan_and_history(client):
    import app
    j=gcode_job(client);jid=j['id']
    assert client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client)).status_code==200
    original=client.get(f'/api/v1/jobs/{jid}/compiled').content
    assert client.post(f'/api/v1/jobs/{jid}/replay?reuse_plan=true').status_code==409
    with app.db() as c:c.execute("UPDATE jobs SET state='completed' WHERE id=?",(jid,))
    response=client.post(f'/api/v1/jobs/{jid}/replay?reuse_plan=true')
    assert response.status_code==201,response.text
    rerun=response.json()
    assert rerun['state']=='queued' and rerun['id']!=jid
    assert client.get('/api/v1/jobs/'+rerun['id']+'/compiled').content==original
    assert client.get('/api/v1/jobs/'+jid).json()['state']=='completed'


@pytest.mark.parametrize('rotary,flat_option,rotary_option,expected',[(False,True,False,True),(True,True,False,False),(True,False,True,True)])
def test_home_before_job_uses_saved_mode(client,monkeypatch,rotary,flat_option,rotary_option,expected):
    import app
    jid=gcode_job(client)['id']
    client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client))
    m=client.get('/api/v1/machine-config').json()['settings']
    m['dangerous_options']['home_before_job_flatbed']=flat_option
    m['dangerous_options']['home_before_job_rotary']=rotary_option
    client.put('/api/v1/machine-config',json=m)
    cal=client.get('/api/v1/calibration').json()['active'];cal['rotary_mode']=rotary
    client.put('/api/v1/calibration',json=cal)
    monkeypatch.setattr(app,'usb_present',lambda:True)
    monkeypatch.setattr(app.worker_client,'status',lambda:dict(enabled=True,fault_latched=False,laser_allowed=False))
    with app.db() as c:c.execute("UPDATE config SET mode='online'")
    sent=[];monkeypatch.setattr(app.worker_client,'call',lambda path,method,payload:sent.append(payload))
    response=client.post(f'/api/v1/jobs/{jid}/start',json={'position_and_setup_confirmed':True})
    assert response.status_code==200,response.text
    assert sent[0]['home_before_job'] is expected

def test_end_action_saved_default_and_prepared_snapshot(client):
    settings=client.get('/api/v1/machine-config').json()['settings']
    assert settings['preparation_defaults']['end_action']=='return_to_start'
    settings['preparation_defaults']['end_action']='stay_at_endpoint'
    assert client.put('/api/v1/machine-config',json=settings).status_code==200
    assert client.get('/api/v1/machine-config').json()['settings']['preparation_defaults']['end_action']=='stay_at_endpoint'
    j=gcode_job(client,body=b'G21 G90\nG1 X2.54 F600\nM2\n')
    r=client.post('/api/v1/jobs/'+j['id']+'/prepare',json=prepare_options(client,end_action='stay_at_endpoint'))
    assert r.status_code==200,r.text
    assert r.json()['summary']['compiled']['final_position_mm']==[2.54,0]

def test_bed_size_defaults_persist_and_validate(client):
    settings=client.get('/api/v1/machine-config').json()['settings']
    assert settings['bed_size']=={'width_mm':300,'height_mm':200}
    settings['bed_size']={'width_mm':315,'height_mm':190}
    assert client.put('/api/v1/machine-config',json=settings).status_code==200
    assert client.get('/api/v1/machine-config').json()['settings']['bed_size']==settings['bed_size']
    settings['bed_size']['width_mm']=0
    assert client.put('/api/v1/machine-config',json=settings).status_code==422

def test_reprepare_completed_keeps_queue_entry_and_resets_run_marker(client):
    import app
    jid=gcode_job(client)['id']
    assert client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client)).status_code==200
    with app.db() as c:c.execute("UPDATE jobs SET state='completed',started=1,ended=2 WHERE id=?",(jid,))
    before=len(client.get('/api/v1/jobs').json())
    r=client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client,end_action='stay_at_endpoint'))
    assert r.status_code==200,r.text
    j=r.json()
    assert j['id']==jid and j['state']=='queued'
    assert j['started'] is None and j['ended'] is None
    assert j['summary']['reprepared_after_run']
    assert j['summary']['prior_runs'][0]['ended']==2
    assert len(client.get('/api/v1/jobs').json())==before
    with app.db() as c:c.execute("UPDATE jobs SET state='running' WHERE id=?",(jid,))
    assert client.post(f'/api/v1/jobs/{jid}/prepare',json=prepare_options(client)).status_code==409


def test_compact_queue_keeps_details_on_demand(client):
    j=put_job(client).json()
    import app
    detail={'operation':'home','execution':{'usb_activity':['large-log']*1000},'compiled':{'laser_commands':False,'bounds_mm':[0,0,1,1],'machine_snapshot':{'large':'x'*10000}}}
    with app.db() as c:
        c.execute('UPDATE jobs SET summary=? WHERE id=?',(json.dumps(detail),j['id']))
    compact=client.get('/api/v1/jobs?compact=true').json()[0]
    assert compact['summary']['operation']=='home'
    assert compact['summary']['compiled']['bounds_mm']==[0,0,1,1]
    assert 'execution' not in compact['summary']
    assert 'machine_snapshot' not in compact['summary']['compiled']
    full=client.get('/api/v1/jobs/'+j['id']).json()
    assert full['summary']==detail
    assert len(json.dumps(compact)) < len(json.dumps(full))/10

def test_power_reference_migrates_and_preview(client):
    settings=client.get('/api/v1/machine-config').json()['settings']
    settings['power_mapping']={'panel_at_100_percent':48,'allow_overdrive':False}
    response=client.put('/api/v1/machine-config',json=settings)
    assert response.status_code==200
    data=response.json()
    assert data['settings']['power_mapping']['reference_current_ma']==pytest.approx(19)
    assert 'panel_at_100_percent' not in data['settings']['power_mapping']
    assert data['power_preview']['m3_pwm_percent']==pytest.approx(48)


def test_lut_import_is_atomic_and_preserves_limits(client):
    doc=client.get('/api/v1/power-lut').json()
    before=client.get('/api/v1/machine-config').json()
    doc['rows'][1000]['pwm_percent']=99
    assert client.post('/api/v1/power-lut',json=doc).status_code==422
    assert client.get('/api/v1/machine-config').json()['revision']==before['revision']
    doc=client.get('/api/v1/power-lut').json()
    r=client.post('/api/v1/power-lut',json=doc)
    assert r.status_code==200
    assert r.json()['settings']['power_mapping']['mode']=='uploaded_lut'
    settings=r.json()['settings']
    settings['power_mapping']['max_overdrive_percent']=150
    assert client.put('/api/v1/machine-config',json=settings).status_code==422
    from power_mapping import export_lut
    bigger=export_lut({'max_overdrive_percent':150})
    r=client.post('/api/v1/power-lut?max_overdrive_percent=150',json=bigger)
    assert r.status_code==200
    assert r.json()['settings']['power_mapping']['max_overdrive_percent']==150
    assert r.json()['settings']['power_mapping']['pwm_limit']==76

def test_measurement_import_rebuilds_lut(client):
    document=client.get('/api/v1/power-calibration').json()
    document['calibration_points'][2][1]=8.1
    r=client.post('/api/v1/power-lut',json=document)
    assert r.status_code==200
    assert r.json()['settings']['power_mapping']['mode']=='spline_lut'
    assert r.json()['settings']['power_mapping']['calibration_points'][2][1]==8.1


def test_global_stop_disconnects_and_aborts_pending_jobs(client,monkeypatch):
    import app
    j=put_job(client).json()
    with app.db() as c:
        c.execute("UPDATE config SET mode='online' WHERE id=1")
        c.execute("UPDATE jobs SET state='starting' WHERE id=?",(j['id'],))
    calls=[]
    def call(path,method='GET',data=None):
        calls.append(path)
        return {'state':'abort_requested','stop_latched':True,'laser_allowed':False}
    monkeypatch.setattr(app.worker_client,'call',call)
    result=client.post('/api/v1/controller/stop')
    assert result.status_code==200
    assert calls==['/stop']
    with app.db() as c:
        assert c.execute('SELECT mode FROM config').fetchone()[0]=='offline'
    assert client.get('/api/v1/jobs/'+j['id']).json()['state']=='abort_requested'

def test_global_stop_failure_never_claims_success(client,monkeypatch):
    import app
    def fail(*args,**kwargs):raise OSError('worker unreachable')
    monkeypatch.setattr(app.worker_client,'call',fail)
    result=client.post('/api/v1/controller/stop')
    assert result.status_code==503
    assert 'not confirmed' in result.json()['detail']
    with app.db() as c:
        assert c.execute('SELECT mode FROM config').fetchone()[0]=='offline'

def test_global_stop_cancels_simulation_without_deleting(client,monkeypatch):
    import app
    j=put_job(client).json()
    with app.db() as c:
        c.execute("UPDATE jobs SET state='simulating' WHERE id=?",(j['id'],))
    monkeypatch.setattr(app.worker_client,'call',lambda *a,**k:{'state':'idle','stop_latched':True,'laser_allowed':False})
    assert client.post('/api/v1/controller/stop').status_code==200
    after=client.get('/api/v1/jobs/'+j['id']).json()
    assert after['state']=='queued' and after['summary']['returned_to_queue_at']


def test_camera_orientation_persists_and_rejects_invalid_rotation(client):
    payload={'enabled':False,'source':'picamera2','camera_index':0,
             'rotation':90,'flip_horizontal':True,'flip_vertical':False}
    assert client.put('/api/v1/camera/config',json=payload).status_code==200
    assert client.get('/api/v1/machine-config').json()['settings']['camera']==payload
    from machine_config import MachineConfig
    saved=MachineConfig.model_validate_json((Path(os.environ['K40_DATA'])/'machine-config.json').read_bytes())
    assert saved.camera.model_dump()==payload
    assert client.put('/api/v1/camera/config',json={**payload,'rotation':45}).status_code==422
    assert client.get('/api/v1/machine-config').json()['settings']['camera']==payload
