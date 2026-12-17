"""Offline Creality Print driver. Only generated jobs and project copies are written."""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
import math
import os
import re
import struct
import subprocess as sp
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr


DEFAULT = 'SPARKX i7 0.4 nozzle'
KINDS = ('machine', 'process', 'filament')
STR = {'type': 'string', 'minLength': 1}
NUM = {'type': 'number'}
POS = {'type': 'number', 'exclusiveMinimum': 0}
POINT = {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': NUM}
COLOR = {'type': 'string', 'pattern': '^#[0-9A-Fa-f]{6}$'}
FILE = dict(STR, description='Absolute local STL path in millimetres')
GCODE = dict(STR, description='Absolute text .gcode file')
MARKERS = (';LAYER_CHANGE', '; CHANGE_LAYER', '; CHANGE_LAYER:')
NO_WINDOW = getattr(sp, 'CREATE_NO_WINDOW', 0)


def schema(fields, *required):
    return dict(type='object', additionalProperties=False, required=list(required), properties=fields)


def tools():
    profiles = dict(machine=STR, process=STR, filament=STR, layer_height=POS,
                    infill_percent=dict(NUM, minimum=0, maximum=100),
                    walls=dict(type='integer', minimum=1, maximum=50),
                    supports=dict(type='boolean'), brim_mm=dict(NUM, minimum=0, maximum=100))
    probe = schema(dict(layer={'type': 'integer'}, xy=POINT, radius=POS, name=STR), 'layer', 'xy', 'radius')
    pocket = schema(dict(xy=POINT, floor_z=POS, magnet_diameter=POS, stack_height=POS),
                    'xy', 'floor_z', 'magnet_diameter', 'stack_height')
    analysis = dict(spool_price=dict(NUM, minimum=0), spool_g=POS, pause_before_z=POS,
                    magnet_pockets=dict(type='array', maxItems=20, items=pocket),
                    preview_layers=dict(type='array', maxItems=24, items={'type':'integer'}),
                    probes=dict(type='array', maxItems=100, items=probe))
    part = schema(dict(path=FILE, color=COLOR, offset=dict(type='array', minItems=3, maxItems=3,
                                                        items=NUM)), 'path', 'color')
    return {
        'creality_profile': ('Read active Creality Print machine, process and filaments.', schema({})),
        'creality_catalog': ('List printer presets, nozzles, matching materials/processes and user presets. '
                             'Optional kind and name read a single resolved profile.',
                             schema(dict(machine=STR, kind=dict(STR, enum=list(KINDS)), name=STR))),
        'creality_slice': ('Slice one STL locally, default SPARKX i7 0.4, Standard 0.24, Hyper PLA. '
                           'Overrides apply to this job only. No sending or printing. pause_before_z is '
                           'the bottom Z of the roof. preview_layers and probes are 1-based, -1 last. '
                           'Probe xy is relative to object XY minimum. Cost per spool (default 1000 g).',
                           schema(dict(path=FILE, **profiles, **analysis), 'path')),
        'creality_open': ('Open one checked STL in Creality Print. Does not slice, send or print.',
                          schema(dict(path=FILE), 'path')),
        'creality_review': ('Analyze local text G-code, optional layer PNGs, cost and extrusion probes. '
                            'pause_before_z creates a separate PAUSE copy for verified SPARKX i7 only.',
                            schema(dict(path=GCODE, **analysis), 'path')),
        'creality_3mf': ('Prepare a Creality 3MF assembly from local STL parts in a common frame. '
                         'Offsets are relative in mm. One filament type with up to 4 distinct colors. '
                         'Optional offline verification by re-slicing this generated project.',
                         schema(dict(parts=dict(type='array', minItems=1, maxItems=64, items=part),
                                     verify=dict(type='boolean'), **profiles), 'parts'))
    }


def _local(path, ext):
    p = Path(path)
    if not p.is_absolute() or p.suffix.lower() != ext or str(p).startswith(('\\\\','//')) or not p.is_file():
        raise ValueError(f'Expected an absolute local {ext} file')
    p = p.resolve(strict=True)
    if str(p).startswith(('\\\\','//')) or p.suffix.lower() != ext:
        raise ValueError('Not a local file')
    return p


def _save(path, obj):
    with path.open('x', encoding='utf8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)


def _read(p):
    return json.JSONDecoder().raw_decode(p.read_text('utf-8-sig').strip())[0]


def _config(cp):
    if sys.platform == 'darwin':
        root = Path.home() / 'Library/Application Support/Creality/Creality Print'
    else:
        root = Path(os.getenv('APPDATA', Path.home() / 'AppData/Roaming')) / 'Creality/Creality Print'
    version = re.search(r'\d+\.\d+', cp.parent.name)
    return root / (version[0] if version else '7.3')


def _active(cp):
    pre = _read(_config(cp) / 'Creality.conf')['presets']
    return {k: pre.get(k) for k in ('machine', 'process', 'filaments')}


class Catalog:
    def __init__(self, cp):
        root = cp.parent / 'resources/profiles/Creality'
        if sys.platform == 'darwin':
            root = cp.parent.parent / 'Resources/profiles/Creality'
        self.factory = {kind: {p.stem: p for p in (root/kind).glob('*.json')} for kind in KINDS}
        self.custom = {kind: {} for kind in KINDS}
        for path in (_config(cp) / 'user').glob('*/*/*.json'):
            kind = path.parent.name
            if kind not in KINDS:
                continue
            data = _read(path)
            if data.get('name'):
                self.custom[kind].setdefault(data['name'], []).append(data)

    def get(self, kind, name, seen=()):
        if kind not in KINDS or name in seen:
            raise ValueError(f'Invalid kind or cyclic inheritance: {name}')
        if name in self.factory[kind]:
            raw = _read(self.factory[kind][name])
            if raw.get('type') != kind or raw.get('instantiation') == 'false':
                raise ValueError(f'Expected an instantiated {kind} profile: {name}')
        else:
            items = self.custom[kind].get(name, [])
            if len(items) != 1:
                raise ValueError(f'Unknown or ambiguous {kind} preset: {name}')
            raw = items[0]
            parent = self.get(kind, raw['inherits'], (*seen, name))
            # Do not export connection or account fields from a personal profile.
            if any(raw.get(k) for k in ('post_process', 'post_process_scripts')):
                raise ValueError('Profiles with external post-processors are disabled')
            raw = parent | {k:v for k,v in raw.items() if k in parent and not
                            re.search(r'password|token|key|host|uuid|ip_address|serial|user_id|sync|server',k,re.I)}
        if any(raw.get(k) for k in ('post_process', 'post_process_scripts')):
            raise ValueError('Profiles with external post-processors are disabled')
        return raw

    def list(self, a):
        if 'name' in a:
            profile = self.get(a['kind'], a['name'])
            return {'profile': {k: v for k, v in profile.items()
                                if not any(w in k.lower() for w in ('host','token','key','password','ip_address','uuid','serial','user','gcode'))}}
        machine = a.get('machine', DEFAULT)
        preset = self.get('machine', machine)
        parent = preset.get('inherits') if machine in self.custom['machine'] else machine
        printers = {}
        for name, path in sorted(self.factory['machine'].items()):
            data = _read(path)
            if data.get('type') == 'machine' and data.get('instantiation') != 'false' and data.get('printer_model'):
                printers[name] = data.get('nozzle_diameter')
        result = dict(machine=machine, nozzles=printers, user={k:sorted(v) for k,v in self.custom.items()})
        for kind in ('process', 'filament'):
            result[kind] = sorted(n for n, p in self.factory[kind].items()
                                  if parent in n and parent in _read(p).get('compatible_printers', ()))
        return result

    def choose(self, a):
        machine = a.get('machine', DEFAULT)
        m = self.get('machine', machine)
        system = m.get('inherits') if machine in self.custom['machine'] else machine
        default_process = '0.24mm Standard @' + DEFAULT if machine == DEFAULT else m.get('default_print_profile')
        p = self.get('process', a.get('process', default_process))
        f = self.get('filament', a.get('filament', 'Hyper PLA @'+system))
        for preset in (p, f):
            if system not in preset.get('compatible_printers', [system]):
                raise ValueError(f"Incompatible presets: {system}, {preset['name']}")
        if 'layer_height' in a:
            if not float(m['min_layer_height']) <= a['layer_height'] <= float(m['max_layer_height']):
                raise ValueError('Layer height outside nozzle profile limits')
            p['layer_height'] = str(a['layer_height'])
        if 'infill_percent' in a:
            density = a['infill_percent']
            if not 0 <= density <= 100:
                raise ValueError('infill_percent')
            p['sparse_infill_density'] = f'{density:g}%'
            if density == 100:
                p['sparse_infill_pattern'] = 'rectilinear'
        if 'walls' in a:
            if type(a['walls']) is not int or not 1 <= a['walls'] <= 50:
                raise ValueError('walls')
            p['wall_loops'] = str(a['walls'])
        if 'supports' in a:
            if type(a['supports']) is not bool:
                raise ValueError('supports')
            p['enable_support'] = str(int(a['supports']))
        if 'brim_mm' in a:
            if not 0 <= a['brim_mm'] <= 100:
                raise ValueError('brim_mm')
            p.update(brim_type='outer_only' if a['brim_mm'] else 'no_brim', brim_width=str(a['brim_mm']))
        return m, p, f


# G-code. Read metadata and layer numbers in one pass. Decode moves only on demand.
META = ('total layer number','estimated printing time (normal mode)','filament used [mm]',
        'filament used [g]', 'total filament used [g]', 'filament_settings_id',
        'printer_settings_id','print_settings_id','nozzle_diameter','layer_height','first_layer_height',
        'machine_pause_gcode','wall_loops','enable_support','brim_type','brim_width',
        'sparse_infill_density','minx','miny','maxx','maxy','maxz','max_z_height',
        'filament_colour', 'enable_prime_tower', 'objects_bounding', 'wipe_tower_bounding')
PAUSE = re.compile(r'^(M0|M25|M600|PAUSE)(?:\s|;|$)',re.I)
MOVE = re.compile(r'([XYE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))')


def _number(text):
    return float(text) if text is not None else None


def _scan(path):
    markers, z, pauses, meta, raw, tools_used = [], [], [], {}, {}, set()
    extrusion_moves = 0
    arcs = 0
    with path.open(encoding='utf-8-sig',errors='replace') as stream:
        for i, line in enumerate(stream, 1):
            s = line.strip()
            if s in MARKERS:
                markers.append(i)
                z.append(None)
            elif s.startswith((';Z:', '; Z_HEIGHT:')) and z:
                z[-1] = float(s.split(':',1)[1])
            elif s.startswith('; generated by '):
                meta['generator'] = s[15:120]
            elif s.startswith('; '):
                match = re.match(r'^; ([^:=]{1,60})\s*[:=]\s*(.*)',s)
                if match:
                    key = match[1].strip().lower()
                    if key in META:
                        meta[key] = match[2].strip().strip('"')
                        raw[key] = s[:200]
            elif match := PAUSE.match(s):
                pauses.append(dict(after_layer_markers=len(z), command=match[1], line=i))
            elif re.match(r'^T\d+(?:\s|;|$)', s):
                tools_used.add(int(re.match(r'^T(\d+)', s)[1]))
            elif s.startswith(('G1 ','G2 ','G3 ')) and z and ' E' in s:
                words = s.partition(';')[0]
                if (' X' in words or ' Y' in words) and re.search(r' E\+?[\d.]',words):
                    extrusion_moves += 1
                    if s[1] != '1':
                        arcs += 1
    # Keep the original MCP metadata keys.
    for key, alias in [('estimated printing time (normal mode)','estimated printing time'),
                       ('filament used [g]','filament used')]:
        if key in raw:
            raw[alias] = raw[key]
    seconds = sum(float(n) * {'d':86400,'h':3600,'m':60,'s':1}[unit]
                  for n,unit in re.findall(r'([\d.]+)\s*([dhms])', meta.get('estimated printing time (normal mode)','')))
    grams = _number(meta.get('total filament used [g]'))
    if grams is None and 'filament used [g]' in meta:
        grams = sum(map(float, meta['filament used [g]'].split(',')))
    result = dict(layer_markers=len(z), pauses=pauses, metadata=raw, settings=meta,
                  layer_count_matches=(str(len(z)) == meta.get('total layer number')),
                  strictly_increasing_z=bool(z and None not in z and all(b>a for a,b in zip(z,z[1:]))),
                  first_z=z[0] if z else None, last_z=z[-1] if z else None,
                  positive_xy_e_words=extrusion_moves, arcs=arcs, tools_used=sorted(tools_used),
                  estimated_seconds=seconds or None, filament_g=grams)
    return result, z, markers


def _segments(path, wanted):
    # CP G0/G1 in millimetres. Track both extruder modes and absolute/relative XY.
    x = y = None
    e = 0
    layer = 0
    role, width = '', .42
    relative_xy = relative_e = False
    with path.open(encoding='utf-8-sig', errors='replace') as stream:
        for line in stream:
            s = line.strip()
            if s in MARKERS:
                layer += 1
                if layer > max(wanted):
                    break
            if s.startswith(';TYPE:'):
                role = s[6:].strip()
            elif s.startswith(';WIDTH:'):
                width = float(s[7:])
            elif s.startswith(';') or not s:
                continue
            else:
                cmd = s.partition(';')[0].strip().split()
                if not cmd:
                    continue
                op = cmd[0]
                if op in ('G90','G91'):
                    relative_xy = op == 'G91'
                elif op in ('M82','M83'):
                    relative_e = op == 'M83'
                elif op in ('G0','G1','G2','G3','G92'):
                    v = {k:float(n) for k,n in MOVE.findall(' '.join(cmd[1:]))}
                    px, py, pe = x, y, e
                    delta = relative_xy and op != 'G92'
                    if 'X' in v:
                        x = v['X'] + ((x or 0) if delta else 0)
                    if 'Y' in v:
                        y = v['Y'] + ((y or 0) if delta else 0)
                    if 'E' in v:
                        e = v['E'] + (pe if relative_e and op != 'G92' else 0)
                    if (layer in wanted and op == 'G1' and e>pe and None not in (x,y,px,py)
                            and (px,py)!=(x,y) and role.lower() not in ('custom','')):
                        yield layer, (px,py,x,y,role,width)


def _distance(px,py,x0,y0,x1,y1):
    dx,dy = x1-x0,y1-y0
    t = min(1,max(0, ((px-x0)*dx+(py-y0)*dy)/(dx*dx+dy*dy)))
    return math.hypot(px-(x0+t*dx), py-(y0+t*dy))


def _preview(dest, layer, z, moves, probes):
    from PIL import Image, ImageDraw, ImageFont
    colors = {'Outer wall':'#68e2cb', 'Inner wall':'#138b94', 'Sparse infill':'#8e98e7',
              'Brim':'#7390b0','Bridge':'#ffb566','Internal Bridge':'#ffb566',
              'Top surface':'#55b6fd','Bottom surface':'#55b6fd'}
    if not moves:
        raise ValueError(f'No supported extrusion moves on layer {layer}')
    im = Image.new('RGB',(1800,1400),'#0a1a2c')
    pen = ImageDraw.Draw(im)
    x0 = min(min(m[0],m[2]) for m in moves)
    y0 = min(min(m[1],m[3]) for m in moves)
    x1 = max(max(m[0],m[2]) for m in moves)
    y1 = max(max(m[1],m[3]) for m in moves)
    scale = min(1600/(x1-x0+1),1100/(y1-y0+1))
    def xy(x,y):
        return 900+(x-(x1+x0)/2)*scale,720-(y-(y1+y0)/2)*scale
    for px,py,x,y,role,width in moves:
        pen.line([xy(px,py),xy(x,y)],fill=colors.get(role,'#b3c9de'),width=max(1,int(width*scale*.9)))
    for point,r in probes:
        x,y = xy(*point)
        pen.circle((x,y), max(5, r*scale), outline='#ff645b', width=3)
    font_dir = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'
    try:
        font = ImageFont.truetype(str(font_dir/'segoeuib.ttf'), 42)
        small = ImageFont.truetype(str(font_dir/'segoeui.ttf'), 30)
        title = f'СЛОЙ {layer:03d}      Z  {z} мм'
        info = f'Сегментов экструзии {len(moves)}       По осям линий {x1-x0:.2f} × {y1-y0:.2f} мм'
        keys = [('Outer wall','Контур'),('Inner wall','Стенки'),('Bridge','Мосты'),('Brim','Кайма')]
    except OSError:
        font,small = ImageFont.load_default(size=40),ImageFont.load_default(size=30)
        title = f'LAYER {layer:03d}      Z  {z} mm'
        info = f'{len(moves)} extrusion segments      {x1-x0:.2f} x {y1-y0:.2f} mm (centrelines)'
        keys = [('Outer wall','Contour'),('Inner wall','Wall'),('Bridge','Bridge'),('Brim','Brim')]
    pen.text((70,45),title,fill='white',font=font)
    pen.text((70,1310),info,fill='#b3c9de',font=small)
    right=1730
    for role,label in reversed(keys):
        if any(colors.get(m[4])==colors[role] for m in moves):
            right -= pen.textlength(label,font=small)
            pen.text((right,55),label,fill='white',font=small)
            pen.circle((right-30,76),11,fill=colors[role])
            right -= 90
    im.resize((900,700),Image.Resampling.LANCZOS).save(dest)


def _origin(meta):
    if 'objects_bounding' in meta:
        return tuple(float(v) for v in meta['objects_bounding'].split(',')[:2])
    return float(meta['minx']), float(meta['miny'])


def _pockets(path, a, meta, levels):
    """Approximate bead envelopes from actual G1s, including supports, for vertical pockets."""
    roof = a['pause_before_z']
    first_cover = next(i+1 for i,z in enumerate(levels) if z > roof+1e-4)
    needed = set()
    checks = []
    for spec in a['magnet_pockets']:
        floor = spec['floor_z']
        bottom_layer = next((i+1 for i,z in enumerate(levels) if abs(z-floor)<1e-4),None)
        if not bottom_layer or floor >= roof or spec['magnet_diameter'] <= 0 or spec['stack_height'] <= 0:
            raise ValueError('Pocket floor must match an earlier real layer. Positive dimensions required.')
        needed.update(range(bottom_layer,first_cover+1))
        checks.append(dict(spec=spec, center_on_bed=[a+b for a,b in zip(_origin(meta),spec['xy'])],
                           first_cover=first_cover, floor_layer=bottom_layer, base_at_center=False,
                           cover_at_center=False, z_clearance_mm=round(roof-floor-spec['stack_height'],6),
                           min_radial_clearance_mm=None, closest_layer=None, tested_layers=set()))
    for layer,(x0,y0,x1,y1,role,width) in _segments(path,needed):
        for check in checks:
            if layer < check['floor_layer']:
                continue
            check['tested_layers'].add(layer)
            d = _distance(*check['center_on_bed'],x0,y0,x1,y1) - width/2
            if layer == first_cover:
                check['cover_at_center'] |= d<=0.01
            elif layer == check['floor_layer']:
                check['base_at_center'] |= d<=0.01
            else:
                gap = d-check['spec']['magnet_diameter']/2
                if check['min_radial_clearance_mm'] is None or gap < check['min_radial_clearance_mm']:
                    check.update(min_radial_clearance_mm=gap, closest_layer=layer)
    for check in checks:
        check['all_layers_measured'] = len(check.pop('tested_layers')) == first_cover-check['floor_layer']+1
        clearance = check['min_radial_clearance_mm']
        check['estimated_unobstructed'] = (check['all_layers_measured'] and check['z_clearance_mm']>=0
                                          and clearance is not None and clearance>=0)
    return checks


def _review(path, a, out):
    report, levels, markers = _scan(path)
    meta = report['settings']
    def index(n):
        k = n if n>0 else len(levels)+1+n
        if not 1 <= k <= len(levels):
            raise ValueError(f'Layer out of range: {n}')
        return k
    if 'spool_price' in a:
        if a['spool_price'] < 0 or a.get('spool_g',1000) <= 0 or report['filament_g'] is None:
            raise ValueError('Check spool data and filament usage')
        price = Decimal(str(report['filament_g'])) * Decimal(str(a['spool_price'])) / Decimal(str(a.get('spool_g',1000)))
        report['material_cost'] = float(price.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP))
    previews = list(dict.fromkeys(index(n) for n in a.get('preview_layers', [])))
    probes = a.get('probes', [])
    wanted = set(previews) | {index(p['layer']) for p in probes}
    if wanted:
        if report['arcs']:
            raise ValueError('G2/G3 extrusion present. Disable arc fitting to inspect paths.')
        layers = {k: [] for k in wanted}
        for layer,segment in _segments(path, wanted):
            layers[layer].append(segment)
        highlights = {k: [] for k in wanted}
        report['probes'] = []
        for p in probes:
            layer = index(p['layer'])
            x, y = p['xy']
            ox, oy = _origin(meta)
            pos = x+ox, y+oy
            highlights[layer].append((pos,p['radius']))
            near = [(_distance(*pos,*s[:4]), s[4]) for s in layers[layer]
                    if not s[4].lower().startswith(('skirt','brim','support','prime','wipe'))]
            d, role = min(near, default=(None, None))
            report['probes'].append(dict(**p,center_on_bed=list(pos), nearest_segment_mm=d, role=role,
                                         extrusion_found=d is not None and d<=p['radius']))
        report['previews'] = []
        report['segments_by_layer'] = {}
        for k in previews:
            dest = out / f'layer_{k:04}.png'
            counts = report['segments_by_layer'][str(k)] = {}
            for segment in layers[k]:
                counts[segment[4]] = counts.get(segment[4],0)+1
            _preview(dest,k,levels[k-1],layers[k],highlights[k])
            report['previews'].append(str(dest))
    if a.get('magnet_pockets') and 'pause_before_z' not in a:
        raise ValueError('magnet_pockets requires pause_before_z')
    if 'pause_before_z' in a:
        roof = a['pause_before_z']
        if not (report['strictly_increasing_z'] and report['layer_count_matches'] and
                meta.get('printer_settings_id') == DEFAULT and meta.get('machine_pause_gcode') == 'PAUSE'
                and not report['pauses']):
            raise ValueError('Need monotonic SPARKX i7 0.4 G-code with PAUSE profile and no prior pauses')
        before = next((i for i,z in enumerate(levels) if abs(z-roof)<0.0001),None)
        if before is None or before+1 >= len(levels):
            raise ValueError('Cavity roof must coincide with a real layer boundary. Adjust layer height.')
        if a.get('magnet_pockets'):
            if report['arcs']:
                raise ValueError('Disable arc fitting for magnetic cavity inspection')
            report['estimated_pockets'] = _pockets(path,a,meta,levels)
            if not all(p['estimated_unobstructed'] and p['base_at_center'] and p['cover_at_center'] for p in report['estimated_pockets']):
                raise ValueError('Magnet pocket failed the floor, cover or clearance check. No pause file generated.')
        dest = out/'magnet_pause.gcode'
        at = markers[before+1]
        with path.open('rb') as src, dest.open('xb') as copy:
            for n,line in enumerate(src,1):
                if n == at:
                    copy.write(b'; MakerStudio: insert magnets before closing layer\nPAUSE\n')
                copy.write(line)
        check,_,_ = _scan(dest)
        if len(check['pauses']) != 1 or check['pauses'][0]['after_layer_markers'] != before+1:
            raise RuntimeError('Pause verification failed')
        report['pause_plan'] = dict(after_layer=before+1, before_layer=before+2, z=roof,
                                    roof_layer_z=levels[before+1], copy=str(dest), command='PAUSE',
                                    check=check['pauses'][0], firmware_verified=False)
    _save(out/'layers.json', dict(z_mm=levels, line_numbers=markers))
    _save(out/'review.json', report)
    return report


# 3MF Core mesh and Creality project metadata. No copying vendor files into source.
_CT = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
       '<Default Extension="config" ContentType="application/octet-stream"/></Types>')
_REL = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')


def _mesh(path, offset):
    import numpy as np
    # Detect binary by length, not by whether the header happens to start with "solid".
    with path.open('rb') as src:
        head = src.read(84)
        if len(head)==84 and path.stat().st_size == 84+50*struct.unpack_from('<I',head,80)[0]:
            data = np.fromfile(src,dtype=[('n','<f4',(3,)),('xyz','<f4',(3,3)),('attr','<u2')])
            v = data['xyz'].reshape(-1,3)
        else:
            src.seek(0)
            v = np.array([s.split()[1:] for s in src if s.lstrip().startswith(b'vertex ')],dtype=float)
    if not v.size or len(v)%3 or not np.isfinite(v).all():
        raise ValueError(f'Invalid STL {path.name}')
    points, idx = np.unique(v,axis=0,return_inverse=True)
    return points+np.asarray(offset,dtype=float), idx.reshape(-1,3)


def _settings(m,p,f,colors):
    skip = {'type','setting_id','filament_id','from','instantiation','inherits','name','compatible_printers',
            'base_id','version','is_custom_defined','sync_info','post_process','user_id','filament_settings_id'}
    q = {k:v for k,v in (m|p).items() if k not in skip}
    for key,v in m.items():
        if isinstance(v,str) and (key.startswith(('machine_max_','machine_min_','retract','z_hop'))
                                 or key in ('printable_area','bed_exclude_area','wipe','wipe_distance','extruder_colour',
                                            'extruder_offset','min_layer_height','max_layer_height','deretraction_speed','thumbnails')):
            q[key] = v.split(',')
    n = len(colors)
    for k,v in f.items():
        if k not in skip:
            q[k] = (v if isinstance(v,list) else [v])*n
    q.update(name='project_settings', version='7.3.0', printer_settings_id=m['name'], print_settings_id=p['name'],
             filament_settings_id=[f['name']]*n, filament_ids=[f['filament_id']]*n,
             filament_colour=colors, different_settings_to_system=['']*(n+2), inherits_group=['']*(n+2))
    return q


def _project(dest, parts, presets):
    import numpy as np
    colors = list(dict.fromkeys(t['color'].upper() for t in parts))
    if (not 1 <= len(parts) <= 64 or not 1 <= len(colors) <= 4 or
            any(not re.fullmatch(r'#[A-F0-9]{6}',c) for c in colors)):
        raise ValueError('1..64 parts and up to four #RRGGBB colors')
    m,p,f = presets
    q = _settings(m,p,f,colors)
    meshes = [_mesh(_local(t['path'],'.stl'),t.get('offset',[0]*3)) for t in parts]
    lo = np.min([pts.min(0) for pts,_ in meshes],axis=0)
    hi = np.max([pts.max(0) for pts,_ in meshes],axis=0)
    plate = np.array([str(s).split('x') for s in q['printable_area']],dtype=float)
    if (not np.isfinite(hi-lo).all() or np.any((hi-lo)[:2]>np.ptp(plate,axis=0)+1e-4)
            or hi[2]-lo[2]>float(m['printable_height'])+1e-4):
        raise ValueError('Assembly outside printer bounds')
    center = (hi+lo)/2
    tx,ty = (plate.max(0)+plate.min(0))/2
    move = f'1 0 0 0 1 0 0 0 1 {tx} {ty} {center[2]-lo[2]}'
    prefix = '<?xml version="1.0" encoding="UTF-8"?>\n'
    model = (prefix+'<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
             'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">'
             '<metadata name="Application">Creality_Print V7.3.0</metadata>'
             '<metadata name="Designer">MakerStudio</metadata>'
             '<metadata name="BambuStudio:3mfVersion">1</metadata><resources>')
    group = len(parts)+1
    settings = [prefix, f'<config><object id="{group}"><metadata key="name" value="MakerStudio"/>'
                '<metadata key="extruder" value="1"/>']
    with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',prefix+_CT)
        z.writestr('_rels/.rels',prefix+_REL)
        with z.open('3D/3dmodel.model','w') as stream:
            def write(s):
                stream.write(s.encode('utf8'))
            write(model)
            for i,((pts,idx),t) in enumerate(zip(meshes,parts),1):
                slot = colors.index(t['color'].upper())+1
                name = quoteattr(Path(t['path']).name)
                write(f'<object id="{i}" type="model"><mesh><vertices>')
                for x,y,zv in pts-center:
                    write(f'<vertex x="{x:.9g}" y="{y:.9g}" z="{zv:.9g}"/>')
                write('</vertices><triangles>')
                for a,b,c in idx:
                    write(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>')
                write('</triangles></mesh></object>')
                settings.append(f'<part id="{i}" subtype="normal_part"><metadata key="name" value={name}/>'
                                f'<metadata key="extruder" value="{slot}"/></part>')
            write(f'<object id="{group}" type="model"><components>')
            for i in range(1,group):
                write(f'<component objectid="{i}"/>')
            write('</components></object></resources><build>'
                  f'<item objectid="{group}" transform="{move}" printable="1"/></build></model>')
        settings.append('</object><plate><metadata key="plater_id" value="1"/>'
                        '<metadata key="locked" value="false"/><model_instance>'
                        f'<metadata key="object_id" value="{group}"/><metadata key="instance_id" value="0"/>'
                        '<metadata key="identify_id" value="1"/></model_instance></plate></config>')
        z.writestr('Metadata/model_settings.config',''.join(settings))
        z.writestr('Metadata/project_settings.config',json.dumps(q,ensure_ascii=False))
    return dict(project_3mf=str(dest),colors=colors,assembly_mm=(hi-lo).tolist())


def _cli(cp, out, source, presets=None):
    data = out/'config'
    data.mkdir()
    cmd = [cp,'--cli','--need-gcode-file','--datadir='+str(data),'--slice','0','--outputdir',out]
    if presets:
        paths = []
        for kind, profile in zip(KINDS,presets):
            p = out/(kind+'.json')
            _save(p,profile)
            paths.append(str(p))
        if any(';' in p for p in paths):
            raise ValueError('Creality cannot parse a semicolon in profile paths')
        cmd += ['--load-settings',';'.join(paths[:2]),'--load-filaments',paths[2]]
    cmd.append(source)
    g = out/'plate_1.gcode'
    if g.exists():
        raise FileExistsError(g)
    with (out/'slice.log').open('xb') as log:
        proc = sp.run(cmd,stdout=log,stderr=sp.STDOUT,stdin=sp.DEVNULL,
                      timeout=180,creationflags=NO_WINDOW,cwd=out)
    if proc.returncode or not g.is_file():
        raise RuntimeError(f"Creality Print CLI {proc.returncode}, see {out/'slice.log'}")
    return g


def _verify(report, presets, multi=False):
    m,p,f = presets
    meta = report['settings']
    if not report['layer_count_matches'] or not report['positive_xy_e_words']:
        raise RuntimeError('No verified layers or extrusions')
    expected = dict(printer_settings_id=m['name'], print_settings_id=p['name'],
                    nozzle_diameter=m['nozzle_diameter'][0])
    for key in ('layer_height','sparse_infill_density','wall_loops','enable_support','brim_type','brim_width'):
        if key in p:
            expected[key] = p[key]
    for key,val in expected.items():
        got = meta.get(key)
        if got == str(val):
            continue
        if key in ('brim_width','layer_height','nozzle_diameter','sparse_infill_density') and got:
            if math.isclose(float(str(val).rstrip('%')),float(got.rstrip('%')),abs_tol=1e-5):
                continue
        raise RuntimeError(f"Unexpected {key}: {got!r} (expected {val!r})")
    if not (f['name'] in meta.get('filament_settings_id','') if multi else f['name'] == meta.get('filament_settings_id')):
        raise RuntimeError('Unexpected filament profile')


def run(name, a, out, cp):
    out, cp = Path(out).resolve(), Path(cp)
    if name == 'creality_profile':
        return _active(cp)
    if name == 'creality_catalog':
        return Catalog(cp).list(a)
    if name == 'creality_review':
        return _review(_local(a['path'],'.gcode'),a,out)
    if name == 'creality_open':
        path = _local(a['path'],'.stl')
        with (out/'creality.log').open('xb') as log:
            proc = sp.Popen([cp,path],stdin=sp.DEVNULL,stdout=log,stderr=sp.STDOUT)
            try:
                code = proc.wait(timeout=6)
                if code:
                    raise RuntimeError(f'Creality exit {code}')
            except sp.TimeoutExpired:
                pass
        return dict(pid=proc.pid,requested=str(path),import_confirmed=False)
    if name not in ('creality_slice','creality_3mf'):
        raise ValueError(name)
    presets = Catalog(cp).choose(a)
    if name == 'creality_slice':
        path = _local(a['path'],'.stl')
        result = _project(out/'project.3mf',[dict(path=str(path),color='#F2754E')],presets)
        # Loose STL input is auto-arranged (including rotations) by Creality.
        # A project preserves the part-to-bed transform for coordinate-based checks.
        if a.get('probes') or a.get('magnet_pockets'):
            g = _cli(cp,out,Path(result['project_3mf']))
            settings = _scan(g)[0]['settings']
            bounds = list(map(float,settings['objects_bounding'].split(',')))
            if any(abs(bounds[j+3]-bounds[j]-result['assembly_mm'][j]) > .05 for j in (0,1)):
                raise ValueError('Slicer changed expected XY bounds. Inspect the plate manually.')
            result['placement']='3mf'
        else:
            g = _cli(cp,out,path,presets)
            result['placement']='auto-arranged'
    else:
        result = _project(out/'project.3mf',a['parts'],presets)
        if not a.get('verify'):
            return result
        g = _cli(cp,out,Path(result['project_3mf']))
    report = _review(g,a,out)
    multi = len(result['colors']) > 1
    _verify(report,presets,multi)
    if multi:
        result['tool_changes_verified'] = (set(range(len(result['colors']))) <= set(report['tools_used'])
                                           and report['settings'].get('filament_colour','').upper().split(';') == result['colors'])
    return dict(**result,gcode=str(g),report=report,previews=report.get('previews',[]))

