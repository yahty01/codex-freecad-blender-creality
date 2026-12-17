"""Supplementary plate layout and open hinge poses. Pass the previous test home as argument."""
import os,sys,json
from pathlib import Path
from tests.integration import Client,fixture
base=Path(sys.argv[1]).resolve()
os.environ['MAKER_HOME']=str(base)
c=Client()
try:
    spec=fixture('cad_hinge')
    spec.pop('motion')
    spec['steps'].append(dict(id='opened',op='rotate',base='moving',center=[0,0,0],axis=[1,0,0],angle='angle'))
    spec['outputs']=['fixed','opened']
    hinge=c.call('cad_model',project='02-Hinge',note='28 degrees',**spec)
    assert not hinge['measurements'][0]['collision'] and hinge['measurements'][0]['distance_mm']<1e-6
    components=[p for k,p in sorted(hinge['files'].items()) if k.startswith('component') and k.endswith('.stl')]
    pose=c.call('preview',project='02-Hinge',components=components,views=['iso','right'])
    print('open',pose['previews'])
    spec=fixture('cad_case')
    spec.pop('measure')
    spec['steps'].extend([dict(id='flipped',op='rotate',base='lid',axis=[1,0,0],center=[0,0,0],angle=180),
                           dict(id='flatLid',op='move',base='flipped',xyz=['length+8','width','height'])])
    spec['outputs']=['housing','flatLid']
    layout=c.call('cad_model',project='01-Case',note='print layout flat lid',**spec)
    assert not layout['measurements'][0]['collision'] and layout['measurements'][0]['distance_mm']>7.99
    view=c.call('preview',project='01-Case',views=['iso'],components=[p for k,p in sorted(layout['files'].items()) if k.startswith('component') and k.endswith('.stl')])
    print('flat',view['previews'])
    job=c.call('creality_slice',project='01-Case',path=layout['files']['part.stl'],preview_layers=[1,-1],supports=False)
    assert job['mesh']['shells']==2 and job['report']['layer_count_matches']
    print(job['report']['filament_g'],job['report']['estimated_seconds'],job['report']['layer_markers'],flush=True)
finally:c.close()
