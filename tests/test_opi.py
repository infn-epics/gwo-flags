from pathlib import Path
import xml.etree.ElementTree as ET
import yaml

ROOT=Path(__file__).resolve().parents[1]

def test_opi_pvs_match_config():
    config=yaml.safe_load((ROOT/'src/gwo_ioc/config.yaml').read_text())
    names=set(config['arguments']['inputs']) | set(config['arguments']['outputs'])
    names |= {'Connected','LastError','LastErrorLong','DataAge'}
    display=ET.parse(ROOT/'opi/gwo.bob')
    for pv in display.findall('.//pv_name'):
        assert pv.text.startswith('$(P):$(R):')
        assert pv.text.removeprefix('$(P):$(R):') in names
    # only the signals of CD-15 Table 1
    assert not [p.text for p in display.findall('.//pv_name') if 'Trigger' in p.text]
    assert {w.findtext('pv_name') for w in display.findall('.//widget') if w.get('type')=='combo'} == {
        '$(P):$(R):'+n for n in ('SLM','Monitor','Camera')}
