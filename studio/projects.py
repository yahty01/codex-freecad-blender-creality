"""Append-only project revisions. No in-place edits to CAD files."""
import re, uuid, datetime, shutil, os
from .runtime import HOME,read,write,Path
folders='references parameters freecad blender exports previews slicer validation versions'.split()
def project(name):
    if not re.fullmatch(r'[\w -]{1,72}',name) or name.strip()!=name or (hasattr(os.path,'isreserved') and os.path.isreserved(name)):raise ValueError('project name')
    root=HOME/'Projects'/name
    for d in folders:
        dest=root/d
        if not dest.resolve().is_relative_to((HOME/'Projects').resolve()) or dest.is_symlink():raise ValueError('redirected project')
        dest.mkdir(exist_ok=True,parents=True)
    return root
def history(root):
    return [read(i) for i in sorted((root/'versions').glob('v*/record.json'))]
def reserve(root):
    idx=max([int(i.name[1:]) for i in (root/'versions').glob('v*') if i.name[1:].isdigit()]+[0])
    while True:
        idx+=1
        path=root/'versions'/f'v{idx:05}'
        try:path.mkdir()
        except FileExistsError:continue
        return path
def record(root,out,name,a,r):
    tag=out.name
    link={}
    for f in out.iterdir():
        if not f.is_file():continue
        ext=f.suffix.lower()
        cat={'.fcstd':'freecad','.step':'freecad','.stp':'freecad','.stl':'exports','.blend':'blender',
             '.png':'previews','.svg':'previews','.3mf':'slicer','.gcode':'slicer','.json':'validation'}.get(ext)
        if f.name=='input.json':cat='parameters'
        if not cat:continue
        p=root/cat/tag/f.name
        p.parent.mkdir(exist_ok=True)
        if p.exists():raise FileExistsError(p)
        shutil.copy2(f,p)
        link[f.name]=str(p)
    rec=dict(version=tag,time=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),tool=name,
             note=a.get('note',''),mm=r.get('mm'),files=link)
    tmp=out/'record.new'
    write(tmp,rec)
    tmp.replace(out/'record.json')
    r.update(project=root.name,version=tag,files=link,folder=str(out))
    return r
def resolve(root,tag):
    if not re.fullmatch(r'v\d{5,}',tag):raise ValueError('version')
    d=root/'versions'/tag
    if d.resolve().parent!=(root/'versions').resolve():raise ValueError('redirect')
    return d,read(d/'record.json')
def manage(a,execute):
    op=a['action']
    if op=='list':return {'projects':[x.name for x in (HOME/'Projects').glob('*/') if (x/'versions').is_dir()]}
    root=project(a['project'])
    if op in ('new','history'):return dict(folder=str(root),history=history(root))
    path,rec=resolve(root,a['version'])
    if op=='compare':
        _,other=resolve(root,a['other'])
        if not rec.get('mm') or not other.get('mm'):raise ValueError('no measured dimensions')
        return dict(first=rec['mm'],second=other['mm'],delta_mm=[y-x for x,y in zip(rec['mm'],other['mm'])])
    req=read(path/'input.json')
    if op=='parameters':return req
    if op=='restore':
        out=reserve(root)
        for f in path.iterdir():
            if f.is_dir() and re.fullmatch('variant_\\d+',f.name) and not f.is_symlink():shutil.copytree(f,out/f.name,symlinks=True)
            if f.is_file() and f.name!='record.json' and not f.is_symlink():shutil.copy2(f,out/f.name)
        return record(root,out,rec['tool'],dict(note='restored '+path.name),dict(mm=rec.get('mm')))
    if op=='revise' and rec['tool']=='cad_model':
        req.setdefault('overrides',{}).update(a['parameters'])
        return execute('cad_model',dict(req,project=root.name,note=a.get('note','from '+path.name)))
    raise ValueError('action or version')
