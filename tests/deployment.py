"""Install/upgrade/rollback trial, never uses the real Codex profile."""
import os,subprocess as sp,sys,uuid,json
from pathlib import Path
src=Path(__file__).resolve().parents[1]
lab=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path.home()/'Documents/MakerStudio/Tests'
test=lab/('deploy-'+uuid.uuid4().hex[:8])
root=test/'.codex'
root.mkdir(parents=True)
conf=root/'config.toml'
conf.write_bytes(b'[mcp_servers.other]\r\ncommand="keep"\r\n')
def launch(action):
    res=sp.run([sys.executable,'-I','-B',src/'setup.py',action,'--test-root',test],
               env=dict(os.environ,MAKER_HOME=str(test/'Studio')),capture_output=True,timeout=60)
    if res.returncode:raise RuntimeError(res.stderr.decode(errors='replace')+res.stdout.decode(errors='replace'))
    print(action,res.stdout[:120],flush=True)
launcher=root/'maker-local/maker.cmd'
manifest=root/'maker-local/maker-install.json'
before=conf.read_bytes()
launch('install')
assert conf.read_bytes().startswith(before)
after=conf.read_bytes()
state=manifest.read_bytes()
launch('install')
assert manifest.read_bytes()==state and conf.read_bytes()==after
launch('diagnose')
# Simulate a previous managed revision in this isolated installation.
import hashlib
p=root/'maker-local/docs/cad.md'
v2=p.read_bytes()
p.write_bytes(v2+b'\nprevious\n')
m=json.loads(state)
m['files']['server/docs/cad.md']=hashlib.sha256(p.read_bytes()).hexdigest()
manifest.write_text(json.dumps(m),encoding='utf8')
launch('update')
assert p.read_bytes()==v2
launch('rollback')
assert p.read_bytes().endswith(b'previous\n')
launch('update')
conf.write_bytes(after+b'\n[unrelated]\r\nx=42\r\n')
launch('uninstall')
assert not launcher.exists() and not p.exists() and not manifest.exists()
assert conf.read_bytes()==before+b'\n[unrelated]\r\nx=42\r\n'
assert not (test/'Blender/scripts/addons/makerstudio.py').exists()
assert not (test/'FreeCAD/Mod/MakerStudio/InitGui.py').exists()
launch('uninstall')
print('OK',test)
