"""Host discovery and isolated job launchers."""
from pathlib import Path
import logging, sys, os, re, json, subprocess as sp, shutil, platform, importlib.util
from . import VERSION
ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.getenv("MAKER_HOME") or Path.home()/"Documents"/"MakerStudio")
WIN = os.name == 'nt'
FLAGS = getattr(sp,'CREATE_NO_WINDOW',0)
def version(p):
    return tuple(map(int,re.findall(r'\d+',str(p.parent))))
def locate(var,pattern,mac,nix):
    if os.getenv(var): return Path(os.environ[var]).resolve()
    if WIN:
        paths=sorted(Path(os.getenv('ProgramFiles',r'C:\Program Files')).glob(pattern),key=version)
        if paths:return paths[-1]
    if sys.platform=='darwin':return Path('/Applications')/mac
    return Path(shutil.which(nix) or '/nonexistent/'+nix)
BL=locate('MAKER_BLENDER','Blender Foundation/Blender */blender.exe','Blender.app/Contents/MacOS/Blender','blender')
CP=locate('MAKER_CREALITY','Creality/Creality Print */CrealityPrint.exe','Creality Print.app/Contents/MacOS/Creality Print','CrealityPrint')
PY=Path(sys.executable)
FC=PY.with_name('FreeCAD.exe') if WIN else locate('MAKER_FREECAD','','FreeCAD.app/Contents/MacOS/FreeCAD','FreeCAD')

def diagnostics():
    import FreeCAD
    result=dict(version=VERSION,python=sys.version,os=platform.system(),home=str(HOME),
                paths={k:str(v) if v.is_file() else None for k,v in dict(FreeCAD=FC,Blender=BL,Creality=CP).items()},
                packages={k:bool(importlib.util.find_spec(k)) for k in ('Part','MeshPart','PIL','numpy','vtkmodules','Sketcher')})
    for key,cmd in {'FreeCAD':[PY,'-I','-c','import FreeCAD;print(".".join(FreeCAD.Version()[:3]))'],
                    'Blender':[BL,'--version']}.items():
        try:result[key]=sp.check_output(cmd,stderr=sp.STDOUT,timeout=22,creationflags=FLAGS).decode(errors='replace').strip().splitlines()[0]
        except Exception as e:result[key]={'error':str(e)}
    result['Creality']=CP.parent.name
    if WIN and CP.is_file():
        import ctypes as c
        dll=c.windll.version
        buf=c.create_string_buffer(dll.GetFileVersionInfoSizeW(str(CP),None))
        pt=c.POINTER(c.c_uint32)()
        if dll.GetFileVersionInfoW(str(CP),0,len(buf),buf) and dll.VerQueryValueW(buf,'\\',c.byref(pt),c.byref(c.c_uint())):
            cfg=Path(os.environ['APPDATA'])/'Creality'/'Creality Print'/CP.parent.name.split()[-1]/'Creality.conf'
            if cfg.is_file():
                match=re.search(r'"version"\s*:\s*"([\d.]+)"',cfg.read_text('utf-8-sig'))
                if match:result['Creality_config_version']=match[1]
    try:
        from .creality import run
        result['presets']=run('creality_profile',{},HOME,CP)
    except Exception as e:result['presets_error']=str(e)
    result['ok']=all(result['paths'].values()) and all(result['packages'].values()) and 'presets' in result and all(isinstance(result[k],str) for k in ['FreeCAD','Blender'])
    return result

def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False,default=str),encoding='utf8')
def read(p):
    return json.loads(p.read_text('utf-8-sig'))
def local(file,*suffixes):
    p=Path(file)
    if not p.is_absolute() or (WIN and not re.fullmatch('[A-Za-z]:',p.drive)) or p.suffix.lower() not in suffixes or not p.is_file():
        raise ValueError(f'Expected absolute local {suffixes}: {file}')
    return p.resolve()
def worker(kind,a,out):
    out.mkdir(exist_ok=True,parents=True)
    write(out/'input.json',a)
    if kind=='blender':
        cmd=[BL,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','--python',ROOT/'studio/blender.py','--',out]
    else:cmd=[PY,'-I','-B',ROOT/'worker.py',kind,out]
    log=out/'job.log'
    with log.open('wb') as stream:
        r=sp.run(cmd,stdout=stream,stderr=sp.STDOUT,stdin=sp.DEVNULL,timeout=210,creationflags=FLAGS,cwd=out)
    if r.returncode or not (out/'result.json').is_file():
        raise RuntimeError(f'{kind} exit {r.returncode}, {log}\n'+log.read_text('utf8','replace')[-1700:])
    return read(out/'result.json')
