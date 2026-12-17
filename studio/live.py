"""Client for per-user GUI sessions. One mailbox per GUI, no network listener."""
import uuid,re,time,subprocess as sp,os
from .runtime import BL,FC,ROOT,read,write,Path,local
BASE=Path.home()/'.makerstudio'/'sessions'
ACTIONS='start sessions list select box move resize rotate stl step visible view zoom undo redo screenshot save'.split()
def schema():
    s={'type':'string'}
    v={'type':'array','items':{'type':'number'},'minItems':3,'maxItems':3}
    return dict(type='object',properties=dict(app=dict(s,enum=['FreeCAD','Blender']),session=s,
        action=dict(s,enum=ACTIONS),object=s,document=s,xyz=v,mm=v,ypr=v,path=s,visible={'type':'boolean'},
        view=dict(s,enum='front rear top bottom left right iso'.split()),factor={'type':'number'}),
        required=['app','action'],additionalProperties=False)
def sessions(app):
    result=[]
    for f in BASE.glob('*/ready.json'):
        try:
            if time.time()-f.stat().st_mtime<8 and (r:=read(f))['app']==app:result.append(r)
        except (OSError,ValueError,KeyError):continue
    return result
def call(a):
    app=a['app']
    op=a['action']
    if app not in ('FreeCAD','Blender') or op not in ACTIONS:raise ValueError('app/action')
    BASE.mkdir(parents=True,exist_ok=True)
    if op=='sessions':return dict(sessions=sessions(app))
    if op=='start':
        sid=uuid.uuid4().hex
        d=BASE/sid
        d.mkdir()
        fc=app=='FreeCAD'
        script=d/('start.FCMacro' if fc else 'start.py')
        bridge=ROOT/'studio'/'gui.py'
        code=f"import runpy;runpy.run_path({str(bridge)!r})['attach']({app!r},{sid!r},True)"
        script.write_text(code,encoding='utf8')
        cmd=[FC,script] if fc else [BL,'--factory-startup','--disable-autoexec','--python',script]
        with (d/'launch.log').open('wb') as log:
            proc=sp.Popen(cmd,stdout=log,stderr=sp.STDOUT,stdin=sp.DEVNULL)
        for _ in range(240):
            if (d/'ready.json').exists():return read(d/'ready.json')
            if proc.poll() is not None:break
            time.sleep(.25)
        raise RuntimeError(f'Startup failed: {d}')
    sid=a.get('session')
    if not sid or not re.fullmatch('[a-f0-9]{32}',sid) or sid not in [s['session'] for s in sessions(app)]:raise ValueError('Inspect sessions, GUI not responding or wrong app')
    if op in ('step','stl'):local(a['path'],*(('.step','.stp') if op=='step' else ('.stl',)))
    d=BASE/sid
    key=uuid.uuid4().hex
    tmp=d/(key+'.tmp')
    req=tmp.with_suffix('.in')
    reply=tmp.with_suffix('.out')
    write(tmp,dict(a,expires=time.time()+28))
    tmp.replace(req)
    for _ in range(300):
        if reply.exists():
            r=read(reply)
            reply.unlink()
            if 'error' in r:raise ValueError(r['error'])
            return r
        time.sleep(.1)
    req.unlink(missing_ok=True)
    raise RuntimeError('No response. Inspect scene before retrying.')
