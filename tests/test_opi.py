from pathlib import Path
import xml.etree.ElementTree as ET
import yaml
from gwo_ioc import video

ROOT=Path(__file__).resolve().parents[1]

def test_opi_pvs_match_config():
    config=yaml.safe_load((ROOT/'src/gwo_ioc/config.yaml').read_text())
    names=set(config['arguments']['inputs']) | set(config['arguments']['outputs'])
    names |= {'Connected','LastError','LastErrorLong','DataAge'}
    display=ET.parse(ROOT/'opi/gwo.bob')
    for pv in display.findall('.//pv_name'):
        assert pv.text.startswith('$(P):$(R):')
        assert pv.text.removeprefix('$(P):$(R):') in names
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
