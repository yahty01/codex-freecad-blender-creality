"""Loaded by FreeCAD InitGui or Blender addon. Mutations run on the GUI thread."""
import os,time,uuid,json,math,traceback,re
from pathlib import Path
BASE=Path.home()/'.makerstudio'/'sessions'
def vec(a,key,default=None):
    v=a.get(key,default)
    if not isinstance(v,list) or len(v)!=3 or not all(type(i) in (float,int) and abs(i)<=10000 and (key!='mm' or i>0) for i in v):
        raise ValueError(key)
    return v
def model_file(a):
    p=Path(a['path'])
    if not p.is_absolute() or str(p).startswith(('\\\\','//')) or p.suffix.lower() not in (('.step','.stp') if a['action']=='step' else ('.stl',)) or not p.is_file():raise ValueError('local model')
    return str(p)
def freecad(a,dest):
    import FreeCAD as A,FreeCADGui as G,Part,Mesh
    doc=A.ActiveDocument
    op=a['action']
    reply=dict(documents=[dict(name=x.Name,label=x.Label) for x in A.listDocuments().values()])
    if not doc and op=='list':return dict(reply,objects=[],selected=[])
    if not doc and op in ['box','step','stl'] and not a.get('document'):doc=A.newDocument('Maker')
    if not doc or a.get('document',doc.Name)!=doc.Name:raise ValueError('Activate target FreeCAD document')
    view=G.activeDocument().activeView()
    def target():
        if a.get('object'):return doc.getObject(a['object'])
        sel=G.Selection.getSelection()
        if len(sel)!=1 or sel[0].Document!=doc:raise ValueError('Select one object')
        return sel[0]
    if op in ('move','box','rotate','resize','visible','step','stl'):
        doc.openTransaction('MakerStudio '+op)
        try:
            if op=='box':
                obj=doc.addObject('Part::Box','Box')
                obj.Length,obj.Width,obj.Height=vec(a,'mm',[20,20,5])
                obj.Placement=A.Placement(A.Vector(*vec(a,'xyz',[0,0,0])),A.Rotation())
            elif op=='stl':Mesh.insert(model_file(a),doc.Name)
            elif op=='step':
                obj=doc.addObject('Part::Feature','Step')
                obj.Shape=Part.read(model_file(a))
            elif op=='move':target().Placement=A.Placement(A.Vector(*vec(a,'xyz')),target().Placement.Rotation)
            elif op=='rotate':target().Placement=A.Placement(target().Placement.Base,A.Rotation(*vec(a,'ypr')))
            elif op=='resize':
                obj=target()
                if obj.TypeId!='Part::Box':raise ValueError('resize supports Part::Box')
                obj.Length,obj.Width,obj.Height=vec(a,'mm')
            else:target().Visibility=a['visible']
            doc.recompute()
            doc.commitTransaction()
        except Exception:
            doc.abortTransaction()
            raise
        if op in ('box','step','stl'):view.viewAxonometric();view.fitAll()
    elif op=='select':
        obj=target()
        G.Selection.clearSelection()
        G.Selection.addSelection(obj)
    elif op=='view':
        getattr(view,'view'+dict(iso='Axonometric',rear='Rear',**{k:k.title() for k in ('front','left','right','top','bottom')})[a['view']])()
        view.fitAll()
    elif op=='zoom':
        obj=target()
        G.Selection.clearSelection()
        G.Selection.addSelection(obj)
        bb=(obj.Shape if hasattr(obj,'Shape') else obj.Mesh).BoundBox
        from pivy import coin  # register SWIG types before retrieving Coin's camera
        camera=view.getCameraNode()
        diameter=max(bb.DiagonalLength,.01)*1.3/max(.05,min(30,a.get('factor',1)))
        dist=diameter*2 if hasattr(camera,'height') else diameter/(2*math.tan(camera.heightAngle.getValue()/2))
        if hasattr(camera,'height'):camera.height.setValue(diameter)
        camera.focalDistance.setValue(dist)
        eye=bb.Center+view.getCameraOrientation().multVec(A.Vector(0,0,dist))
        camera.position.setValue(*list(eye))
    elif op in ['undo','redo']:
        getattr(doc,op)()
        doc.recompute()
    elif op=='save':
        file=str(dest.with_suffix('.FCStd'))
        doc.saveCopy(file)
        if not Path(file).is_file():raise ValueError('saveCopy failed')
        reply['saved']=file
    elif op=='screenshot':
        file=str(dest.with_suffix('.png'))
        view.saveImage(file,1200,900,'Current')
        reply['image']=file
    return dict(reply,document=doc.Name,objects=[dict(name=o.Name,label=o.Label,visible=o.Visibility,position=list(o.Placement.Base) if hasattr(o,'Placement') else None) for o in doc.Objects],selected=[o.Name for o in G.Selection.getSelection()])
def blender(a,dest):
    import bpy
    from mathutils import Euler
    op=a['action']
    c=bpy.context
    scene=c.scene
    if a.get('document',scene.name)!=scene.name:raise ValueError('Activate target Blender scene')
    factor=1/(1000*scene.unit_settings.scale_length) if scene.unit_settings.system!='NONE' else .001
    def target():
        if a.get('object'):return scene.objects[a['object']]
        if len(c.selected_objects)!=1:raise ValueError('Select one object')
        return c.selected_objects[0]
    def select(obj):
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        c.view_layer.objects.active=obj
    reply={}
    if op in ('move','box','rotate','resize','visible','stl'):
        if c.mode!='OBJECT':raise ValueError('Switch to Object Mode')
        bpy.ops.ed.undo_push(message='Before MakerStudio')
        if op=='box':
            bpy.ops.mesh.primitive_cube_add(size=1,location=[x*factor for x in vec(a,'xyz',[0,0,0])])
            c.object.dimensions=[x*factor for x in vec(a,'mm',[20,20,5])]
        elif op=='move':target().location=[x*factor for x in vec(a,'xyz')]
        elif op=='rotate':target().rotation_euler=Euler(tuple(map(math.radians,vec(a,'ypr')[::-1])),'XYZ')
        elif op=='resize':target().dimensions=[x*factor for x in vec(a,'mm')]
        elif op=='visible':target().hide_set(not a['visible'])
        else:bpy.ops.wm.stl_import(filepath=model_file(a),global_scale=factor,use_scene_unit=False)
        c.view_layer.update()
        bpy.ops.ed.undo_push(message='MakerStudio '+op)
    elif op=='select':select(target())
    elif op=='step':raise ValueError('STEP available in FreeCAD')
    elif op in ('undo','redo'):
        if getattr(bpy.ops.ed,op)()!={'FINISHED'}:raise ValueError(op)
        scene=c.scene
    elif op=='save':
        file=str(dest.with_suffix('.blend'))
        bpy.ops.wm.save_as_mainfile(filepath=file,copy=True)
        reply['saved']=file
    elif op=='screenshot':
        file=str(dest.with_suffix('.png'))
        if bpy.ops.screen.screenshot(filepath=file)!={'FINISHED'}:raise ValueError('capture')
        reply['image']=file
    if op in ('zoom','view','stl','box'):
        area=next(r for r in c.screen.areas if r.type=='VIEW_3D')
        region=next(r for r in area.regions if r.type=='WINDOW')
        with c.temp_override(area=area,region=region):
            if op=='zoom':
                select(target())
                bpy.ops.view3d.view_selected()
                c.region_data.view_distance/=max(.05,min(30,a.get('factor',1)))
            else:
                mode=a.get('view','iso')
                if mode=='iso':
                    c.region_data.view_rotation=Euler((math.radians(54.7356),0,math.radians(45))).to_quaternion()
                else:bpy.ops.view3d.view_axis(type='BACK' if mode=='rear' else mode.upper())
                c.region_data.view_perspective='ORTHO'
                bpy.ops.view3d.view_all(center=False)
        area.tag_redraw()
    return dict(reply,documents=[o.name for o in bpy.data.scenes],file=bpy.data.filepath,document=scene.name,
        objects=[dict(name=o.name,visible=o.visible_get(),position=[x/factor for x in o.location],mm=[x/factor for x in o.dimensions]) for o in scene.objects],
        selected=[o.name for o in c.selected_objects])
def attach(app,sid=None,fresh=False):
    fc=app=='FreeCAD'
    if fc:
        import FreeCAD as A, FreeCADGui as G
        from PySide import QtCore
        if fresh:A.newDocument('Maker')
        api=A
    else:
        import bpy
        if fresh:
            scene=bpy.context.scene
            scene.unit_settings.system='METRIC'
            scene.unit_settings.scale_length=.001
            if bpy.data.filepath:raise RuntimeError('Expected new empty Blender session')
            for obj in list(scene.objects):bpy.data.objects.remove(obj,do_unlink=True)
        api=bpy
    if getattr(api,'makerstudio_stop',None):api.makerstudio_stop()
    sid=sid or uuid.uuid4().hex
    root=BASE/sid
    root.mkdir(exist_ok=True,parents=True)
    ready=root/'ready.json'
    record=dict(app=app,session=sid,pid=os.getpid())
    ready.write_text(json.dumps(record),'utf8')
    def tick():
        if not ready.exists():return None
        if time.time()-ready.stat().st_mtime>2:ready.touch()
        for req in root.glob('*.in'):
            if not re.fullmatch('[0-9a-f]{32}',req.stem) or req.is_symlink():continue
            try:
                q=json.loads(req.read_text('utf8'))
                if q['expires']<time.time() or q['session']!=sid:raise ValueError('expired')
                r=(freecad if fc else blender)(q,req)
                r.update(record)
                for k in ['saved','image']:
                    if k in r and not Path(r[k]).is_file():raise IOError(k)
            except Exception as e:
                traceback.print_exc()
                r=dict(error=str(e))
            req.unlink(missing_ok=True)
            tmp=req.with_suffix('.reply')
            tmp.write_text(json.dumps(r),'utf8')
            tmp.replace(req.with_suffix('.out'))
        return .25
    if fc:
        timer=QtCore.QTimer(G.getMainWindow())
        timer.timeout.connect(tick)
        timer.start(250)
    else:bpy.app.timers.register(tick,persistent=True)
    def stop():
        if fc:timer.stop()
        elif bpy.app.timers.is_registered(tick):bpy.app.timers.unregister(tick)
        ready.unlink(missing_ok=True)
    api.makerstudio_stop=stop
    return stop
