import socket
import time
import pytest
from meerk40t.ruida.rdjob import swizzles_lut, encode32
from ruida_bridge import RuidaReceiver, RuidaUDP
from rd_inspect import inspect


def wire(data):
    sw, _ = swizzles_lut(0x88)
    return bytes(sw[x] for x in data)


def packet(data):
    data = wire(data)
    return (sum(data)&65535).to_bytes(2,'big')+data


@pytest.fixture
def receiver(tmp_path):
    jobs, events = [], []
    def submit(*args):
        jobs.append(args)
        return 'job-'+str(len(jobs))
    r = RuidaReceiver(tmp_path, submit, lambda *e: events.append(e))
    return r, jobs, events


PEER = ('127.0.0.1', 40200)
BODY = b'\xe7\x01TEST\0\xd8\x00\x88'+bytes(encode32(0))*2+b'\xa8'+bytes(encode32(2540))+bytes(encode32(0))+b'\xd7'


def test_complete_transfer_preserved_and_not_executed(receiver):
    r, jobs, _ = receiver
    assert r.datagram(packet(BODY), PEER) == [wire(b'\xcc')]
    assert len(jobs)==1 and jobs[0][0]==wire(BODY) and jobs[0][1]=='TEST'
    assert r.status()['last_job_id']=='job-1'
    assert r.status()['hardware_execution'] is False
    assert r.datagram(packet(BODY), PEER)==[wire(b'\xcc')]
    assert len(jobs)==1  # repeated final packet cannot produce a second job


def test_checksum_reject_does_not_create_transfer(receiver):
    r,jobs,_=receiver
    assert r.datagram(b'\0\0'+wire(BODY),PEER)==[wire(b'\xcf')]
    assert not jobs and r.active is None


@pytest.mark.parametrize('data',[b'\xd8\x2a',b'\xd8\x01',b'\xd9\x00'+b'\0'*6,
                                b'\xa5\x50\x05',b'\xe8\x00',b'\xe8\x03'])
def test_controls_cannot_home_fire_move_delete_or_run(receiver,data):
    r,jobs,_=receiver
    assert r.datagram(packet(data),PEER)==[wire(b'\xcd')]
    assert r.datagram(data,PEER,realtime=True)==[b'\xcd']
    assert not jobs and r.active is None


def test_split_filename_and_coordinates_reassembled(receiver):
    r,jobs,_=receiver
    for part in [BODY[:5],BODY[5:14],BODY[14:]]:
        assert r.datagram(packet(part),PEER)==[wire(b'\xcc')]
    assert jobs[0][0]==wire(BODY) and jobs[0][1]=='TEST'


def test_competing_client_does_not_interleave(receiver):
    r,jobs,_=receiver
    assert r.datagram(packet(BODY[:-1]),PEER)==[wire(b'\xcc')]
    assert r.datagram(packet(BODY),('127.0.0.2',40200))==[wire(b'\xcd')]
    assert r.datagram(packet(b'\xd7'),PEER)==[wire(b'\xcc')]
    assert len(jobs)==1 and jobs[0][0]==wire(BODY)


def test_ambiguous_repeat_quarantines_instead_of_double_geometry(receiver):
    r,jobs,_=receiver
    part=packet(BODY[:-1])
    r.datagram(part,PEER)
    assert r.datagram(part,PEER)==[wire(b'\xcd')]
    assert r.active is None and not jobs
    assert list(r.directory.glob('*.interrupted'))


def test_timeout_size_and_restart_do_not_queue(receiver):
    r,jobs,_=receiver
    r.datagram(packet(BODY[:-1]),PEER)
    r.active['last']-=31
    assert r.status()['active_transfer'] is None and not jobs
    r.replays.clear(); r.max_bytes=4
    assert r.datagram(packet(BODY),PEER)==[wire(b'\xcd')]
    assert not jobs
    (r.directory/'crash.part').write_bytes(b'partial')
    RuidaReceiver(r.directory,lambda *a:None,lambda *a:None)
    assert (r.directory/'crash.interrupted').exists()


def test_storage_failure_never_acknowledges_completion(receiver):
    r,jobs,_=receiver
    def fail(*args):
        raise OSError('disk full')
    r.submit=fail
    assert r.datagram(packet(BODY),PEER)==[wire(b'\xcd')]
    assert not jobs and 'disk full' in r.last_error
    assert r.datagram(packet(BODY),PEER)==[wire(b'\xcd')]


def test_queries_do_not_create_jobs(receiver):
    r,jobs,_=receiver
    reply=r.datagram(packet(b'\xda\x00\x05\x7e'),PEER)
    assert reply[0]==wire(b'\xcc') and len(reply)==2
    assert not jobs and r.active is None


def test_udp_socket_end_to_end_and_shutdown(receiver):
    r,jobs,_=receiver
    listener=RuidaUDP(r,'127.0.0.1',0,0)
    listener.start()
    assert listener.status()['listening']
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.settimeout(2)
        s.sendto(packet(BODY),listener.sockets[0].getsockname())
        assert s.recv(100)==wire(b'\xcc')
        s.sendto(b'\xd8\x2a',listener.sockets[1].getsockname())
        assert s.recv(100)==b'\xcd'
    listener.close()
    assert not listener.status()['listening'] and len(jobs)==1


def test_inspect_rd_geometry_without_driver():
    result=inspect(wire(BODY),0x88)
    assert result['moves']==2 and result['laser_on_moves']==1
    assert result['bounds_mm']==pytest.approx([0,0,2.54,0])
    assert result['nano_translation_available'] is False
    with pytest.raises(ValueError):
        inspect(wire(BODY[:-1]),0x88)
