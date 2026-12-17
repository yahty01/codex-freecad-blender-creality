"""Orthographic projections of STL geometry in mm. VTK offscreen, no GUI."""
from pathlib import Path
import math, os
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from vtkmodules.vtkIOGeometry import vtkSTLReader
from vtkmodules.vtkCommonDataModel import vtkPlane,vtkPlaneCollection
from vtkmodules.vtkFiltersGeneral import vtkClipClosedSurface
from vtkmodules.vtkFiltersCore import vtkPolyDataNormals
from vtkmodules.vtkRenderingCore import vtkRenderer,vtkRenderWindow,vtkActor,vtkPolyDataMapper,vtkWindowToImageFilter
import vtkmodules.vtkRenderingOpenGL2
from vtkmodules.util.numpy_support import vtk_to_numpy
from .runtime import local
directions={'iso':(1,-1.45,1.05),'front':(0,-1,0),'rear':(0,1,0),'top':(0,0,1),'bottom':(0,0,-1),'left':(-1,0,0),'right':(1,0,0)}
titles=dict(zip(directions,['ИЗОМЕТРИЯ','СПЕРЕДИ','СЗАДИ','СВЕРХУ','СНИЗУ','СЛЕВА','СПРАВА']),section='СЕЧЕНИЕ',exploded='СБОРКА',dimensions='ГАБАРИТЫ')
def font(size,bold=False):
    for path in [Path(os.getenv('WINDIR','C:/Windows'))/'Fonts'/('segoeuib.ttf' if bold else 'segoeui.ttf'),Path('/System/Library/Fonts/Supplemental/Arial.ttf'),Path('DejaVuSans.ttf')]:
        try:return ImageFont.truetype(str(path),size)
        except OSError:pass
    return ImageFont.load_default(size=size)
def load(p):
    reader=vtkSTLReader()
    reader.SetFileName(str(local(p,'.stl')))
    reader.Update()
    m=reader.GetOutput()
    if not m.GetNumberOfCells():raise ValueError('empty STL')
    return m
def build(a,out):
    paths=a.get('components') or [a['path']]
    meshes=[load(p) for p in paths]
    bounds=np.array([m.GetBounds() for m in meshes]).reshape(-1,3,2)
    lo,hi=bounds[:,:,0].min(axis=0),bounds[:,:,1].max(axis=0)
    dims=hi-lo
    window=vtkRenderWindow()
    window.SetOffScreenRendering(1)
    window.SetSize(1800,1440)
    window.SetMultiSamples(0)
    ren=vtkRenderer()
    ren.SetBackground(.945,.965,.977)
    window.AddRenderer(ren)
    views=a.get('views') or [*directions,'section','dimensions']+(['exploded'] if len(paths)>1 else [])
    files={}
    for view in views:
        if view not in titles:raise ValueError(view)
        if view=='exploded' and len(paths)<2:raise ValueError('exploded needs components')
        ren.RemoveAllViewProps()
        for i,m in enumerate(meshes):
            current=m
            if view=='section':
                axis='xyz'.index(a.get('axis','y'))
                coord=a.get('coordinate',float((hi+lo)[axis]/2))
                plane=vtkPlane()
                plane.SetOrigin(*(np.eye(3)[axis]*coord))
                plane.SetNormal(*(np.eye(3)[axis]*(-1 if axis!=1 else 1)))
                planes=vtkPlaneCollection()
                planes.AddItem(plane)
                cut=vtkClipClosedSurface()
                cut.SetInputData(m)
                cut.SetClippingPlanes(planes)
                cut.SetScalarModeToColors()
                cut.SetBaseColor(.125,.465,.615)
                cut.SetClipColor(1,.54,.16)
                cut.Update()
                current=cut.GetOutput()
                if not current.GetNumberOfCells():continue
            normals=vtkPolyDataNormals()
            normals.SetInputData(current)
            normals.SetFeatureAngle(38)
            mapper=vtkPolyDataMapper()
            mapper.SetInputConnection(normals.GetOutputPort())
            actor=vtkActor()
            actor.SetMapper(mapper)
            prop=actor.GetProperty()
            prop.SetColor(*[(.13,.50,.66),(.965,.545,.18),(.22,.67,.53)][i%3])
            prop.SetAmbient(.24)
            prop.SetDiffuse(.77)
            prop.SetSpecular(.21)
            prop.SetSpecularPower(34)
            if view=='exploded':actor.SetPosition(*(np.asarray(a.get('explode_vector',[0,0,max(dims)*.50]))*i))
            ren.AddActor(actor)
        if ren.GetActors().GetNumberOfItems()==0:raise ValueError('empty section')
        d=np.array(directions.get(view,directions['top' if view=='dimensions' else 'iso']),float)
        d/=np.linalg.norm(d)
        bb=np.array(ren.ComputeVisiblePropBounds()).reshape(3,2)
        center=bb.mean(axis=1)
        size=bb[:,1]-bb[:,0]
        up=np.array([0,1,0]) if abs(d[2])>.99 else np.array([0,0,1])
        right=np.cross(up,d)
        right/=np.linalg.norm(right)
        up=np.cross(d,right)
        scale=max(np.abs(up)@size/.69,np.abs(right)@size/.96)
        camera=ren.GetActiveCamera()
        camera.ParallelProjectionOn()
        camera.SetPosition(*(center+d*np.linalg.norm(size)*3))
        camera.SetFocalPoint(*center)
        camera.SetViewUp(*up)
        camera.SetParallelScale(scale/2)
        ren.ResetCameraClippingRange()
        window.Render()
        grab=vtkWindowToImageFilter()
        grab.SetInput(window)
        grab.ReadFrontBufferOff()
        grab.Update()
        pixels=vtk_to_numpy(grab.GetOutput().GetPointData().GetScalars()).reshape(1440,1800,3)
        image=Image.fromarray(pixels[::-1].copy()).resize((1000,800),Image.Resampling.LANCZOS)
        pen=ImageDraw.Draw(image)
        ink='#143348'
        label=titles[view]
        if view=='section':label+=f'   /   {"XYZ"[axis]} = {coord:g}'
        pen.text((36,22),label,ink,font(25,True))
        pen.text((963,23),'MAKERSTUDIO    /    mm', '#416577',font(19,True),anchor='ra')
        pen.line((36,70,964,70),'#acc6d0',2)
        pen.line((36,730,964,730),'#acc6d0',2)
        pen.text((36,745),'    ×    '.join(f'{v:.2f}' for v in dims)+'   мм',ink,font(23,True))
        pen.text((964,748),'STL    /    '+str(sum(m.GetNumberOfCells() for m in meshes))+' tri','#416577',font(19),anchor='ra')
        if view=='dimensions':
            x,y=dims[:2]*400/scale
            for u in (-1,1):
                pen.line((500+u*x,400+y+5,500+u*x,400+y+39),ink,2)
                pen.line((500+x+5,400+u*y,500+x+39,400+u*y),ink,2)
            pen.line((500-x,430+y,500+x,430+y),ink,2)
            pen.line((530+x,400-y,530+x,400+y),ink,2)
            pen.text((500,432+y),f'X {dims[0]:.2f}',ink,font(20,True),anchor='ma')
            pen.text((537+x,400),f'Y {dims[1]:.2f}',ink,font(18,True),anchor='lm')
            pen.text((960,96),f'Z {dims[2]:.2f}',ink,font(20,True),anchor='ra')
        path=out/(view+'.png')
        image.save(path)
        files[view]=str(path)
    window.Finalize()
    return dict(previews=files,mm=dims.tolist(),folder=str(out))
