import json
import socket
import time
import pytest
from job_compile import compile_job,gcode_segments
from nano_worker import Engine,validate_plan
from gcode_bridge import GcodeTCP

MOTION=b'G21 G90\nG0 X2.54\nG0 X0\nM2\n'
CUT=b'G21 G90\nM3 S500\nG1 X2.54 F600\nS0\nG1 X0\nM5\nM2\n'


def test_motion_compiles_to_observed_stream_and_frame_crc():
    p=compile_job(MOTION,'gcode')
    frames=validate_plan(p,False)
    assert frames[0][0][2:10]==b'IB100S1P'
    assert frames[1][0][2:10]==b'IT100S1P'
    assert not p['laser_commands'] and all(d for _,d in frames)


def test_pwm_uses_driver_binary_at_and_zero_power_off():
    p=compile_job(CUT,'gcode')
    frames=validate_plan(p,True)
    assert any(f[2:5]==b'AT1' for f,_ in frames)
    raw=b''.join(f[2:32] for f,_ in frames)
    assert b'D' in raw and b'U' in raw and b'PW' not in raw
    assert p['laser_commands']
    with pytest.raises(ValueError,match='commission'):
        validate_plan(p,False)


def test_job_returns_to_start_without_homing_and_without_laser():
    import base64
    p=compile_job(b'G21 G90\nM3 S500\nG1 X2.54 Y1.27 F600\nM5\nM2\n','gcode',y_scale=2)
    assert p['return_to_start'] and p['return_move_added']
    assert p['return_from_mm']==pytest.approx([2.54,2.54])
    assert p['final_position_mm']==[0,0]
    frames=validate_plan(p,True)
    assert b'PP' not in base64.b64decode(p['raw_b64'])
    # The return is a final rapid record, with no laser-on opcode.
    assert b'D' not in frames[-1][0][2:32]
    assert frames[-1][1]
    already=compile_job(MOTION,'gcode')
    assert not already['return_move_added'] and len(already['packets'])==2


@pytest.mark.parametrize('body',[b'G28\n',b'$H\n',b'G92 X0\n',b'G1 Z2 F600\n',
    b'G1 X1\n',b'G1 X1 F-1\n',b'M3 S1001\nG1 X1 F600',b'G0 X1\nM2\nG0 X2'])
def test_unsupported_or_invalid_gcode_is_not_silently_accepted(body):
    with pytest.raises(ValueError):compile_job(body,'gcode')


def test_units_relative_arcs_and_rotary_scale():
    seg,_=gcode_segments(b'G20 G91\nG0 X.1 Y.1\nG0 X-.1 Y-.1\nM2')
    assert seg[0][2:4]==pytest.approx((2.54,2.54)) and seg[1][2:4]==pytest.approx((0,0))
    seg,_=gcode_segments(b'G21 G90\nG0 X1 Y0\nG3 X0 Y1 I-1 J0 F600\nM2')
    assert len(seg)>2 and seg[-1][2:4]==pytest.approx((0,1))
    p=compile_job(b'G0 Y1\nM2','gcode',y_scale=2)
    assert p['bounds_mm']==[0,0,0,2]


class FakeUSB:
    def __init__(self):self.writes=[];self.stopped=False;self.closed=False
    def open(self):pass
    def status(self):return 204
    def write(self,p):self.writes.append(p)
    def stop(self):self.stopped=True
    def close(self):self.closed=True


def test_flat_bed_home_is_separate_from_rotary_and_uploaded_plans(tmp_path):
    t=FakeUSB();e=Engine(tmp_path,lambda:t,enabled=True,allow_home=False)
    assert e.status()["homing_enabled"] is True
    with pytest.raises(ValueError,match='Rotary'):e.home('rotary','rotary')
    assert not t.writes
    e.home('flat','flat_bed');e.thread.join(3)
    assert len(t.writes)==1 and t.writes[0][2:5]==b'IPP'
    assert t.writes[0][-1]==228 and e.status()['state']=='completed'
    with pytest.raises(ValueError,match='Homing blocked'):
        validate_plan({'version':1,'board':'M3','packets':[{'hex':t.writes[0].hex()}]},False)


def test_home_busy_to_ready_completes_without_replay(tmp_path):
    class HomeUSB(FakeUSB):
        def __init__(self):
            super().__init__()
            self.responses=iter([206,206,238,206])
        def status(self):return next(self.responses,206)
    t=HomeUSB();e=Engine(tmp_path,lambda:t,enabled=True)
    e.home('home-ready','flat_bed');e.thread.join(3)
    assert e.status()['state']=='completed'
    assert len(t.writes)==1 and not t.stopped


def test_ready_alone_is_not_home_completion_and_jobs_keep_drain_rule(tmp_path):
    class ReadyUSB(FakeUSB):
        def status(self):return 206
    e=Engine(tmp_path,enabled=True)
    with pytest.raises(TimeoutError):
        e.wait_status(ReadyUSB(),complete=True,homing=True,timeout=.04)
    class BusyReadyUSB(FakeUSB):
        def __init__(self):super().__init__();self.responses=iter([238,206])
        def status(self):return next(self.responses,206)
    with pytest.raises(TimeoutError):
        e.wait_status(BusyReadyUSB(),complete=True,timeout=.06)


def test_worker_exclusive_and_idempotent_completion(tmp_path):
    t=FakeUSB();e=Engine(tmp_path,lambda:t,enabled=True)
    p=compile_job(MOTION,'gcode');e.start('a',p);e.thread.join(3)
    assert e.status()['state']=='completed' and len(t.writes)==2 and t.closed
    e.start('a',p);assert len(t.writes)==2


def test_home_before_job_precedes_motion_and_failure_blocks_job(tmp_path):
    t=FakeUSB();e=Engine(tmp_path/'ok',lambda:t,enabled=True)
    p=compile_job(MOTION,'gcode');p['home_before_job']=True
    e.start('with-home',p);e.thread.join(3)
    assert t.writes[0][2:5]==b'IPP'
    assert len(t.writes)==3 and e.status()['homing_completed']
    class FailedHomeUSB(FakeUSB):
        def status(self):return None if self.writes else 206
    t2=FailedHomeUSB();e2=Engine(tmp_path/'fail',lambda:t2,enabled=True)
    e2.start('bad-home',p);e2.thread.join(3)
    assert len(t2.writes)==1 and t2.writes[0][2:5]==b'IPP'
    assert e2.status()['fault_latched'] and t2.stopped


def test_automated_recovery_is_explicit_and_does_not_fire(tmp_path):
    e=Engine(tmp_path,enabled=True)
    e.update(state='fault',fault_latched=True)
    with pytest.raises(ValueError):e.recover(False)
    result=e.recover(False,automated=True)
    assert result['state']=='idle' and not result['laser_allowed']
    assert 'physical state unverified' in result['recovery_note']
def test_uncertain_write_never_replayed_and_fault_latched(tmp_path):
    class Failed(FakeUSB):
        def write(self,p):super().write(p);raise TimeoutError('uncertain delivery')
    t=Failed();e=Engine(tmp_path,lambda:t,enabled=True);p=compile_job(MOTION,'gcode')
    e.start('a',p);e.thread.join(3)
    assert len(t.writes)==1 and t.stopped and e.status()['fault_latched']
    with pytest.raises(ValueError):e.start('b',p)
    restarted=Engine(tmp_path,enabled=True)
    assert restarted.status()['fault_latched']


def test_abort_remains_unconfirmed_and_stops_more_packets(tmp_path):
    class Busy(FakeUSB):
        def status(self):return 238 if self.writes else 206
    t=Busy();e=Engine(tmp_path,lambda:t,enabled=True);p=compile_job(MOTION,'gcode')
    e.start('a',p)
    for _ in range(100):
        if t.writes:break
        time.sleep(.01)
    with pytest.raises(ValueError,match='owned'):e.start('b',p)
    e.abort('a');e.thread.join(3)
    assert e.status()['state']=='aborted_unconfirmed' and len(t.writes)==1 and t.stopped
    with pytest.raises(ValueError):e.recover(False)
    assert e.recover(True)['state']=='idle'


def test_restart_running_state_never_replays(tmp_path):
    (tmp_path/'state.json').write_text(json.dumps({'state':'running','job_id':'a','fault_latched':False,'laser_permission':True}))
    e=Engine(tmp_path,enabled=True)
    assert e.status()['state']=='interrupted_unknown' and e.status()['fault_latched']
    assert not e.status()['laser_allowed']


def test_tcp_capture_completion_partial_and_homing_rejection():
    jobs={};done=[];interrupted=[]
    def begin(n,p):jid=str(len(jobs));jobs[jid]=bytearray();return jid
    b=GcodeTCP(begin,lambda j,d:jobs[j].extend(d),done.append,lambda j,d:interrupted.append(j),'127.0.0.1',0)
    b.start()
    try:
        with socket.create_connection(('127.0.0.1',b.port),timeout=3) as s:
            f=s.makefile('rb');assert f.readline().startswith(b'Grbl');f.readline()
            s.sendall(b'$H\n');assert b'turn off Auto-home' in f.readline()
            assert f.readline()==b'ok\r\n';assert not jobs
            assert 'not performed' in b.status()['notice'] and b.status()['last_error'] is None
            for line in MOTION.splitlines(keepends=True):
                s.sendall(line);assert f.readline()==b'ok\r\n'
            assert done==['0'] and bytes(jobs['0'])==MOTION
            assert f.readline()==b'[MSG:Job received and placed in the queue. Use the K40 Laser Buddy portal to finish processing.]\r\n'
            s.sendall(b'G0 X1\n');assert f.readline()==b'ok\r\n'
            f.close()
        for _ in range(100):
            if interrupted:break
            time.sleep(.01)
        assert interrupted==['1']
    finally:b.close()


def test_tcp_reset_handshake_interrupts_capture_without_mixing_jobs(tmp_path):
    jobs={};done=[];interrupted=[]
    def begin(n,p):
        jid=str(len(jobs));jobs[jid]=bytearray();return jid
    b=GcodeTCP(begin,lambda j,d:jobs[j].extend(d),done.append,
               lambda j,d:interrupted.append((j,d)),'127.0.0.1',0,trace_path=tmp_path/'trace.jsonl')
    b.start()
    try:
        with socket.create_connection(('127.0.0.1',b.port),timeout=3) as s:
            f=s.makefile('rb')
            def greeting():
                assert f.readline().startswith(b'Grbl 1.1h')
                assert b'capture only' in f.readline()
            greeting()
            s.sendall(b'\x18?')
            greeting();assert f.readline().startswith(b'<Idle|')
            s.sendall(b'$I\r\n$$\n$G\n')
            assert f.readline().startswith(b'[VER:');assert f.readline()==b'ok\r\n'
            settings=[]
            while (line:=f.readline())!=b'ok\r\n':settings.append(line)
            assert b'$30=1000\r\n' in settings and b'$22=0\r\n' in settings
            assert f.readline().startswith(b'[GC:');assert f.readline()==b'ok\r\n'
            assert not jobs
            s.sendall(b'G0\n')
            assert f.readline()==b'ok\r\n' and not jobs
            s.sendall(b'$#\n')
            offsets=[]
            while (line:=f.readline())!=b'ok\r\n':offsets.append(line)
            assert b'[G54:0.000,0.000,0.000]\r\n' in offsets
            assert b'[PRB:0.000,0.000,0.000:0]\r\n' in offsets
            assert len(offsets)==11 and not jobs and b.status()['last_rejected_query'] is None
            s.sendall(b'G0 X1\nG0 X999')
            assert f.readline()==b'ok\r\n'
            s.sendall(b'\x18G0 X2\nM2\n')
            greeting()
            assert f.readline()==b'ok\r\n' and f.readline()==b'ok\r\n'
            assert bytes(jobs['0'])==b'G0 X1\n'
            assert bytes(jobs['1'])==b'G0 X2\nM2\n'
            assert done==['1'] and len(interrupted)==1 and interrupted[0][0]=='0'
            assert b.status()['reset_count']==2
            assert f.readline().startswith(b'[MSG:Job received and placed in the queue.')
            s.sendall(b'$H\n$J=G91 X1 F100\n')
            assert b'turn off Auto-home' in f.readline()
            assert f.readline()==b'ok\r\n' and f.readline()==b'error:20\r\n'
            assert b.status()['last_rejected_query']=='$J=G91 X1 F100'
            s.sendall(b'\x18?');greeting();assert f.readline().startswith(b'<Idle|')
            assert len(interrupted)==1 and len(jobs)==2
            f.close()
    finally:b.close()
    events=[json.loads(line) for line in (tmp_path/'trace.jsonl').read_text().splitlines()]
    assert any(e['direction']=='rx' and b'\x18' in bytes.fromhex(e['hex']) for e in events)
    assert any(e['direction']=='tx' and b'[G54:' in bytes.fromhex(e['hex']) for e in events)
    assert len({e['connection'] for e in events})==1


def test_postprocessing_policies_are_explicit():
    body=b'M4 S500\nM8\nG1 X1 F600\nM9\nM2\n'
    with pytest.raises(ValueError,match='M4 dynamic'):
        gcode_segments(body)
    with pytest.raises(ValueError,match='M8/M9'):
        gcode_segments(body,m4_policy='segment_power')
    segments,warnings=gcode_segments(body,m4_policy='segment_power',air_assist_policy='external')
    assert len(warnings)==2 and segments[0][5]==500


def test_binary_pwm_egv_preserves_record_boundaries():
    from egv_export import export_records,from_plan
    import base64
    records=[(b'AT1\x0a\x00',False,True),(b'IB100S1P',True,False)]
    data=export_records(records)
    assert data.endswith(b'AT1\x0a\x00\nIB100S1P-\n')
    assert from_plan({'egv_b64':base64.b64encode(data).decode()})==data
    with pytest.raises(ValueError,match='Prepare this job again'):from_plan({})


def test_front_panel_positive_power_is_gate_only():
    p=compile_job(CUT,'gcode',pwm=False)
    frames=validate_plan(p,True)
    assert not any(f[2:5]==b'AT1' for f,_ in frames)
    assert p['laser_commands']
    assert any('Front-panel control' in w for w in p['warnings'])


def test_runtime_laser_permission_persists_clean_restart(tmp_path):
    e=Engine(tmp_path,enabled=True)
    assert not e.status()['laser_allowed']
    assert e.set_laser_enable(True)['laser_allowed']
    assert Engine(tmp_path,enabled=True).status()['laser_allowed']
    assert not e.set_laser_enable(False)['laser_allowed']
    assert not Engine(tmp_path,enabled=True).status()['laser_allowed']
    class Active:
        def is_alive(self):return True
    e.thread=Active()
    with pytest.raises(ValueError,match='Abort'):e.set_laser_enable(False)

def test_stay_at_endpoint_preserves_final_position_and_rejects_bad_action():
    body=b'G21 G90\nM3 S500\nG1 X2.54 Y1.27 F600\nM5\nM2\n'
    stay=compile_job(body,'gcode',end_action='stay_at_endpoint',y_scale=2)
    back=compile_job(body,'gcode',y_scale=2)
    assert stay['end_action']=='stay_at_endpoint'
    assert not stay['return_move_added'] and not stay['return_to_start']
    assert stay['final_position_mm']==pytest.approx([2.54,2.54])
    assert back['final_position_mm']==[0,0]
    assert len(stay['packets'])<len(back['packets'])
    with pytest.raises(ValueError,match='end action'):compile_job(body,'gcode',end_action='home')

@pytest.mark.parametrize('body,axes,minima',[
    (b'G21 G90\nG0 X-10 Y2\nM2\n',['X'],[-10,0]),
    (b'G20 G91\nG0 X-1 Y-.5\nM2\n',['X','Y'],[-25.4,-12.7]),
    (b'G21 G91\nG0 X10 Y10\nG0 X-2 Y-3\nM2\n',[],[0,0]),
    (b'G21 G90\nG0 X5\nG91\nG0 X-8\nM2\n',['X'],[-3,0]),
])
def test_negative_resolved_position_warning(body,axes,minima):
    plan=compile_job(body,'gcode',y_scale=1)
    assert plan['bounds_mm'][:2]==pytest.approx(minima)
    if axes:
        assert plan['coordinate_warnings'][0]['axes']==axes
        assert plan['coordinate_warnings'][0]['code']=='negative_job_position'
    else:assert plan['coordinate_warnings']==[]


def test_negative_position_warning_uses_scaled_y():
    plan=compile_job(b'G21 G90\nG0 Y-2\nM2\n','gcode',y_scale=3)
    assert plan['coordinate_warnings'][0]['min_y_mm']==-6

def test_bed_size_far_limits_and_custom_dimensions():
    edge=compile_job(b'G21 G90\nG0 X300 Y200\nM2\n','gcode')
    assert edge['bed_size']=={'width_mm':300,'height_mm':200}
    assert edge['coordinate_warnings']==[]
    body=b'G21 G91\nG0 X150 Y100\nG0 X151 Y101\nM2\n'
    over=compile_job(body,'gcode')
    assert over['coordinate_warnings'][0]['code']=='beyond_bed_size'
    assert over['coordinate_warnings'][0]['axes']==['X','Y']
    custom=compile_job(body,'gcode',bed_size={'width_mm':310,'height_mm':220})
    assert custom['coordinate_warnings']==[]
    assert custom['packets']==over['packets']

def test_new_execution_token_runs_reprepared_same_id_once(tmp_path):
    t=FakeUSB();e=Engine(tmp_path,lambda:t,enabled=True)
    plan=compile_job(MOTION,'gcode');plan['execution_token']='first'
    e.start('same-job',plan);e.thread.join(3)
    assert len(t.writes)==2
    e.start('same-job',plan);assert len(t.writes)==2
    plan['execution_token']='second'
    e.start('same-job',plan);e.thread.join(3)
    assert len(t.writes)==4 and e.status()['execution_token']=='second'
    e.start('same-job',plan);assert len(t.writes)==4


def test_permission_survives_success_but_clears_on_fault(tmp_path):
    t=FakeUSB();e=Engine(tmp_path/'ok',lambda:t,enabled=True)
    e.set_laser_enable(True)
    e.start('ok',compile_job(MOTION,'gcode'));e.thread.join(3)
    assert e.status()['state']=='completed' and e.status()['laser_allowed']
    assert Engine(tmp_path/'ok',enabled=True).status()['laser_allowed']
    class Failed(FakeUSB):
        def write(self,p):raise TimeoutError('uncertain delivery')
    e=Engine(tmp_path/'fault',Failed,enabled=True);e.set_laser_enable(True)
    e.start('bad',compile_job(MOTION,'gcode'));e.thread.join(3)
    assert e.status()['fault_latched'] and not e.status()['laser_allowed']
    assert not Engine(tmp_path/'fault',enabled=True).status()['laser_allowed']


def test_global_stop_blocks_delayed_start_until_reconnect(tmp_path):
    e=Engine(tmp_path,FakeUSB,enabled=True)
    e.set_laser_enable(True)
    result=e.stop_all()
    assert result['stop_latched'] and not result['laser_allowed']
    with pytest.raises(ValueError,match='Global stop'):
        e.start('delayed',compile_job(MOTION,'gcode'))
    with pytest.raises(ValueError,match='Reconnect'):e.set_laser_enable(True)
    restarted=Engine(tmp_path,FakeUSB,enabled=True)
    assert restarted.status()['stop_latched']
    restarted.release_stop()
    restarted.start('manual',compile_job(MOTION,'gcode'));restarted.thread.join(3)
    assert restarted.status()['state']=='completed'
    assert not restarted.status()['laser_allowed']

def test_global_stop_aborts_owned_usb_and_latch_survives_recovery(tmp_path):
    class Busy(FakeUSB):
        def status(self):return 238 if self.writes else 206
    t=Busy();e=Engine(tmp_path,lambda:t,enabled=True)
    e.set_laser_enable(True)
    e.start('job',compile_job(MOTION,'gcode'))
    for _ in range(100):
        if t.writes:break
        time.sleep(.01)
    e.stop_all();e.thread.join(3)
    assert t.stopped and t.closed and e.status()['fault_latched']
    assert not e.status()['laser_allowed']
    with pytest.raises(ValueError):e.release_stop()
    e.recover(False,automated=True)
    assert e.status()['stop_latched']
    with pytest.raises(ValueError):e.set_laser_enable(True)
    e.release_stop()
    assert not e.status()['stop_latched']


@pytest.mark.parametrize('y',[-4.440892098500626e-16,-.004,-.012,-.013,-.08])
def test_substep_negative_positions_do_not_warn(y):
    body=f'G21 G90\nG0 X1 Y{y:.18f}\nG0 X0 Y0\nM2\n'.encode()
    plan=compile_job(body,'gcode')
    assert plan['coordinate_warnings']==[]

def test_negative_tenth_mm_still_warns():
    plan=compile_job(b'G21 G90\nG0 X1 Y-.1\nM2\n','gcode')
    assert plan['coordinate_warnings'][0]['axes']==['Y']


def test_negative_hundredth_inch_warns():
    plan=compile_job(b'G20 G90\nG0 X.1 Y-.01\nM2\n','gcode')
    assert plan['coordinate_warnings'][0]['axes']==['Y']
