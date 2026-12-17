"""Launch a real Creality Print GUI with a per-test --datadir. Never close another window."""
import sys,subprocess as sp,uuid
from pathlib import Path
from studio.runtime import CP,HOME,read,worker,ROOT
from studio.server import execute
root=HOME/'Tests'/uuid.uuid4().hex[:8]
(root/'settings').mkdir(parents=True)
model=worker('cad',read(ROOT/'tests/plate.json'),root/'part')
real_popen=sp.Popen
def isolated(cmd,*args,**kwargs):
    if Path(cmd[0])==CP:
        cmd=[CP,'--datadir='+str(root/'settings'),*cmd[1:]]
    return real_popen(cmd,*args,**kwargs)
sp.Popen=isolated
try:
    result=execute('creality_open',dict(path=str(root/'part/part.stl'),project='OpenTest'))
finally:sp.Popen=real_popen
assert result['check']['bad_edges']==0 and result['pid'] and not result['import_confirmed']
print(result['pid'],result['requested'],result['import_confirmed'],flush=True)
