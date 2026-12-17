"""Integration checks with real FreeCAD 26.3. Only generated files in a fresh test folder."""
import FreeCAD as A
import tempfile
import traceback
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.cad import Model, build, OPS, Parameters

dest = Path(tempfile.mkdtemp(prefix='cad_ops_', dir=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None))
print(dest, flush=True)
errors, seen = [], set()
doc = A.newDocument()
m = Model(doc, {'width': 10, 'extra': 'width+1'})
def op(key, kind, **kw):
    try:
        m.run([dict(id=key, op=kind, **kw)])
        shape = m.objs[key].Shape
        print(key, kind, len(shape.Solids), round(shape.Volume, 4), flush=True)
        if kind not in ('polygon','sketch','edit_sketch','import'):
            assert shape.Solids and shape.Volume > 0
        else:
            assert shape.Edges
        seen.add(kind)
    except Exception:
        errors.append(key)
        traceback.print_exc()

op('block','box',size=['width',10,10])
op('peg','cylinder',size=[1,12],xyz=[2,2,-1])
op('frustum','cone',size=[2,1,6])
op('prism','prism',size=[6,2,6])
op('ball','sphere',size=[3])
op('ring','torus',size=[6,1])
for kind in ['union','cut','intersection','fuse','common']:
    op(kind+'Result',kind,base='block',tool='peg')
op('sectionA','polygon',points=[[1,0],[4,0],[4,4],[1,4]])
op('sectionB','polygon',points=[[1,0],[6,0],[6,8],[1,8]],xyz=[0,0,9])
op('pathCurve','polygon',points=[[0,0,0],[0,0,4],[0,0,9]],closed=False)
op('manual','sketch',geometry=[
    dict(type='line',a=[0,0],b=[4,0]),
    dict(type='circle',center=[10,10],radius=1.5),
    dict(type='arc',a=[2,10],mid=[3,11],b=[4,10]),
    dict(type='spline',points=[[0,12],[4,15],[9,17],[12,13]])
],constraints=[['Horizontal',0],['Distance',0,4],['Radius',1,1.5]])
op('edited','edit_sketch',base='manual',datums={'1':5},geometry=[dict(type='line',a=[0,5],b=[4,5])])
op('pad','extrude',base='sectionA',length='extra')
op('round','revolve',base='sectionA',axis=[0,1,0],angle=280)
op('swept','sweep',sections=['sectionA'],path='pathCurve')
op('taper','loft',sections=['sectionA','sectionB'])
for kind in ['fillet','chamfer']:
    op(kind+'Cut',kind,base='block',edges='z',radius=1)
op('hollow','shell',base='block',distance=-1)
op('envelope','offset',base='block',distance=1)
op('reflected','mirror',base='peg')
op('copied','linear_pattern',base='peg',step=[4,0,0],count=4)
op('radial','polar_pattern',base='peg',count=4)
op('divided','split',base='block',tool='peg',index=0)
op('large','scale',base='block',factor=2)
op('moved','move',base='block',xyz=[20,0,0])
op('turned','rotate',base='block',axis=[0,1,0],angle=45)
op('pack','compound',sections=['block','moved'])
op('bored','hole',base='block',xyz=[3,3,-1],size=[2,12])
op('countersunk','seat',base='block',xyz=[3,3,-1],size=[2,12,4,3])
op('slotted','slot',base='block',xyz=[3,3,-1],size=[6,2,8])
op('pocket','magnet',base='block',xyz=[5,5,.4],size=[5.4,5])
op('bolt','thread',size=[10,2,12,1])
op('tab','snap',size=[14,2,6,2])
op('knuckle','hinge',size=[6,18,3])
op('wall','stop',size=[8,2,4])
svg=dest/'rectangle.svg'
svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm" viewBox="0 0 10 10"><path d="M 1,1 L 9,1 9,9 1,9 Z" /></svg>')
op('outline','import',path=str(svg))
dxf=dest/'circle.dxf'
dxf.write_text('0\nSECTION\n2\nENTITIES\n0\nCIRCLE\n8\n0\n10\n0.0\n20\n0.0\n30\n0.0\n40\n10.0\n0\nENDSEC\n0\nEOF\n')
op('importedCircle','import',path=str(dxf))
saved=dest/'source.FCStd'
doc.saveAs(str(saved))
op('recovered','import',path=str(saved),object=m.objs['manual'].Name)
op('revised','edit_sketch',base='recovered',datums={'2':2.5})
op('paramCircle','sketch',geometry=[dict(type='circle',center=[0,0],radius=1)],constraints=[['Radius',0,'width/2']])
assert not errors, errors
assert 603 < m.objs['bolt'].Shape.Volume < 943 and m.objs['bolt'].Shape.isInside(A.Vector(0,0,6),1e-6,False)
assert set(OPS) == seen, set(OPS)-seen
assert abs(m.objs['revised'].Geometry[1].Radius - 2.5)<1e-6
assert abs(m.objs['edited'].Geometry[0].length() - 5)<1e-6
assert len(m.objs['radial'].Shape.Solids)==4
assert abs(m.objs['bored'].Shape.Volume-(1000-10*3.14159265358979))<1e-6
assert abs(m.objs['large'].Shape.Volume-8000)<1e-6
m.n.sheet.set('B1','12')
doc.recompute()
assert m.objs['block'].Length.Value == 12 and m.objs['pad'].LengthFwd.Value == 13
assert abs(m.objs['paramCircle'].Geometry[0].Radius-6) < 1e-6
A.closeDocument(doc.Name)
recipe=dict(parameters={'dim':5},overrides={'dim':10},steps=[dict(id='obj',op='box',size=['dim',2,1])],variants=[{'dim':11},{'dim':12}])
r=build(recipe,dest)
assert r['mm']==[10,2,1] and [item['mm'][0] for item in r['variants']]==[11,12]
sub=dest/'legacy'
sub.mkdir()
r=build({'parts':[dict(shape='Box',size=[10,10,5],xyz=[0,0,0]),
                  dict(shape='Cylinder',size=[1,8],xyz=[4,4,-1],op='Cut')]},sub)
assert r['mm']==[10,10,5] and r['volume'] < 500
for params in [{'x':'x'}, {'x':'missing'}, {'x':'__import__("sys")'}]:
    try:
        Parameters(A.newDocument(), params)
    except ValueError:
        pass
    else:
        raise AssertionError(params)
print(len(seen), 'operations verified, variants, legacy, malformed requests OK')
