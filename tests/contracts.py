"""MCP compatibility and project persistence harness."""
import os,uuid,sys,json
from pathlib import Path
from tests.integration import Client,fixture
home=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path.home()/'Documents/MakerStudio/Tests'
os.environ['MAKER_HOME']=str(home/('contracts-'+uuid.uuid4().hex[:8]))
c=Client()
try:
    assert c.call('studio_doctor')['ok']
    assert 'SPARKX' in c.call('print_workflow')
    for topic in ['creality','tools','cad','blender']:assert len(c.call('studio_help',topic=topic))>500
    assert c.call('creality_profile')['machine']
    assert c.call('creality_catalog')['nozzles']
    c.call('live_scene',app='Blender',action='sessions')
    assert c.call('blender_text',text='АБВ',size_mm=15,depth_mm=1)['volume']>0
    assert c.call('freecad_build',parts=[dict(shape='Box',size=[12,10,8],xyz=[0,0,0])])['mm']==[12,10,8]
    def proj(action,**kw):return c.call('project',project='Bracket',action=action,**kw)
    assert proj('new')['history']==[]
    assert 'Bracket' in proj('list')['projects']
    first=c.call('cad_model',project='Bracket',**fixture('plate'),variants=[{'L':61}],preview=True)
    tag=first['version']
    assert proj('parameters',version=tag)['parameters']['L']==60
    new=proj('revise',version=tag,parameters={'L':72})
    assert proj('compare',version=tag,other=new['version'])['delta_mm']==[12,0,0]
    restored=proj('restore',version=tag)
    assert len(proj('history')['history'])==3
    assert (Path(restored['folder'])/'variant_01/part.stl').is_file()
    assert Path(restored['files']['part.stl']).read_bytes()==Path(first['files']['part.stl']).read_bytes()
    assert c.rpc('tools/call',name='project',arguments={'action':'new','project':'../escape'})['isError']
    r=c.call('creality_3mf',verify=True,parts=[dict(path=first['files']['part.stl'],color='#ff0000'),dict(path=first['files']['part.stl'],color='#00ff00',offset=[0,40,0])])
    assert r['tool_changes_verified']
    print('OK',os.environ['MAKER_HOME'])
finally:c.close()
