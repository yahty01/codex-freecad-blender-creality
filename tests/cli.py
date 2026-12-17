"""Verify the registered tools using an ephemeral local Codex CLI app-server thread."""
from pathlib import Path
import subprocess as sp,json,sys,shutil,threading,os
def locate():
    p=shutil.which("codex.exe")
    if p:return p
    wrapper=shutil.which("codex.cmd")
    if wrapper:
        path=Path(wrapper).resolve().parent
        for parent in (path.parent,path/'node_modules'):
            candidates=list((parent/'@openai').glob('codex*/**/bin/codex.exe'))
            if candidates:return str(candidates[0])
    raise RuntimeError("Pass codex.exe as the first argument")
exe=sys.argv[1] if len(sys.argv)>1 else locate()
print(sp.check_output([exe,'--version']).decode().strip(),flush=True)
p=sp.Popen([exe,'app-server'],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL)
watchdog=threading.Timer(105,p.kill)
watchdog.start()
n=0
def rpc(m,params,notify=False):
    global n
    n+=1
    msg=dict(jsonrpc='2.0',method=m,params=params)
    if not notify:msg['id']=n
    p.stdin.write(json.dumps(msg).encode()+b'\n')
    p.stdin.flush()
    if notify:return
    while True:
        line=p.stdout.readline()
        if not line:raise RuntimeError('Codex CLI exited or timed out: '+m)
        r=json.loads(line)
        if 'method' in r and 'id' in r:raise RuntimeError('Unexpected server request: '+r['method'])
        if r.get('id')==n:
            if 'error' in r:raise RuntimeError(r['error'])
            return r['result']
def call(tool,**a):
    r=rpc('mcpServer/tool/call',dict(threadId=tid,server='maker_local',tool=tool,arguments=a))
    if r.get('isError'):raise RuntimeError(str(r)[:500])
    return json.loads(r['content'][0]['text'])
try:
    rpc('initialize',dict(clientInfo=dict(name='makerstudio_test',title='MakerStudio',version='2.0'),capabilities=dict(experimentalApi=True)))
    rpc('initialized',{},True)
    tid=rpc('thread/start',dict(ephemeral=True,cwd=str(Path.cwd())))['thread']['id']
    d=call('studio_doctor')
    print('maker_local',d['version'],d['ok'],d['FreeCAD'],d['Blender'],d.get('Creality_config_version'),flush=True)
    assert d['version']=='2.0.0' and d['ok']
    print(call('creality_profile'),flush=True)
    assert 'cad_model' in call('studio_help',topic='tools')
    for app in ('FreeCAD','Blender'):
        active=call('live_scene',app=app,action='sessions')['sessions']
        print(app, 'active bridges',len(active),flush=True)
        for s in active:
            reply=call('live_scene',app=app,action='list',session=s['session'])
            print('PID',s['pid'],'objects',len(reply['objects']),flush=True)
    print('CLI connected. MCP read-only checks OK.',flush=True)
finally:
    watchdog.cancel()
    p.stdin.close()
    try:p.wait(timeout=6)
    except sp.TimeoutExpired:p.terminate()
