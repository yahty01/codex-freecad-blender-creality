"""MakerStudio MCP stdio endpoint."""
import sys, json,base64,logging,traceback
from logging.handlers import RotatingFileHandler
from . import VERSION,cad,creality,bl_schema,live,projects,quality
from .runtime import ROOT,CP,HOME,worker,read,write,Path,local,diagnostics
S={'type':'string'}
N={'type':'number'}
B={'type':'boolean'}
V=dict(type='array',items=N,minItems=3,maxItems=3)
def schema(fields,*required):
    return dict(type='object',properties=fields,required=list(required),additionalProperties=False)
def names(text):
    return dict(S,enum=text.split())
def tools():
    part=schema(dict(shape=names('Box Cylinder Sphere'),size=dict(type='array',items=N,minItems=1,maxItems=3),
                     xyz=V,ypr=V,op=names('Fuse Cut Common')),'shape','size','xyz')
    views=names('iso front rear top bottom left right section exploded dimensions')
    t={
    'live_scene':('Control visible FreeCAD or Blender. sessions lists attached GUIs. start opens an independent GUI. list reads documents, objects, selection. Pass session, optional active document guard. Absolute xyz and mm, yaw pitch roll in degrees. save writes a copy.',live.schema()),
    'freecad_build':('Build a single editable solid in mm, FCStd STEP STL. Box L W H, Cylinder R H, Sphere R. Use cad_model for advanced operations.',schema({'parts':dict(type='array',items=part,minItems=1,maxItems=100)},'parts')),
    'cad_model':('Build parametric parts and assemblies, variants and motion analysis. Named steps, formulas in mm and degrees. Read studio_help topic=cad for examples.',cad.schema()),
    'cad_inspect':('Inspect STEP cylindrical seats, insertion clearance and closed magnet pockets in mm.',quality.schema()),
    'blender_text':('Create raised Cyrillic or Latin lettering in mm. Outputs text.stl and check.blend.',schema(dict(text=S,size_mm=N,depth_mm=N),'text','size_mm','depth_mm')),
    'blender_check':('Check STL mesh in mm. Topology, shell volumes, normals, bed contact and approximate wall, intersection and overhang checks.',schema(dict(path=S,nozzle_mm=N,expected_mm=V),'path')),
    'blender_model':('Construct, edit, decorate and render meshes with Blender. Use protect_below_z on imported base. See studio_help topic=blender.',bl_schema.schema()),
    'preview':('Technical views from actual STL. components replaces path for assemblies. Optional section axis and coordinate in mm. First image inline unless inline=false.',schema(dict(path=S,components=dict(type='array',items=S),views=dict(type='array',items=views),axis=names('x y z'),coordinate=N,explode_vector=V))),
    'project':('Append-only history and parameters. compare version to other. restore makes a new copy. revise rebuilds cad_model with parameter overrides.',schema(dict(action=names('list new history compare restore parameters revise'),project=S,version=S,other=S,parameters={'type':'object'},note=S),'action')),
    'studio_doctor':('Installed components, runtime versions and active presets.',schema({})),
    'studio_help':('Read local modeling and operation manuals.',schema(dict(topic=names('cad blender creality tools')),'topic')),
    'print_workflow':('Read SPARKX i7 modeling and validation instructions.',schema({})),
    **creality.tools()}
    for name,(desc,s) in t.items():
        if name in NOJOB:
            if name=='live_scene':s['properties']['inline']=B
            continue
        s['properties'].update(project=dict(S,description='Project name. Appends a new version.'),note=S,inline=B)
        if name in MODELS:s['properties']['preview']=dict(B,description='Generate an isometric PNG after model creation')
    return t
MODELS=('freecad_build','cad_model','blender_model','blender_text')
NOJOB=('studio_doctor','print_workflow','live_scene','project','creality_profile','creality_catalog','studio_help')
def guard(mesh):
    if (mesh['bad_edges'] or mesh.get('bad_vertices') or mesh.get('zero_area_faces') or
        mesh['volume']<=0 or not mesh['within_i7_bounds'] or mesh['heuristics']['bvh_self_intersection_pairs']):
        raise ValueError(f'Check STL before slicing: {mesh}')
def execute(name,args):
    if name not in tools():raise ValueError(name)
    a=dict(args)
    a.pop('inline',None)
    if name=='studio_doctor':return diagnostics()
    if name=='studio_help':
        if a['topic'] not in ['cad','creality','blender','tools']:raise ValueError('topic')
        return (ROOT/'docs'/(a['topic']+'.md')).read_text('utf8')
    if name=='print_workflow':return (ROOT/'skill/model-for-creality/SKILL.md').read_text('utf8')
    if name=='live_scene':return live.call(a)
    if name=='project':return projects.manage(a,execute)
    if name in ('creality_profile','creality_catalog'):return creality.run(name,a,HOME,CP)
    root=projects.project(a.pop('project','Workbench'))
    out=projects.reserve(root)
    a.pop('note',None)
    want=a.pop('preview',False)
    write(out/'input.json',a)
    try:
        if name in ('cad_model','freecad_build'):r=worker('cad',a,out)
        elif name=='cad_inspect':r=worker('quality',a,out)
        elif name.startswith('blender_'):
            if name=='blender_check':
                local(a['path'],'.stl')
                if set(a)-{'path','expected_mm','nozzle_mm'}:raise ValueError('Unexpected check option')
            r=worker('blender',a,out)
            if 'expected_mm' in a:r['delta_mm']=[x-y for x,y in zip(r['mm'],a['expected_mm'],strict=True)]
        elif name=='preview':r=worker('preview',a,out)
        elif name.startswith('creality_'):
            mesh=None
            if name in ('creality_slice','creality_open'):
                local(a['path'],'.stl')
                mesh=worker('blender',{'path':a['path']},out/'mesh')
                guard(mesh)
            if name=='creality_3mf':
                for i,p in enumerate(a['parts']):
                    local(p['path'],'.stl')
                    guard(worker('blender',{'path':p['path']},out/('mesh_'+str(i))))
            r=creality.run(name,a,out,CP)
            if mesh:r['mesh' if name=='creality_slice' else 'check']=mesh
        else:raise ValueError(name)
        if name in MODELS and want:
            stl=out/('text.stl' if name=='blender_text' else 'part.stl')
            if stl.exists():
                import shutil
                view=worker('preview',dict(path=str(stl),views=['iso']),out/'view')
                shutil.copyfile(view['previews']['iso'],out/'iso.png')
                r['image']=str(out/'iso.png')
        write(out/'report.json',r)
        return projects.record(root,out,name,args,r)
    except Exception:
        (out/'error.log').write_text(traceback.format_exc(),encoding='utf8')
        raise
def content(r,inline):
    result=[dict(type='text',text=json.dumps(r,ensure_ascii=False,allow_nan=False))]
    if inline and isinstance(r,dict):
        pics=r.get('previews') or []
        if isinstance(pics,dict):pics=list(pics.values())
        path=r.get('image') or r.get('render') or (pics[0] if pics else None)
        if isinstance(path,str) and path.endswith('.png') and Path(path).is_file() and Path(path).stat().st_size<=5000000:
            result.append(dict(type='image',mimeType='image/png',data=base64.b64encode(Path(path).read_bytes()).decode('ascii')))
    return result
def rpc(m,p):
    if m=='initialize':
        v=p.get('protocolVersion')
        return dict(protocolVersion=v if v in ['2024-11-05','2025-03-26','2025-06-18','2025-11-25'] else '2025-06-18',capabilities={'tools':{}},serverInfo=dict(name='maker_local',version=VERSION))
    if m=='ping':return {}
    if m=='tools/list':return {'tools':[dict(name=k,description=d,inputSchema=s) for k,(d,s) in tools().items()]}
    if m=='tools/call':
        try:
            a=p.get('arguments',{})
            return dict(content=content(execute(p['name'],a),a.get('inline',True)),isError=False)
        except Exception as e:
            logging.exception('tool %s',p.get('name'))
            return dict(content=[dict(type='text',text=str(e))],isError=True)
    raise NotImplementedError(m)
def main():
    (HOME/'logs').mkdir(parents=True,exist_ok=True)
    logging.basicConfig(handlers=[RotatingFileHandler(HOME/'logs/studio.log',maxBytes=2000000,backupCount=3,encoding='utf8')],format='%(asctime)s %(levelname)s %(message)s')
    if sys.argv[1]!='serve':
        arg=json.load(sys.stdin) if sys.argv[1]!='studio_doctor' else {}
        print(json.dumps(execute(sys.argv[1],arg),indent=2))
        return
    for line in sys.stdin.buffer:
        ans=dict(jsonrpc='2.0',id=None)
        try:
            q=json.loads(line)
            if not isinstance(q,dict) or 'method' not in q:raise ValueError('invalid request')
            if 'id' not in q:continue
            ans['id']=q['id']
            ans['result']=rpc(q['method'],q.get('params',{}))
        except Exception as e:
            code=-32700 if isinstance(e,json.JSONDecodeError) else -32601 if isinstance(e,NotImplementedError) else -32600
            ans['error']=dict(code=code,message=str(e))
        print(json.dumps(ans),flush=True)
