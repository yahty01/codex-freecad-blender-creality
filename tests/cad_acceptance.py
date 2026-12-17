"""Run with the Python distributed with FreeCAD. Writes only to a new directory."""
import FreeCAD
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from studio.cad import build

def run(root):
    for test in ('case', 'hinge'):
        spec = json.loads((HERE / f'cad_{test}.json').read_text('utf8'))
        out = root/test
        out.mkdir()
        r = build(spec, out)
        print(test, out, r['mm'], r['volume'], r['measurements'], flush=True)
        assert r['valid'] and r['closed'] and r['solids'] == 2
        assert not any(m['collision'] for m in r['measurements'])
        if test == 'case':
            assert all(abs(x-y) < 1e-6 for x, y in zip(r['mm'], [80, 50, 20]))
            assert abs(r['measurements'][1]['distance_mm'] - 0.25) < 1e-6
        else:
            motion = r['motion']
            print(motion['samples'][0], motion['samples'][-1], motion['probes'])
            assert len(motion['samples']) == 57 and not motion['collisions']
            assert all(p['collision'] for p in motion['probes'])
            assert max(motion['samples'][i]['distance_mm'] for i in [0,-1]) < 1e-6


if __name__ == '__main__':
    run(Path(tempfile.mkdtemp(prefix='cad_', dir=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)))
