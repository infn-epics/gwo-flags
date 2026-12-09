import pytest
FINAL={'Linac':1,'Acc. Inj':2,'Acc. Ext':3}
from gwo_ioc import protocol, video
from gwo_ioc.driver import GWODriver
from gwo_ioc.driver import SimulatedTransport, routing_table
from test_driver import device, wiring


def driver():
    d=GWODriver(device());d.connect();d.read([]);return d


@pytest.mark.parametrize('name,path',[
    ('FL2TT002',[(4,2),(5,4),(2,3),(13,4),(20,1)]),
    ('FL2TT001',[(4,1),(5,4),(2,3),(13,5),(20,1)]),
    ('FL2TR001',[(15,3),(5,3),(2,3),(9,3),(20,2)]),
    ('FL2TR002',[(15,4),(5,3),(2,3),(9,4),(20,2)]),
    ('FL2A2001',[(15,6),(5,3),(2,3),(9,6),(20,2)]),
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
    d=driver();d.write('Camera','FL2TT001');d.transport.channels.update({4:2,13:4})  # FL2TT002 on both trees
    d.read([]);assert d.pending is not None
    assert d.read(['CameraState'])=={'CameraState':3}
    d.deadline=0;d.read([])
    assert d.read(['CameraState'])=={'CameraState':4}


def test_site_routes_from_database():
    r=video.routes({'tt':4,'tr':15,'area':5},10,FINAL)
    assert r['FL2TT002 Ext']==[(4,2),(5,4),(10,3)]
    assert r['FL2TR002 Ext']==[(15,4),(5,3),(10,3)]
    assert not {'FL1TS001','FL1TB001','FL1TE001'} & set(r)  # their muxes are not configured
    assert video.routes({},10,FINAL) is None
    with pytest.raises(ValueError):video.routes({'tt':4,'tr':15,'area':10},10,FINAL)


def test_startup_adopts_complete_route_without_sending_writes():
    d=GWODriver(device());d.connect()
    for address,channel in d.video_routes['FL2TT001 Ext']:
        d.transport.channels[address]=channel
    assert d.read(['Camera','CameraReadback','Monitor'])=={'Camera':2,'CameraReadback':3,'Monitor':3}
    assert not any(c.startswith(b'W') for c in d.transport.commands)


SITE={'tt':4,'tr':15,'area':5,'inj_tt':13,'inj_tr':9,'inj_area':20}
FULL={**SITE,'te':19,'linac':12}


@pytest.mark.parametrize('name,inj',[
    ('FL2TT002',[(13,4),(20,1)]),('FL2TT001',[(13,5),(20,1)]),
    ('FL2TR001',[(9,3),(20,2)]),('FL2TR002',[(9,4),(20,2)]),
    ('FL2A2001',[(9,6),(20,2)]),
])
def test_both_camera_trees_are_switched_and_confirmed(name,inj):
    dev=device();dev.ptli_muxes=SITE
    d=GWODriver(dev);d.connect();d.read([]);d.write('Camera',name)
    assert d.video_routes[name+' Ext'][3:]==inj
    assert all(d.transport.channels[a]==c for a,c in d.video_routes[name+' Ext'])
    route=d.read(['CameraRoute','CameraState'])
    assert route['CameraState']==2 and 'INJ' in route['CameraRoute'] and len(route['CameraRoute'])<=39
    d.transport.channels[20]=0  # INJ tree elsewhere: no longer the whole route
    assert d.read(['CameraReadback'])=={'CameraReadback':0}


def test_inj_muxes_are_all_or_none_and_distinct():
    with pytest.raises(ValueError):video.routes({'tt':4,'tr':15,'area':5,'inj_tt':13},10,FINAL)
    with pytest.raises(ValueError):video.routes({**SITE,'inj_tr':15},10,FINAL)
    with pytest.raises(ValueError):video.routes({**SITE,'spare':30},10,FINAL)


# Every source of DEVIL661.DBSta %GWO: leaf/area/final channels at the site addresses.
DEVIL661={
    'FL1TS001':[(12,1),(10,1)],'FL1L1001':[(12,2),(10,1)],'V11L1002':[(12,3),(10,1)],
    'FL1L2001':[(12,4),(10,1)],'FL1L2002':[(12,5),(10,1)],'BPFTM001':[(12,6),(10,1)],
    'FL1TB001':[(13,2),(20,1),(10,2)],'FL1TB002':[(13,3),(20,1),(10,2)],
    'FL1TT001':[(4,3),(5,4),(10,3)],'FL1TT002':[(4,4),(5,4),(10,3)],'FL1TT003':[(4,5),(5,4),(10,3)],
    'FL1PL101':[(4,6),(5,4),(10,3)],'V11PL001':[(5,6),(10,3)],
    'FL1TP001':[(19,1),(5,5),(10,3)],'FL1TP002':[(19,2),(5,5),(10,3)],'FL1TE001':[(19,3),(5,5),(10,3)],
    'FL1TE002':[(19,4),(5,5),(10,3)],'FL1TE003':[(19,5),(5,5),(10,3)],'FL1EL101':[(19,6),(5,5),(10,3)],
    'FL2TT001 Ext':[(4,1),(5,4),(10,3),(13,5),(20,1)],'FL2TT002 Ext':[(4,2),(5,4),(10,3),(13,4),(20,1)],
    'FL2TL001 Ext':[(15,1),(5,3),(10,3),(9,1),(20,2)],'FL2TL002 Ext':[(15,2),(5,3),(10,3),(9,2),(20,2)],
    'FL2TR001 Ext':[(15,3),(5,3),(10,3),(9,3),(20,2)],'FL2TR002 Ext':[(15,4),(5,3),(10,3),(9,4),(20,2)],
    'FL2A1001 Ext':[(15,5),(5,3),(10,3),(9,5),(20,2)],'FL2A2001 Ext':[(15,6),(5,3),(10,3),(9,6),(20,2)],
}


# "<flag> Inj": the V12 camera through mux 20 to final input 2, then the EXT tree as before.
DEVIL661.update({k.replace(' Ext',' Inj'):v[3:]+[(10,2)]+v[:2] for k,v in list(DEVIL661.items()) if k.endswith(' Ext')})


def test_every_devil661_source_has_its_route_and_one_zone():
    r=video.routes(FULL,10,FINAL)
    assert {n:v for n,v in r.items() if n!='Off'}==DEVIL661
    assert sorted(video.ZONE_OF)==sorted(DEVIL661) and len(video.SOURCES)==len(DEVIL661)+1==36
    for name,route in r.items():
        channels=dict(route)
        assert video.actual_source(r,channels)==name  # no route is contained in another
        assert len(video.describe(r,name))<=39


@pytest.mark.parametrize('name',video.SOURCES)
def test_video_pv_routes_each_source_and_follows_its_zone(name):
    d=driver();before=len(d.transport.commands);d.write('Video',name)
    route=d.video_routes[name]
    assert d.transport.commands[before:]==[protocol.select(a,c) for a,c in route if c]
    result=d.read(['Video','VideoReadback','VideoState','VideoZone','Monitor','Camera','CameraState'])
    assert result['VideoReadback']==name and result['VideoState']==(1 if name=='Off' else 2)
    if name!='Off':
        assert result['VideoZone']==video.ZONE_NAMES.index(video.ZONE_OF[name])
        assert result['Monitor']==('Off','Linac','Acc. Inj','Acc. Ext').index(video.final_input(name))
    assert result['CameraState']==(2 if video.camera_index(name)>0 else 1 if name=='Off' else 5)


def test_video_zone_is_display_only_and_unknown_source_is_refused():
    d=driver();before=len(d.transport.commands)
    d.write('VideoZone',6);assert d.read(['VideoZone'])=={'VideoZone':6}
    assert not [c for c in d.transport.commands[before:] if c.startswith(b'W')]
    with pytest.raises(ValueError):d.write('VideoZone',7)
    with pytest.raises(ValueError):d.write('Video','FL9XX001')


def test_read_only_ioc_refuses_video_but_allows_zone():
    d=GWODriver(device(simulate=False,routing=wiring(),ptli_muxes=FULL),
                transport=SimulatedTransport(routing_table(wiring(),False)))
    d.connect();d.read([])
    with pytest.raises(PermissionError):d.write('Video','FL1TE001')
    d.write('VideoZone',2);assert d.read(['VideoZone'])=={'VideoZone':2}
    assert not any(c.startswith(b'W') for c in d.transport.commands)


def test_startup_adopts_any_source_and_its_zone():
    d=GWODriver(device());d.connect()
    for address,channel in d.video_routes['FL1TE002']:
        d.transport.channels[address]=channel
    assert d.read(['Video','VideoZone','VideoState','Camera'])=={
        'Video':'FL1TE002','VideoZone':video.ZONE_NAMES.index('TE / EL'),'VideoState':2,'Camera':0}
    assert not any(c.startswith(b'W') for c in d.transport.commands)


def test_inj_and_ext_differ_only_in_the_analyzer_input():
    d=driver();d.write('Video','FL2TR001 Ext');d.read([])
    before=len(d.transport.commands);d.write('Video','FL2TR001 Inj')
    assert [c for c in d.transport.commands[before:] if c.startswith(b'W')]==[b'W0202\r']
    r=d.read(['VideoReadback','Camera','CameraState','MonitorReadback','CameraRoute'])
    assert r['VideoReadback']=='FL2TR001 Inj' and r['MonitorReadback']==3  # Acc. Inj
    assert r['CameraState']==5 and r['CameraRoute']=='9/3 -> 20/2 -> 2/2, EXT 15/3 -> 5/3'
    d.write('Camera','FL2TR001');d.read([])
    assert d.read(['VideoReadback','Camera'])=={'VideoReadback':'FL2TR001 Ext','Camera':3}


def test_without_inj_muxes_only_ext_sources_exist():
    r=video.routes({'tt':4,'tr':15,'area':5},10,FINAL)
    assert 'FL2A1001 Ext' in r and not [n for n in r if n.endswith(' Inj')]
