from types import SimpleNamespace
import socket
import threading
import time

import pytest
from gwo_ioc import protocol
from gwo_ioc.driver import GWODriver, SocketTransport, SimulatedTransport, routing_table, CHOICES


def device(**kw):
    return SimpleNamespace(**(dict(simulate=True,enable_writes=False,routing={},timeout=0.1,
        command_timeout=0.2,poll_period=0.1,server='127.0.0.1',port=4001,character_delay=0)|kw))


def wiring():
    return {n:{'address':i,'channels':list(range(1,len(labels)))} for i,(n,labels) in enumerate(CHOICES.items(),1)}


def test_frames_and_all_status_codes():
    assert protocol.query(0xAB)==b'RAB\r'
    assert protocol.select(0xAB,6)==b'WAB06\r'
    assert protocol.select(1,0)==b'W0100\r'
    protocol.acknowledgement(b'W0A0\r',10,0)
    protocol.acknowledgement(b'W0A00\r',10,0)
    protocol.acknowledgement(b'Wab6\r',0xAB,6)
    for code,channel in protocol.STATUS_CHANNEL.items():
        assert protocol.readback(f'RAB{code:02X}\r'.encode(),0xAB)==channel
    for frame in [b'RAB\r',b'RABC3\r',b'RACC1\r',b'RABC1',b'WAB01\r',b'C1\r']:
        with pytest.raises(ValueError):protocol.readback(frame,0xAB)
    with pytest.raises(ValueError):protocol.acknowledgement(b'WAB02\r',0xAB,1)
    for bad in [0,256,1.5,True]:
        with pytest.raises(ValueError):protocol.query(bad)
    for bad in [-1,7,0.5,True]:
        with pytest.raises(ValueError):protocol.select(1,bad)


def test_routing_validation():
    with pytest.raises(ValueError,match='Missing routing'):routing_table({},False)
    r=wiring();r['SLM']['channels']=[1,1]
    with pytest.raises(ValueError,match='distinct'):routing_table(r,False)
    r=wiring();r['Monitor']['address']=1
    with pytest.raises(ValueError,match='distinct GWO'):routing_table(r,False)


def test_simulator_exercises_codec_and_off():
    d=GWODriver(device());d.connect();d.read([])
    for name,choices in CHOICES.items():
        for index in range(len(choices)):
            d.write(name,index)
            v=d.read([name,name+'Readback',name+'Channel',name+'Mismatch','CanWrite'])
            assert list(v.values())==[index,index+1,index,0,1]
    assert any(c.startswith(b'W') for c in d.transport.commands)
    with pytest.raises(ValueError):d.write('SLM',0.5)
    with pytest.raises(ValueError):d.write('SLM',3)
    with pytest.raises(PermissionError):d.write('Connected',1)


def live_driver(**kw):
    cfg=device(simulate=False,routing=wiring(),**kw)
    bus=SimulatedTransport(routing_table(cfg.routing,False))
    d=GWODriver(cfg,bus);d.connect();return d,bus


def test_startup_adopts_readback_without_writes_and_readonly_refuses():
    d,bus=live_driver();bus.channels[1]=2
    assert d.status == 'No switches requested'
    assert d.read(['SLM','SLMReadback','SLMMismatch'])=={'SLM':2,'SLMReadback':3,'SLMMismatch':0}
    assert all(c.startswith(b'R') for c in bus.commands)
    with pytest.raises(PermissionError):d.write('SLM',1)
    d.close();d.connect();d.read([])
    assert all(c.startswith(b'R') for c in bus.commands)


def test_confirmation_pending_timeout_and_stale_refusal():
    d,bus=live_driver(enable_writes=True)
    with pytest.raises(ConnectionError):d.write('SLM',1)
    d.read([]);d.write('SLM',1)
    with pytest.raises(RuntimeError):d.write('Monitor',1)
    assert d.read(['SLMReadback','Busy'])=={'SLMReadback':2,'Busy':0}
    assert d.status=='SLM: confirmed'
    d.write('Monitor',2);bus.channels[2]=0;d.deadline=0
    assert d.read(['MonitorState','MonitorMismatch'])=={'MonitorState':4,'MonitorMismatch':1}
    assert d.status=='Monitor: readback timeout'
    bus.channels[2]=2
    assert d.read(['MonitorState','MonitorMismatch'])=={'MonitorState':2,'MonitorMismatch':0}
    d.last_good=0
    with pytest.raises(ConnectionError):d.write('SLM',2)


def test_echo_cannot_confirm_actual_hardware_and_no_replay():
    d,bus=live_driver(enable_writes=True);d.read([]);d.write('SLM',1)
    bus.channels[1]=0
    assert d.read(['Busy','SLMState'])=={'Busy':1,'SLMState':3}
    d.close();d.connect();d.read([])
    assert len([x for x in bus.commands if x.startswith(b'W')])==1
    assert d.read(['SLMState'])=={'SLMState':4}
    bus.channels[1]=6
    assert d.read(['SLMReadback','SLMState'])=={'SLMReadback':0,'SLMState':5}


def tcp_reply(parts):
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen()
    port=listener.getsockname()[1]
    def serve():
        with listener:
            conn,_=listener.accept()
            with conn:
                request=b''
                while b'\r' not in request:request+=conn.recv(64)
                assert request==b'R01\r'
                for part in parts:
                    conn.sendall(part)
                time.sleep(0.15)
    t=threading.Thread(target=serve);t.start()
    return port,t


def test_fragmented_and_coalesced_echo_plus_reply():
    port,t=tcp_reply([b'R01\rR0',b'1C',b'1\r'])
    transport=SocketTransport('127.0.0.1',port,0.1,0)
    try:
        transport.connect()
        assert transport.exchange(b'R01\r',skip_echo=True)==b'R01C1\r'
    finally:transport.close();t.join(2)


def test_echo_only_fails_and_closes_stream():
    port,t=tcp_reply([b'R01\r'])
    transport=SocketTransport('127.0.0.1',port,0.05,0)
    try:
        transport.connect()
        with pytest.raises((TimeoutError,socket.timeout)):transport.exchange(b'R01\r',skip_echo=True)
        assert transport.sock is None
    finally:transport.close();t.join(2)


def test_real_transport_selected_without_connecting():
    d=GWODriver(device(simulate=False,routing=wiring(),server='192.168.190.51'))
    assert isinstance(d.transport,SocketTransport)
    assert (d.transport.host,d.transport.port)==('192.168.190.51',4001)
    assert d.transport.sock is None
