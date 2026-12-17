"""Local installation, backup and rollback. Never rewrites unrelated TOML sections."""
import FreeCAD
import hashlib, json, os, sys, tomllib, argparse, uuid, datetime, re, subprocess as sp
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from studio.runtime import PY, BL, diagnostics
from studio import VERSION
LEGACY={'maker.cmd':'ad6e7cffe4631b580dc3265fd5f7b7cde0f083a896c858a7c6f5d54b686056e7',
        'SKILL.md':'fa57c0ac2be1d7c9158c4ec9b6035857b9c42b27a59be35ca708b4427a7e5a0b'}
def digest(data):
    return None if data is None else hashlib.sha256(data).hexdigest()
def get(p):
    return p.read_bytes() if p.exists() else None
def encoded(obj):
    return json.dumps(obj,ensure_ascii=False,indent=2).encode()
def put(path,data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name('.maker-'+uuid.uuid4().hex)
    with tmp.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)
def check(path):
    if path.is_symlink() or path.resolve()!=path.absolute():raise RuntimeError('Redirected path: '+str(path))
def targets(test=None):
    if test:
        root=test/'.codex'
        fc=test/'FreeCAD'
        bl=test/'Blender'
    else:
        import FreeCAD
        root=Path(os.getenv('CODEX_HOME') or Path.home()/'.codex').resolve()
        fc=Path(FreeCAD.getUserAppDataDir()).resolve()
        ver=re.search(r'\d+\.\d+',BL.parent.name)
        if not ver:raise RuntimeError('Blender version directory not detected')
        bl=Path(os.environ['APPDATA'])/'Blender Foundation'/'Blender'/ver[0]
    return dict(server=root/'maker-local',skill=root/'skills/model-for-creality',
                fc=fc/'Mod/MakerStudio',bl=bl/'scripts/addons')
def payload(roots):
    entries={}
    for pattern in ['studio/*.py','worker.py','docs/cad.md','docs/blender.md','docs/creality.md','docs/tools.md','skill/model-for-creality/*.md',
                    'skill/model-for-creality/references/*.md','tests/*.json','maker.cmd']:
        for p in ROOT.glob(pattern):
            rel=p.relative_to(ROOT).as_posix()
            entries['server/'+rel]=p.read_bytes()
            if rel.startswith('skill/'):
                entries['skill/'+p.relative_to(ROOT/'skill/model-for-creality').as_posix()]=p.read_bytes()
    for name in ['cad','creality','tools','blender']:
        if 'server/docs/'+name+'.md' not in entries:raise RuntimeError('Missing manual '+name)
    for key,file in [('fc','InitGui.py'),('bl','makerstudio.py')]:
        code=(ROOT/'extensions'/file).read_text('utf8').replace('__BRIDGE_PATH__',ascii(str(roots['server']/'studio/gui.py')))
        compile(code,file,'exec')
        entries[key+'/'+file]=code.encode()
    # Double-clicking an installed launcher runs diagnostics only.
    body=entries.pop('server/maker.cmd').split(b'\n',1)[1]
    entries['server/maker.cmd']=(f'@"{PY}" -I -B -x "%~f0" studio_doctor & pause & exit /b\r\n'.encode()+body)
    return entries
def location(roots,key):
    kind,rel=key.split('/',1)
    if kind in ('fc','bl') and key not in ('fc/InitGui.py','bl/makerstudio.py'):raise ValueError(key)
    if kind=='skill' and rel not in ('SKILL.md','references/check.md'):raise ValueError(key)
    if any(v in rel for v in ('..',':','\\')) or rel.startswith('/'):raise ValueError(key)
    p=roots[kind]/rel
    check(p)
    return p
def verify_mcp(command):
    stream=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
    s=sp.run([PY,'-I','-B','-x',command,'serve'],input=stream,capture_output=True,timeout=30)
    if s.returncode:raise RuntimeError(s.stderr.decode(errors='replace')[-1000:])
    names={t['name'] for t in json.loads(s.stdout)['result']['tools']}
    if len(names)<18 or 'cad_model' not in names:raise RuntimeError('Incomplete tool set')
    return len(names)
def apply(roots,action):
    server=roots['server']
    conf=server.parent/'config.toml'
    state=server/'maker-install.json'
    for f in [state,conf]:check(f)
    oldstate=get(state)
    prior=json.loads(oldstate) if oldstate else {}
    if prior and prior['roots']!={k:str(v) for k,v in roots.items()}:raise RuntimeError('Application paths changed. Inspect the previous manifest first.')
    oldconf=get(conf)
    raw=(oldconf or b'').decode('utf-8-sig')
    block='\n[mcp_servers.maker_local]\ncommand = '+json.dumps(str(PY))+'\nargs = ["-I", "-x", '+json.dumps(str(server/'maker.cmd'))+', "serve"]\ntool_timeout_sec = 300\n'
    registered=tomllib.loads(raw).get('mcp_servers',{}).get('maker_local')
    expected=tomllib.loads(block)['mcp_servers']['maker_local']
    if registered is not None and any(registered.get(k)!=expected[k] for k in ['command','args']):
        raise RuntimeError('Different maker_local registration. No changes.')
    changes={}
    installed=prior.get('files',{})
    for k,h in installed.items():
        p=location(roots,k)
        if digest(get(p))!=h:raise RuntimeError('Locally modified file: '+str(p))
    if action in ('install','update'):
        verify_mcp(ROOT/'maker.cmd')
        files=payload(roots)
        for k,b in files.items():
            f=location(roots,k)
            old=get(f)
            if old is not None and k not in installed and old!=b and digest(old)!=LEGACY.get(f.name):
                raise RuntimeError('Unmanaged file: '+str(f))
            if old!=b:changes[k]=b
        for k in installed.keys()-files.keys():changes[k]=None
        if registered is None:
            tomllib.loads(raw+block)
            changes['config']=(oldconf or b'')+block.encode()
        if not changes and prior:return print('Already installed',VERSION)
        ident=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-')+uuid.uuid4().hex[:8]
        backup=server/'backups'/ident
        check(backup)
        backup.mkdir(parents=True)
        for k in changes:
            f=conf if k=='config' else location(roots,k)
            if (data:=get(f)) is not None:put(backup/k,data)
        if oldstate:put(backup/'manifest.json',oldstate)
        backup_hashes={k:digest(get(backup/k)) for k in [*changes,'manifest.json']}
        newstate=encoded(dict(version=VERSION,roots={k:str(v) for k,v in roots.items()},
                files={k:digest(b) for k,b in files.items()},backup=ident,changed=list(changes),backup_hashes=backup_hashes,
                added_config=registered is None,config_hash=digest(changes.get('config'))))
        print('Backup',backup)
    else:
        if not prior:return print('No managed installation')
        # Uninstall unwinds only this package's revisions and restores pre-install files.
        newstate=oldstate
        conf_after=oldconf
        while newstate:
            info=json.loads(newstate)
            if not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}',info['backup']):raise ValueError('backup')
            backup=server/'backups'/info['backup']
            check(backup)
            if not backup.is_dir():raise FileNotFoundError(backup)
            for item,h in info['backup_hashes'].items():
                if item not in ('manifest.json','config'):location(roots,item)
                if digest(get(backup/item))!=h:raise RuntimeError('Damaged backup: '+item)
            for k in info['changed']:
                if k=='config':
                    if digest(conf_after)==info['config_hash']:conf_after=get(backup/k)
                    elif conf_after and conf_after.count(block.encode())==1:
                        conf_after=conf_after.replace(block.encode(),b'',1)
                        tomllib.loads(conf_after.decode('utf-8-sig'))
                    else:raise RuntimeError('Registration changed, cannot safely remove')
                else:
                    location(roots,k)
                    changes[k]=get(backup/k)
            newstate=get(backup/'manifest.json')
            if action=='rollback':break
        if oldconf!=conf_after:changes['config']=conf_after
    pending={conf if k=='config' else location(roots,k):v for k,v in changes.items()}
    pending[state]=newstate
    before={p:get(p) for p in pending}
    if get(conf)!=oldconf or get(state)!=oldstate:raise RuntimeError('Concurrent configuration change')
    done=[]
    try:
        for p,data in pending.items():
            if get(p)!=before[p]:raise RuntimeError('Concurrent edit: '+str(p))
            put(p,data)
            done.append(p)
        if action in ('install','update'):print('MCP tools:',verify_mcp(server/'maker.cmd'))
    except BaseException:
        for p in reversed(done):put(p,before[p])
        raise
    print(action,'OK',server)
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['install','update','rollback','uninstall','diagnose'])
    parser.add_argument('--test-root',type=Path)
    args=parser.parse_args()
    roots=targets(args.test_root.resolve() if args.test_root else None)
    if args.action=='diagnose':
        status=diagnostics()
        p=roots['server']/'maker.cmd'
        status['installed_tools']=verify_mcp(p) if p.is_file() else 0
        print(json.dumps(status,indent=2))
        sys.exit(0 if status['ok'] and status['installed_tools'] else 1)
    if args.action in ('install','update') and not diagnostics()['ok']:raise SystemExit('Check dependencies with Diagnose.cmd')
    apply(roots,args.action)
