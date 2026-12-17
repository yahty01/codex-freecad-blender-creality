"""Integration test: run with FreeCAD's python, never opens a GUI or prints."""
import FreeCAD as App
import Part, MeshPart
from pathlib import Path
import argparse
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from studio.creality import Catalog, DEFAULT, _config, run, tools
from studio.runtime import CP, HOME


def test(cp, root):
    out = root.resolve()/('CP-'+uuid.uuid4().hex[:8])
    out.mkdir(parents=True)
    print(out,flush=True)
    model = Part.makeBox(24,16,5.8)
    for x in (6,18):
        model = model.cut(Part.makeCylinder(2.7,5,App.Vector(x,8,.4)))
    assert model.isValid() and len(model.Solids)==1
    mesh = MeshPart.meshFromShape(Shape=model,LinearDeflection=.015,AngularDeflection=.10,Relative=False)
    stl = out/'pockets.stl'
    mesh.write(str(stl))
    catalog = Catalog(cp)
    process = '0.20mm Standard @'+DEFAULT
    readonly = [_config(cp)/'Creality.conf',catalog.factory['machine'][DEFAULT],
                catalog.factory['process'][process],catalog.factory['filament']['Hyper PLA @'+DEFAULT]]
    readonly.extend((_config(cp)/'user').glob('*/process/*.json'))
    def checksums():
        return {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in readonly if p.is_file()}
    before = checksums()
    def call(tool,tag,**a):
        dest = out/tag
        dest.mkdir()
        result = run(tool,a,dest,cp)
        (dest/'response.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
        return result

    assert {'creality_catalog','creality_open','creality_profile','creality_slice',
            'creality_review','creality_3mf'} == set(tools())
    active = call('creality_profile','active')
    assert all(active.get(k) for k in ('machine','process','filaments'))
    items = call('creality_catalog','catalog')
    assert items['nozzles'][DEFAULT] == ['0.4'] and process in items['process']
    assert 'Hyper PLA @'+DEFAULT in items['filament']
    assert float(call('creality_catalog','profile',kind='process',name=process)['profile']['layer_height'])==.2
    params = dict(path=str(stl),process=process,layer_height=.2,infill_percent=23,walls=3,
                  supports=False,brim_mm=0,spool_price=1300,spool_g=1000,
                  preview_layers=[1,27,28,-1],pause_before_z=5.4,
                  magnet_pockets=[dict(xy=[x,8],floor_z=.4,magnet_diameter=5,stack_height=4.8)
                                  for x in [6,18]],
                  probes=[dict(layer=i,xy=[x,8],radius=.35) for x in [6,18] for i in [27,28]])
    single = call('creality_slice','magnet',**params)
    report = single['report']
    assert report['layer_markers']==29 and report['last_z']==5.8
    assert report['estimated_seconds']>0 and report['filament_g']>0
    assert report['material_cost']==float((Decimal(str(report['filament_g']))*Decimal('1.3')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    assert [s['extrusion_found'] for s in report['probes']]==[False,True,False,True]
    assert all(m['estimated_unobstructed'] and m['base_at_center'] and m['cover_at_center']
               for m in report['estimated_pockets'])
    assert not report['pauses'] and report['pause_plan']['after_layer']==27
    assert report['segments_by_layer']['28']['Bridge']>0
    assert all(Path(file).read_bytes()[:8]==b'\x89PNG\r\n\x1a\n' for file in single['previews'])
    paused = call('creality_review','review',path=report['pause_plan']['copy'])
    assert len(paused['pauses'])==1 and paused['pauses'][0]['after_layer_markers']==27
    try:
        call('creality_review','off_boundary',path=single['gcode'],pause_before_z=5.41)
    except ValueError as exc:
        assert 'boundary' in str(exc)
    else:
        raise AssertionError('Off-boundary pause accepted')
    negative=dict(params, magnet_pockets=[dict(params['magnet_pockets'][0],stack_height=5.1)])
    try:
        call('creality_review','too_tall',**dict(negative,path=single['gcode']))
    except ValueError as exc:
        assert 'clearance' in str(exc)
    else:
        raise AssertionError('Oversize magnet accepted')
    assert not (out/'too_tall/magnet_pause.gcode').exists()
    multi = call('creality_3mf','colors',verify=True,brim_mm=3,supports=True,walls=3,
                 parts=[dict(path=str(stl),color='#F01232'),dict(path=str(stl),color='#3590FF',offset=[0,24,0])])
    with zipfile.ZipFile(multi['project_3mf']) as z:
        assert z.testzip() is None
        cfg = ET.fromstring(z.read('Metadata/model_settings.config'))
        assert [x.get('value') for x in cfg.findall(".//part/metadata[@key='extruder']")]==['1','2']
    assert multi['tool_changes_verified'] and multi['report']['settings']['enable_support']=='1'
    assert before==checksums(), 'Installed presets or active configuration changed during test'
    print('OK',single['gcode'],multi['project_3mf'],flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--cp',type=Path,default=CP)
    parser.add_argument('--out',type=Path,default=HOME/'Tests')
    args=parser.parse_args()
    test(args.cp,args.out)

