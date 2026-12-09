"""Generate the GWO Phoebus panel: direct selections and independent readbacks."""
from pathlib import Path
from xml.etree import ElementTree as E
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gwo_ioc import video  # noqa: E402

PV = '$(P):$(R):'
NAVY=(24,43,65); INK=(32,48,66); GREY=(237,242,247); MUTED=(91,108,124)
WHITE=(255,255,255); GREEN=(32,151,92); RED=(200,51,61); AMBER=(227,159,35)


def screen():
    root=E.Element('display',version='2.0.0')
    def prop(parent,name,value):
        E.SubElement(parent,name).text=str(value)
    def color(parent,name,rgb):
        E.SubElement(E.SubElement(parent,name),'color',red=str(rgb[0]),green=str(rgb[1]),blue=str(rgb[2]))
    def font(parent,size=14,bold=False):
        E.SubElement(E.SubElement(parent,'font'),'font',family='Liberation Sans',size=str(float(size)),style='BOLD' if bold else 'REGULAR')
    for key,value in dict(name='GWO signal routing',width=960,height=431).items():prop(root,key,value)
    color(root,'background_color',GREY)
    def widget(kind,name,x,y,w,h,pv=None,text=None,bg=None,fg=INK,size=14,bold=False):
        v=E.SubElement(root,'widget',type=kind,version='2.0.0')
        for k,value in dict(name=name,x=x,y=y,width=w,height=h).items():prop(v,k,value)
        if pv:prop(v,'pv_name',PV+pv)
        if text:prop(v,'text',text)
        if bg:color(v,'background_color',bg);prop(v,'transparent','false')
        color(v,'foreground_color',fg);font(v,size,bold)
        if kind in ('label','textupdate'):prop(v,'vertical_alignment',1)
        return v
    def label(text,x,y,w,h=24,**kw):return widget('label',text,x,y,w,h,text=text,**kw)
    def update(pv,x,y,w,h=26,**kw):return widget('textupdate',pv,x,y,w,h,pv=pv,**kw)
    def led(pv,x,y,on=GREEN,off=RED):
        v=widget('led',pv,x,y,18,18,pv=pv);color(v,'on_color',on);color(v,'off_color',off);return v
    widget('rectangle','header',0,0,960,64,bg=NAVY)
    label('GWO signal routing',24,10,600,30,size=22,bold=True,fg=WHITE)
    label('$(P):$(R)',26,40,600,18,size=11,fg=(185,205,225))
    label('Connection',24,83,100,size=12);led('Connected',124,85)
    update('Connected',150,80,150,size=13)
    label('Mode',340,83,50,size=12);update('Simulated',395,80,135,size=13)
    update('WritesEnabled',575,80,170,size=13)
    label('Readback age',775,83,100,size=12);v=update('DataAge',875,80,65,size=13);prop(v,'precision',1);prop(v,'show_units','true')
    for text,x,w in [('Signal',35,170),('Select',230,215),('Actual',470,220),('Status',720,200)]:
        label(text,x,119,w,size=12,bold=True,fg=MUTED)
    # Flag video: pick a zone, then one of its cameras; the IOC routes it to SPIRICON.
    # The SLM, Monitor and Trigger selectors remain IOC PVs but are not on the panel.
    def enabled_by(widget_,pv,name):
        rule=E.SubElement(E.SubElement(widget_,'rules'),'rule',name=name,prop_id='enabled',out_exp='false')
        for expression,value in [('pv0 == 1','true'),('pv0 != 1','false')]:
            prop(E.SubElement(rule,'exp',bool_exp=expression),'value',value)
        prop(rule,'pv_name',PV+pv)
    y=150
    widget('rectangle','VideoCard',20,y,920,134,bg=WHITE)
    label('Flag video',35,y+12,180,28,bold=True,size=17)
    label(f'{len(video.SOURCES)-1} cameras - video only',35,y+45,180,22,size=11,fg=MUTED)
    label('Zone',35,y+71,60,22,size=11,fg=MUTED)
    zone=widget('combo','VideoZone',95,y+67,125,30,pv='VideoZone',bg=WHITE,size=13)
    prop(zone,'items_from_pv','true')
    prop(zone,'tooltip','Choose the zone whose cameras are listed. Does not switch any multiplexer.')
    for index,(zone_name,names) in enumerate(video.ZONES):
        combo=widget('combo','Video '+zone_name,230,y+16,215,36,pv='Video',bg=WHITE,size=15)
        prop(combo,'items_from_pv','false');prop(combo,'enabled','false');prop(combo,'visible','false')
        items=E.SubElement(combo,'items')
        for name in ('Off',)+names:E.SubElement(items,'item').text=name
        prop(combo,'tooltip',f'Route a {zone_name} flag camera to SPIRICON. Does not move the flag. Off disconnects only the analyzer.')
        enabled_by(combo,'CameraCanWrite','Video routing available')
        rule=E.SubElement(combo.find('rules'),'rule',name='Zone shown',prop_id='visible',out_exp='false')
        for expression,value in [(f'pv0 == {index}','true'),(f'pv0 != {index}','false')]:
            prop(E.SubElement(rule,'exp',bool_exp=expression),'value',value)
        prop(rule,'pv_name',PV+'VideoZone')
    update('VideoReadback',470,y+16,220,36,size=17,bold=True)
    state=update('VideoState',720,y+16,200,30,size=14,bold=True)
    rule=E.SubElement(E.SubElement(state,'rules'),'rule',name='Video state color',prop_id='foreground_color',out_exp='false')
    for expression,rgb in [('pv0 < 2',MUTED),('pv0 == 2',GREEN),('pv0 == 3',AMBER),('pv0 == 4',RED),('pv0 == 5',MUTED)]:
        color(E.SubElement(rule,'exp',bool_exp=expression),'value',rgb)
    label('Route',230,y+104,55,22,size=11,fg=MUTED)
    update('CameraRoute',290,y+100,630,28,size=12,fg=MUTED)
    label('Last switch',24,307,110,size=12,bold=True,fg=MUTED)
    update('CommandStatus',140,302,795,30,size=14)
    label('Error',24,349,100,size=12,bold=True,fg=MUTED)
    error=update('LastErrorLong',140,340,795,42,size=12,fg=RED);prop(error,'format',6)
    label('Pick a zone, then a camera: it is switched immediately. Off disconnects only the analyzer.',24,395,910,22,size=12,fg=MUTED)
    E.indent(root)
    return E.tostring(root,encoding='unicode',xml_declaration=True)+'\n'

if __name__=='__main__':
    Path(__file__).with_name('gwo.bob').write_text(screen())
