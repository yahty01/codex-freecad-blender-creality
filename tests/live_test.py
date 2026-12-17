"""Run in separate visible test instances only. Never attaches to any earlier process."""
from studio.live import call,sessions
from studio.runtime import ROOT,HOME,BL,FC,worker,read
import subprocess as sp,sys,time,uuid
from pathlib import Path
lab=HOME/'Tests'/uuid.uuid4().hex[:8]
def test(app,installed):
    if installed:
        cmd=[FC] if app=='FreeCAD' else [BL,'--factory-startup','--disable-autoexec','--addons','makerstudio']
        with (lab/(app+'.log')).open('wb') as log:
            proc=sp.Popen(cmd,stdout=log,stderr=sp.STDOUT,stdin=sp.DEVNULL)
        for _ in range(160):
            match=[m for m in sessions(app) if m['pid']==proc.pid]
            if match:break
            if proc.poll() is not None:break
            time.sleep(.5)
        if not match:raise RuntimeError(f'{app} extension not loaded, log in {lab}')
        s=match[0]
    else:s=call(dict(app=app,action='start'))
    print(app,'PID',s['pid'],flush=True)
    time.sleep(2)
    def run(action,**args):
        r=call(dict(app=app,session=s['session'],action=action,**args))
        print(action,'OK',r.get('image',r.get('saved','')),flush=True)
        return r
    init=run('list')
    if app=='FreeCAD':assert not init.get('objects')
    else:assert not init['file']
    before={o['name'] for o in init['objects']}
    obj=next(o['name'] for o in run('box',mm=[24,16,6])['objects'] if o['name'] not in before)
    assert obj in run('select',object=obj)['selected']
    pos=next(o['position'] for o in run('move',xyz=[1,2,3])['objects'] if o['name']==obj)
    assert all(abs(v-i)<.001 for i,v in enumerate(pos,1))
    run('resize',mm=[22,16,6])
    run('rotate',ypr=[30,0,0])
    run('undo')
    run('redo')
    for visible in (False,True):
        r=run('visible',object=obj,visible=visible)
        assert next(o['visible'] for o in r['objects'] if o['name']==obj)==visible
    run('zoom',object=obj,factor=1.1)
    for view in 'front rear top bottom left right iso'.split():run('view',view=view)
    if app=='FreeCAD':run('step',path=str(lab/'model/part.step'))
    run('stl',path=str(lab/'model/part.stl'))
    assert Path(run('save')['saved']).stat().st_size>1000
    time.sleep(1)
    assert Path(run('screenshot')['image']).read_bytes()[:8]==b'\x89PNG\r\n\x1a\n'
if __name__=='__main__':
    print(lab,flush=True)
    worker('cad',read(ROOT/'tests/plate.json'),lab/'model')
    for app in sys.argv[1:]:
        if app in ('FreeCAD','Blender'):test(app,'--installed' in sys.argv)
