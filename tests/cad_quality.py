"""Exercise STEP round-trip, enclosed pockets, through bores, collisions and wrong inserts."""
import FreeCAD
import sys
import json
import tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from studio import cad, quality

root = Path(tempfile.mkdtemp(prefix='quality_', dir=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None))
print(root)
for name in ['magnet','plate','cad_hinge','cad_case']:
    out=root/name
    out.mkdir()
    recipe=json.loads((HERE/(name+'.json')).read_text())
    recipe.pop('motion',None)
    r=cad.build(recipe,out)
    if name=='magnet':
        a=json.loads((HERE/'pockets.json').read_text())
    elif name=='plate':
        a={'expected':{'diameter':3.3,'depth':4,'count':2}}
    else:
        a={}
    a['path']=str(out/'part.step')
    check=quality.build(a,out)
    print(name, check['matches'], check['pockets'], check['pairs'], check['errors'])
    assert abs(r['volume']-check['volume']) < 1e-4
    if name=='magnet':
        assert check['matches'] and check['requires_during_build']
        for p in check['pockets']:
            assert not (p['accessible_top'] or p['accessible_bottom'])
            assert p['insert_fits'] and abs(p['height_clearance']-.2) < 1e-6
        bad=out/'oversize'
        bad.mkdir()
        negative=quality.build(dict(a,insert={'diameter':5.6,'height':5.2}),bad)
        assert not negative['matches'] and all(not p['insert_fits'] for p in negative['pockets'])
    elif name=='plate':
        assert check['matches']
        assert all(p['accessible_top'] and p['accessible_bottom'] for p in check['pockets'])
    else:
        assert len(check['pairs'])==1 and not check['errors']
print('STEP checks passed')
