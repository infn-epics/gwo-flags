import json
from types import SimpleNamespace
import socket
import threading
import time

import pytest
from gwo_ioc.driver import GWODriver, SocketTransport, VisaTransport, load_profile


def device(**kw):
    d=dict(simulate=True,enable_writes=False,profile='',timeout=0.2,command_timeout=0.2,
           transport='socket',server='127.0.0.1',port=4001,visa_resource='',visa_backend='@py')
    return SimpleNamespace(**(d|kw))


@pytest.fixture
def profile(tmp_path):
    p={'verified':True,'termination':'\r','selectors':{n:{'query':f'{n}?','set':f'{n} {{channel}}',
       'response':r'CH=(?P<channel>\d+)','ack':'OK','channels':dict(zip(labels,range(1,len(labels)+1)))}
       for n,labels in {'SLM':['Electrons','Positrons'],'Monitor':['Linac','Acc. Inj','Acc. Ext'],'Trigger':['Injection','Extraction']}.items()}}
    path=tmp_path/'profile.json'; path.write_text(json.dumps(p)); return str(path)


class FakeTransport:
    def __init__(self):
        self.channels=dict(SLM=1,Monitor=1,Trigger=1); self.messages=[]; self.reply=''
    def connect(self): pass
    def close(self): pass
    def write(self,text):
        self.messages.append(text)
        if text.endswith('?'): self.reply=f'CH={self.channels[text[:-1]]}'
        else:
            name,ch=text.split(); self.channels[name]=int(ch); self.reply='OK'
    def readline(self): return self.reply


def test_simulation():
    d=GWODriver(device()); d.connect()
    for name,count in [('SLM',2),('Monitor',3),('Trigger',2)]:
        for index in range(count):
            d.write(name,index)
            v=d.read([name,name+'Readback',name+'Channel',name+'Mismatch'])
            assert list(v.values())==[index,index+1,index+1,0]
    with pytest.raises(ValueError): d.write('Monitor',3)
    with pytest.raises(ValueError): d.write('SLM',0.5)
    with pytest.raises(PermissionError): d.write('Connected',1)


def test_no_unverified_hardware(profile):
    p=json.loads(open(profile).read()); p['verified']=False
    open(profile,'w').write(json.dumps(p))
    with pytest.raises(ValueError,match='not verified'): GWODriver(device(simulate=False,profile=profile))


def test_live_readonly_and_confirmation(profile):
    t=FakeTransport(); d=GWODriver(device(simulate=False,profile=profile),t); d.connect()
    assert d.read(['SLMReadback'])=={'SLMReadback':1}
    with pytest.raises(PermissionError): d.write('SLM',1)
    assert not any(' ' in m for m in t.messages)
    d.device.enable_writes=True; d.write('SLM',1)
    assert d.status=='Awaiting readback'
    with pytest.raises(RuntimeError): d.write('Trigger',1)
    assert d.read(['SLMReadback'])=={'SLMReadback':2}
    assert d.status=='Confirmed'


def test_mismatch_and_timeout(profile):
    t=FakeTransport(); d=GWODriver(device(simulate=False,profile=profile,enable_writes=True),t)
    d.write('Monitor',2); t.channels['Monitor']=1; d.deadline=0
    assert d.read(['MonitorMismatch'])=={'MonitorMismatch':1}
    assert d.status=='Readback timeout'
    t.channels['Monitor']=99
    assert d.read(['MonitorReadback'])=={'MonitorReadback':0}


def test_bad_reply(profile):
    t=FakeTransport(); d=GWODriver(device(simulate=False,profile=profile),t)
    t.readline=lambda:'garbage'
    with pytest.raises(ValueError,match='unexpected serial reply'): d.read(['SLMReadback'])


def test_partial_tcp_reply():
    listener=socket.socket(); listener.bind(('127.0.0.1',0)); listener.listen()
    def serve():
        with listener:
            conn,_=listener.accept()
            with conn:
                assert conn.recv(100)==b'Q\r'
                for chunk in [b'CH',b'=2',b'\rNEXT\r']:
                    conn.sendall(chunk)
    thread=threading.Thread(target=serve); thread.start()
    transport=SocketTransport('127.0.0.1',listener.getsockname()[1],1,'\r')
    transport.connect(); transport.write('Q')
    assert transport.readline()=='CH=2'; assert transport.readline()=='NEXT'
    transport.close(); thread.join(timeout=2)


def test_visa_resource(monkeypatch):
    import sys
    class Instrument:
        def close(self): pass
    inst=Instrument()
    class RM:
        def __init__(self,backend): assert backend=='@py'
        def open_resource(self,res):
            assert res=='TCPIP::192.168.190.51::4001::SOCKET'; return inst
        def close(self): pass
    monkeypatch.setitem(sys.modules,'pyvisa',SimpleNamespace(ResourceManager=RM))
    t=VisaTransport('TCPIP::192.168.190.51::4001::SOCKET',2,'\r'); t.connect()
    assert inst.timeout==2000; assert inst.read_termination=='\r'; t.close()
