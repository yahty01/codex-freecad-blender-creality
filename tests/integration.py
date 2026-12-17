"""Run five physical-file acceptance cases using actual MCP stdio."""
import json,sys,subprocess as sp,os,base64,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def fixture(key):return json.loads((ROOT/'tests'/(key+'.json')).read_text('utf8'))
class Client:
    def __init__(self):
        self.p=sp.Popen([sys.executable,'-I','-B','-x',ROOT/'maker.cmd','serve'],stdin=sp.PIPE,stdout=sp.PIPE)
        self.n=0
        print(self.rpc('initialize',protocolVersion='2025-11-25')['serverInfo'],flush=True)
        self.p.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.rpc('ping')
        self.tools={t['name'] for t in self.rpc('tools/list')['tools']}
        assert len(self.tools)>=18
    def rpc(self,m,**kw):
        self.n+=1
        self.p.stdin.write(json.dumps(dict(jsonrpc='2.0',id=self.n,method=m,params=kw)).encode()+b'\n')
        self.p.stdin.flush()
        data=self.p.stdout.readline()
        try:r=json.loads(data)
        except Exception:raise RuntimeError(('stdio pollution',data[:250]))
        assert r['id']==self.n and 'result' in r,r
        return r['result']
    def call(self,name,**kwargs):
        print(name, kwargs.get('project',''),end=' ',flush=True)
        assert name in self.tools
        r=self.rpc('tools/call',name=name,arguments=kwargs)
        if r['isError']:raise RuntimeError(r['content'][0]['text'])
        obj=json.loads(r['content'][0]['text'])
        if name=='preview' or kwargs.get('render') or kwargs.get('preview'):
            assert base64.b64decode(r['content'][1]['data']).startswith(b'\x89PNG')
        print(str(obj.get('version','OK') if isinstance(obj,dict) else 'OK'),flush=True)
        return obj
    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)
        assert self.p.returncode==0
def check(b):
    print(b['mm'],b['shells'],b['bad_edges'],b['heuristics'],flush=True)
    assert b['within_i7_bounds'] and b['volume']>0 and not b['bad_edges'] and not b['bad_vertices'] and not b['zero_area_faces'] and not b['heuristics']['bvh_self_intersection_pairs']
def test(c,i):
    project=['','01-Case','02-Hinge','03-Magnets','04-ZAZA','05-Plate'][i]
    def run(name,**kwargs):return c.call(name,project=project,**kwargs)
    if i!=4:
        r=run('cad_model',**fixture(['','cad_case','cad_hinge','magnet','','plate'][i]))
        assert r['closed'] and r['valid']
        assert max(map(abs,r['mesh_minus_cad_mm']))<.03
        print(r['mm'],r['measurements'],flush=True)
        parts=[v for k,v in sorted(r['files'].items()) if k.startswith('component') and k.endswith('.stl')]
    if i in (1,2):
        assert len(parts)==2 and not any(m['collision'] for m in r['measurements'])
        if i==1:
            assert max(abs(x-y) for x,y in zip(r['mm'],[80,50,20]))<1e-5
            assert abs(r['measurements'][1]['distance_mm']-.25)<1e-5
        else:
            m=r['motion']
            assert len(m['samples'])==57 and not m['collisions'] and all(z['collision'] for z in m['probes'])
        run('preview',components=parts,explode_vector=[0,0,24] if i==1 else [46,0,0])
        for path in parts:check(run('blender_check',path=path))
        return
    if i==3:
        inspect=run('cad_inspect',path=r['files']['part.step'],**fixture('pockets'))
        assert inspect['matches']
        path=r['files']['part.stl']
        run('preview',path=path)
        mesh=run('blender_check',path=path,expected_mm=r['mm'])
        check(mesh)
        job=run('creality_slice',path=path,process='0.20mm Standard @SPARKX i7 0.4 nozzle',layer_height=.2,pause_before_z=5.4,preview_layers=[27,28],
            probes=[dict(layer=k,xy=[x,8],radius=.35) for x in [6,18] for k in [27,28]],
            magnet_pockets=[dict(xy=[x,8],floor_z=.4,magnet_diameter=5,stack_height=4.8) for x in [6,18]])
        g=job['report']
        print(g['pause_plan'],g['probes'],flush=True)
        assert g['pause_plan']['before_layer']==28
        assert [x['extrusion_found'] for x in g['probes']]==[False,True]*2
        review=run('creality_review',path=g['pause_plan']['copy'])
        assert len(review['pauses'])==1
    if i==4:
        bl=run('blender_model',**fixture('bl4'))
        check(bl)
        assert bl['shells']==1
        path=bl['files']['part.stl']
        run('preview',path=path)
        check(run('blender_check',path=path))
        job=run('creality_slice',path=path,preview_layers=[18,-1],probes=[dict(layer=18,xy=[x,18],radius=.65) for x in [7.75,86.25]])
        print(job['report']['probes'],flush=True)
        assert all(t['extrusion_found'] for t in job['report']['probes'])
    if i==5:
        inspect=run('cad_inspect',path=r['files']['part.step'],expected=dict(diameter=3.3,depth=4,count=2))
        assert inspect['matches']
        bl=run('blender_model',path=r['files']['part.stl'],**fixture('decoration'))
        check(bl)
        print(bl['protected_after_export'],flush=True)
        assert bl['protected_after_export']['max_distance_mm']<.001
        path=bl['files']['part.stl']
        mesh=run('blender_check',path=path,expected_mm=[60,30,5.2])
        check(mesh)
        assert max(map(abs,mesh['delta_mm']))<.002
        run('preview',path=path)
        job=run('creality_slice',path=path,preview_layers=[1,-1],spool_price=1200,spool_g=1000,
                probes=[dict(layer=-1,xy=[x,15],radius=3.6) for x in (20,30,40)])
        g=run('creality_review',path=job['gcode'])
        print(job['report']['probes'],g['layer_markers'],flush=True)
        assert g['layer_count_matches'] and g['positive_xy_e_words'] and not g['pauses']
        assert all(t['extrusion_found'] for t in job['report']['probes'])
if __name__=='__main__':
    c=Client()
    failures=[]
    try:
        for i in (list(map(int,sys.argv[1:])) or range(1,6)):
            try:
                test(c,i)
                print('PASS',i,flush=True)
            except Exception:
                import traceback
                traceback.print_exc()
                failures.append(i)
    finally:c.close()
    if failures:raise SystemExit('FAIL '+str(failures))
