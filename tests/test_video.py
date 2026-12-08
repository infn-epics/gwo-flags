import pytest
from gwo_ioc import protocol, video
from gwo_ioc.driver import GWODriver
from test_driver import device


def driver():
    d=GWODriver(device());d.connect();d.read([]);return d


@pytest.mark.parametrize('name,path',[
    ('FL2TT002',[(4,2),(5,4),(2,3)]),
    ('FL2TT001',[(4,1),(5,4),(2,3)]),
    ('FL2TR001',[(15,3),(5,3),(2,3)]),
    ('FL2TR002',[(15,4),(5,3),(2,3)]),
    ('FL2A2001',[(15,6),(5,3),(2,3)]),
])
def test_all_camera_routes_and_monitor_consistency(name,path):
    d=driver();before=len(d.transport.commands);d.write('Camera',name)
    assert d.transport.commands[before:]==[protocol.select(a,c) for a,c in path]
    result=d.read(['CameraReadback','CameraState','Monitor','MonitorReadback','Busy'])
    assert result=={'CameraReadback':video.CAMERAS.index(name)+1,'CameraState':2,'Monitor':3,'MonitorReadback':4,'Busy':0}


def test_off_changes_only_final_mux_and_manual_monitor_invalidates_route():
    d=driver();d.write('Camera','FL2TR002');d.read([])
    d.write('Monitor',1);d.read([])
    assert d.read(['CameraReadback','CameraState'])=={'CameraReadback':0,'CameraState':5}
    before=len(d.transport.commands);d.write('Camera','Off')
    assert d.transport.commands[before:]==[b'W0200\r']
    assert d.transport.channels[15]==4 and d.transport.channels[5]==3
    assert d.read(['CameraReadback'])=={'CameraReadback':1}


def test_partial_route_failure_is_reported_without_replay():
    d=driver();original=d.transport.exchange
    def fail(command,**kw):
        if command==b'W0504\r':raise ConnectionError('area mux failed')
        return original(command,**kw)
    d.transport.exchange=fail
    with pytest.raises(ConnectionError):d.write('Camera','FL2TT002')
    assert d.status=='Camera: partial route unconfirmed'
    assert d.transport.channels[4]==2
    assert d.transport.channels[2]==0  # final mux was never switched
    writes=[c for c in d.transport.commands if c.startswith(b'W')]
    d.transport.exchange=original;d.close();d.connect();d.read([])
    assert [c for c in d.transport.commands if c.startswith(b'W')]==writes
    assert d.read(['CameraState'])=={'CameraState':4}


def test_confirmation_needs_all_route_readbacks():
    d=driver();d.write('Camera','FL2TT001');d.transport.channels[4]=2
    d.read([]);assert d.pending is not None
    assert d.read(['CameraState'])=={'CameraState':3}
    d.deadline=0;d.read([])
    assert d.read(['CameraState'])=={'CameraState':4}


def test_site_routes_from_database():
    r=video.routes({'tt':4,'tr':15,'area':5},10,3)
    assert r['FL2TT002']==[(4,2),(5,4),(10,3)]
    assert r['FL2TR002']==[(15,4),(5,3),(10,3)]
    assert video.routes({},10,3) is None
    with pytest.raises(ValueError):video.routes({'tt':4,'tr':15,'area':10},10,3)


def test_startup_adopts_complete_route_without_sending_writes():
    d=GWODriver(device());d.connect()
    for address,channel in d.video_routes['FL2TT001']:
        d.transport.channels[address]=channel
    assert d.read(['Camera','CameraReadback','Monitor'])=={'Camera':2,'CameraReadback':3,'Monitor':3}
    assert not any(c.startswith(b'W') for c in d.transport.commands)


SITE={'tt':4,'tr':15,'area':5,'inj_tt':13,'inj_tr':9,'inj_area':20}


@pytest.mark.parametrize('name,inj',[
    ('FL2TT002',[(13,4),(20,1)]),('FL2TT001',[(13,5),(20,1)]),
    ('FL2TR001',[(9,3),(20,2)]),('FL2TR002',[(9,4),(20,2)]),
    ('FL2A2001',[(9,6),(20,2)]),
])
def test_both_camera_trees_are_switched_and_confirmed(name,inj):
    dev=device();dev.ptli_muxes=SITE
    d=GWODriver(dev);d.connect();d.read([]);d.write('Camera',name)
    assert d.video_routes[name][3:]==inj
    assert all(d.transport.channels[a]==c for a,c in d.video_routes[name])
    route=d.read(['CameraRoute','CameraState'])
    assert route['CameraState']==2 and 'INJ' in route['CameraRoute'] and len(route['CameraRoute'])<=39
    d.transport.channels[20]=0  # INJ tree elsewhere: no longer the whole route
    assert d.read(['CameraReadback'])=={'CameraReadback':0}


def test_inj_muxes_are_all_or_none_and_distinct():
    with pytest.raises(ValueError):video.routes({'tt':4,'tr':15,'area':5,'inj_tt':13},10,3)
    with pytest.raises(ValueError):video.routes({**SITE,'inj_tr':15},10,3)
