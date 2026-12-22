from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import yaml
from gwo_ioc import video

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'opi'))
import make_bob  # noqa: E402

FLAG_RECORDS={'Move','Position','LimitIn','LimitOut','Busy','CommandStatus','Lamp1','Lamp1Readback',
              'Lamp2','Lamp2Readback','ValveIn','ValveOut'}
FLAG_RECORDS_OF={**{f:FLAG_RECORDS for f in make_bob.CARD_OF},**{c:{'Online','Errors','WritesEnabled'} for c in make_bob.CARDS}}

def test_opi_pvs_match_config():
    config=yaml.safe_load((ROOT/'src/gwo_ioc/config.yaml').read_text())
    names=set(config['arguments']['inputs']) | set(config['arguments']['outputs'])
    names |= {'Connected','LastError','LastErrorLong','DataAge'}
    display=ET.parse(ROOT/'opi/gwo.bob')
    for pv in display.findall('.//pv_name'):
        if pv.text.startswith('$(P):$(R):'):
            assert pv.text.removeprefix('$(P):$(R):') in names
        else:  # the RTEMS VME flag IOC: records of VMIO12 R1-0 vmio12Flag/vmio12Card.template
            _, device, record = pv.text.split(':')
            assert device in FLAG_RECORDS_OF and record in FLAG_RECORDS_OF[device], pv.text
    # flag video only: the SLM, Monitor and Trigger selectors are not on the panel
    assert not [p.text for p in display.findall('.//pv_name') if any(n in p.text for n in ('SLM','Monitor','Trigger'))]
    combos=[w for w in display.findall('.//widget') if w.get('type')=='combo']
    assert {w.findtext('pv_name') for w in combos} == {'$(P):$(R):'+n for n in ('Video','VideoZone')}
    # one Video list per zone, shown only for its VideoZone index, covering every source once
    lists=[w for w in combos if w.findtext('pv_name')=='$(P):$(R):Video']
    shown=[]
    for index,(zone,names) in enumerate(video.ZONES):
        w=lists[index]
        assert [i.text for i in w.findall('items/item')]==['Off',*names]
        rule=w.find("rules/rule[@prop_id='visible']")
        assert rule.findtext('pv_name')=='$(P):$(R):VideoZone' and f'pv0 == {index}' in ET.tostring(rule,encoding='unicode')
        shown+=names
    assert len(lists)==len(video.ZONES) and sorted(shown)==sorted(video.SOURCES[1:])


def test_every_flag_has_one_row_with_move_lights_and_its_video():
    display=ET.parse(ROOT/'opi/gwo.bob')
    widgets=display.findall('.//widget')
    moves=[w for w in widgets if w.find("actions/action/pv_name") is not None
           and w.find("actions/action/pv_name").text.endswith(':Move')]
    assert sorted(w.find('actions/action/pv_name').text.split(':')[1] for w in moves)==sorted(2*list(make_bob.CARD_OF))
    assert {w.find('actions/action/value').text for w in moves}=={'0','1'}
    lights=[w.findtext('pv_name') for w in widgets if w.get('type')=='bool_button']
    assert sorted(lights)==sorted(f'$(P):{f}:Lamp{n}' for f in make_bob.CARD_OF for n in (1,2))
    # move and lights stay disabled unless the flag's own card is online and writable
    for w in moves+[w for w in widgets if w.get('type')=='bool_button']:
        flag=(w.findtext('pv_name') or w.find('actions/action/pv_name').text).split(':')[1]
        rule=w.find("rules/rule[@prop_id='enabled']")
        card=make_bob.CARD_OF[flag]
        assert [p.text for p in rule.findall('pv_name')]==[f'$(P):{card}:WritesEnabled',f'$(P):{card}:Online']
        assert w.findtext('enabled')=='false'
    sources=[w.find('actions/action/value').text for w in widgets if w.find("actions/action/pv_name") is not None
             and w.find('actions/action/pv_name').text=='$(P):$(R):Video']
    assert sorted(sources)==sorted(video.SOURCES[1:])


def test_each_widget_has_one_rules_block():
    # Phoebus keeps a single <rules>: a second one silently drops the first (e.g. the zone visibility)
    display=ET.parse(ROOT/'opi/gwo.bob')
    assert not [w.findtext('name') for w in display.findall('.//widget') if len(w.findall('rules'))>1]
