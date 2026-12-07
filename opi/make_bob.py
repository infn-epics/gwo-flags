"""Generate the GWO Phoebus panel. Enum PVs perform switching directly."""
from pathlib import Path
from xml.etree import ElementTree as E


def screen():
    root = E.Element('display', version='2.0.0')
    def prop(parent, name, value):
        E.SubElement(parent, name).text = str(value)
    prop(root,'name','GWO diagnostic routing'); prop(root,'width',900); prop(root,'height',450)
    macros=E.SubElement(root,'macros'); prop(macros,'P','TEST:DIAG'); prop(macros,'R','GWO')
    def widget(kind, name, x,y,w,h, pv=None, text=None):
        v=E.SubElement(root,'widget',type=kind,version='2.0.0')
        for k,value in dict(name=name,x=x,y=y,width=w,height=h).items(): prop(v,k,value)
        if pv: prop(v,'pv_name','$(P):$(R):'+pv)
        if text: prop(v,'text',text)
        return v
    widget('label','title',20,15,640,35,text='GWO diagnostic routing — $(P):$(R)')
    widget('label','Connected label',680,20,110,24,text='Connected')
    widget('led','Connected',800,20,25,25,pv='Connected')
    widget('label','Simulation label',20,60,100,24,text='Simulation')
    widget('led','Simulated',125,60,25,25,pv='Simulated')
    widget('label','Writable label',210,60,110,24,text='Writes enabled')
    widget('led','WritesEnabled',330,60,25,25,pv='WritesEnabled')
    for x,w,text in [(20,120,'Signal'),(160,220,'Selection'),(420,220,'Readback'),(670,90,'Channel'),(780,100,'Mismatch')]:
        widget('label',text,x,115,w,25,text=text)
    for i,(name,label) in enumerate([('SLM','Acc. SLM'),('Monitor','Monitor'),('Trigger','Trigger')]):
        y=155+55*i
        widget('label',label,20,y,120,30,text=label)
        v=widget('combo',name,160,y,220,30,pv=name); prop(v,'items_from_pv','true')
        widget('textupdate',name+'Readback',420,y,220,30,pv=name+'Readback')
        widget('textupdate',name+'Channel',680,y,80,30,pv=name+'Channel')
        widget('led',name+'Mismatch',805,y,25,25,pv=name+'Mismatch')
    widget('label','Command status label',20,330,140,25,text='Command status')
    widget('textupdate','CommandStatus',170,330,700,25,pv='CommandStatus')
    widget('label','Last error label',20,365,140,25,text='Last error')
    v=widget('textupdate','LastErrorLong',170,365,700,35,pv='LastErrorLong'); prop(v,'format',6)
    widget('label','Help',20,415,850,24,text='Selection switches immediately. Readback comes from the device. Configure Moxa serial settings separately.')
    E.indent(root)
    return E.tostring(root,encoding='unicode',xml_declaration=True)+'\n'

if __name__=='__main__':
    Path(__file__).with_name('gwo.bob').write_text(screen())
