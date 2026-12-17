"""Declarative FreeCAD construction. No GUI dependencies or user Python."""
import ast
import json
import math
import operator
import re
from itertools import combinations
from pathlib import Path

TYPES = {
    'box': ('Box', 'Length Width Height'),
    'cylinder': ('Cylinder', 'Radius Height'),
    'cone': ('Cone', 'Radius1 Radius2 Height'),
    'sphere': ('Sphere', 'Radius'),
    'torus': ('Torus', 'Radius1 Radius2'),
    'prism': ('Prism', 'Polygon Circumradius Height'),
}
BOOL = {'union': 'Fuse', 'fuse': 'Fuse', 'cut': 'Cut', 'intersection': 'Common', 'common': 'Common'}
OPS = [*TYPES, *BOOL, 'polygon', 'sketch', 'edit_sketch', 'import', 'extrude', 'revolve',
       'sweep', 'loft', 'fillet', 'chamfer', 'shell', 'offset', 'mirror', 'linear_pattern',
       'polar_pattern', 'split', 'scale', 'move', 'rotate', 'hole', 'seat', 'slot', 'magnet',
       'thread', 'snap', 'hinge', 'stop', 'compound']
ORIGIN = [0, 0, 0]
Z = [0, 0, 1]


def schema():
    name = {'type': 'string', 'pattern': '^[A-Za-z][A-Za-z0-9_]{0,62}$'}
    names = {'type': 'array', 'items': name}
    params = {'type': 'object', 'additionalProperties': {'type': ['number', 'string']}}
    step = {'type': 'object', 'required': ['id', 'op'],
            'properties': {'id': name, 'op': {'type': 'string', 'enum': OPS},
                           'base': name, 'tool': name, 'size': {'type': 'array'},
                           'xyz': {'type': 'array'}, 'ypr': {'type': 'array'},
                           'sections': names, 'points': {'type': 'array'},
                           'geometry': {'type': 'array'}, 'constraints': {'type': 'array'}},
            'description': 'mm, degrees; box [L,W,H], cylinder [R,H], prism [N,R,H], '
                           'boolean base/tool ids. Numeric fields accept parameter formulas. See docs/cad.md.'}
    return {'type': 'object', 'required': ['steps'], 'additionalProperties': False,
            'properties': {'parameters': params, 'overrides': params,
                           'variants': {'type': 'array', 'items': params, 'maxItems': 20},
                           'steps': {'type': 'array', 'minItems': 1, 'maxItems': 500, 'items': step},
                           'outputs': names, 'measure': {'type': 'array', 'items': names},
                           'motion': {'type': 'object', 'required': ['moving', 'fixed', 'range'],
                                      'description': 'moving and fixed ids. range [start,end,step], optional axis, center, probe angles.'}}}


def ident(name):
    if not isinstance(name, str) or not re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,62}', name):
        raise ValueError(f'Bad CAD identifier: {name!r}')
    return name


def finite(n):
    if type(n) not in (int, float) or not (-1e7 <= n <= 1e7):
        raise ValueError(f'Expected a finite CAD number ±1e7: {n!r}')
    return n


def integer(n, low=1, high=500):
    if n != int(n) or not low <= n <= high:
        raise ValueError(f'Expected an integer in {low}..{high}')
    return int(n)


class Parameters:
    """One AST for checked evaluation and for FreeCAD's expression language."""
    binary = {ast.Add: (operator.add, '+'), ast.Sub: (operator.sub, '-'),
              ast.Mult: (operator.mul, '*'), ast.Div: (operator.truediv, '/')}
    trig = {'sin': math.sin, 'cos': math.cos, 'tan': math.tan}

    def __init__(self, doc, requests):
        self.requests = requests
        self.values = {}
        self.visiting = set()
        self.formulas = {}
        if not requests:
            return
        if len(requests) > 250:
            raise ValueError('Too many parameters')
        self.sheet = doc.addObject('Spreadsheet::Sheet', 'Parameters')
        for key in requests:
            self.resolve(ident(key))
        for row, key in enumerate(self.values, 1):
            self.sheet.set(f'A{row}', key)
            cell = f'B{row}'
            formula = self.formulas[key]
            self.sheet.set(cell, '=' + formula if isinstance(requests[key], str) else formula)
            self.sheet.setAlias(cell, 'p_' + key)
        doc.recompute()
        for key, n in self.values.items():
            value = getattr(self.sheet, 'p_' + key)
            if not math.isclose(value, n, abs_tol=1e-8):
                raise ValueError(f'Parameter mismatch: {key}: {value} vs {n}')

    def resolve(self, key):
        if key in self.values:
            return self.values[key]
        if key in self.visiting or key not in self.requests:
            raise ValueError(f'Cyclic or unknown parameter: {key}')
        self.visiting.add(key)
        n, formula = self.parse(self.requests[key], '')
        self.visiting.remove(key)
        self.values[key] = n
        self.formulas[key] = formula
        return n

    def parse(self, expr, prefix='Parameters.'):
        def walk(node):
            if isinstance(node, ast.Name):
                return self.resolve(node.id), prefix + 'p_' + node.id
            if isinstance(node, ast.Constant):
                return finite(node.value), str(node.value)
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
                n, f = walk(node.operand)
                return (-n, f'(-{f})') if isinstance(node.op, ast.USub) else (n, f)
            if isinstance(node, ast.BinOp) and type(node.op) in self.binary:
                func, symbol = self.binary[type(node.op)]
                a, x = walk(node.left)
                b, y = walk(node.right)
                return finite(func(a, b)), f'({x} {symbol} {y})'
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords and len(node.args) == 1:
                key = node.func.id
                if key in self.trig:
                    n, x = walk(node.args[0])
                    return finite(self.trig[key](math.radians(n))), f'{key}({x})'
            raise ValueError(f'Unsupported CAD formula: {expr!r}')
        if not isinstance(expr, str):
            return finite(expr), str(expr)
        if len(expr) > 256:
            raise ValueError('Formula too long')
        return walk(ast.parse(expr, mode='eval').body)

    def __call__(self, value):
        return self.parse(value)[0]

    def assign(self, obj, key, value):
        n, formula = self.parse(value)
        if isinstance(value, str):
            obj.setExpression(key, formula)
        else:
            setattr(obj, key, n)


def legacy(parts):
    if not 1 <= len(parts) <= 100:
        raise ValueError('parts')
    steps = []
    prev = None
    for i, p in enumerate(parts):
        if p['shape'] not in ('Box', 'Cylinder', 'Sphere') or p.get('op', 'Fuse') not in ('Fuse', 'Cut', 'Common'):
            raise ValueError('part')
        if not all(0 < finite(n) <= 3000 for n in p['size']):
            raise ValueError('size')
        key = f'Solid{i}'
        steps.append(dict(p, id=key, op=p['shape'].lower()))
        if prev is not None:
            op = f'Operation{i}'
            steps.append(dict(id=op, op=p.get('op', 'Fuse').lower(), base=prev, tool=key))
            key = op
        prev = key
    return {'steps': steps}


class Model:
    def __init__(self, doc, params):
        import FreeCAD as A
        import Part
        self.A, self.P = A, Part
        self.doc = doc
        self.objs = {}
        self.n = Parameters(doc, params)
        self.snapshots = []
        self.notes = []

    def vec(self, seq):
        if len(seq) not in (2, 3):
            raise ValueError('Vector dimension')
        return self.A.Vector(*(self.n(x) for x in seq))

    def pose(self, obj, s):
        xyz = s.get('xyz', ORIGIN)
        obj.Placement = self.A.Placement(self.vec(xyz), self.A.Rotation(*[self.n(x) for x in s.get('ypr', ORIGIN)]))
        for key, x in zip('xyz', xyz):
            if isinstance(x, str):
                obj.setExpression('Placement.Base.' + key, self.n.parse(x)[1])

    def sketch(self, s):
        import Sketcher
        P, v, n = self.P, self.vec, self.n
        if s['op'] == 'edit_sketch':
            old = self.objs[s['base']]
            if old.TypeId != 'Sketcher::SketchObject':
                raise ValueError('Expected sketch')
            sk = self.doc.copyObject(old, False)
            for i in sorted(s.get('delete_constraints', []), reverse=True):
                sk.delConstraint(i)
            for i in sorted(s.get('delete_geometry', []), reverse=True):
                sk.delGeometry(i)
            for i, datum in s.get('datums', {}).items():
                sk.setDatum(int(i), n(datum))
            for idx, pos, point in s.get('moves', []):
                sk.movePoint(idx, pos, v(point), False)
        else:
            sk = self.doc.addObject('Sketcher::SketchObject', s['id'])
        if s['op'] == 'polygon':
            points = [v(p) for p in s['points']]
            if s.get('closed', True) and points[-1] != points[0]:
                points.append(points[0])
            for a, b in zip(points, points[1:]):
                sk.addGeometry(P.LineSegment(a, b), False)
        for g in s.get('geometry', []):
            typ = g['type']
            if typ == 'line':
                geom = P.LineSegment(v(g['a']), v(g['b']))
            elif typ == 'circle':
                geom = P.Circle(v(g['center']), v(Z), n(g['radius']))
            elif typ == 'arc':
                geom = P.Arc(v(g['a']), v(g['mid']), v(g['b']))
            elif typ == 'spline':
                geom = P.BSplineCurve()
                geom.interpolate([v(pt) for pt in g['points']], PeriodicFlag=g.get('closed', False))
            else:
                raise ValueError(typ)
            sk.addGeometry(geom, bool(g.get('construction', False)))
        for typ, *args in s.get('constraints', []):
            formula = None
            if typ in ('Radius', 'Diameter', 'Distance', 'DistanceX', 'DistanceY', 'Angle'):
                val = n(args[-1])
                if isinstance(args[-1], str):
                    formula = n.parse(args[-1])[1]
                args[-1] = math.radians(val) if typ == 'Angle' else float(val)
            index = sk.addConstraint(Sketcher.Constraint(typ, *args))
            if formula:
                sk.setExpression(f'Constraints[{index}]', formula)
        if sk.solve() != 0:
            raise ValueError('Sketch constraint conflict or redundancy')
        if s['op'] != 'edit_sketch' or 'xyz' in s or 'ypr' in s:
            self.pose(sk, s)
        return sk

    def imported(self, s):
        path = Path(s['path'])
        if not path.is_absolute() or not path.is_file() or path.as_posix().startswith('//'):
            raise ValueError('Absolute local import path required')
        ext = path.suffix.lower()
        start = len(self.doc.Objects)
        if ext == '.svg':
            import importSVG as importer
        elif ext == '.dxf':
            import importDXF as importer
        elif ext == '.fcstd':
            # Import geometry only. Do not execute document Python proxies or expressions.
            import zipfile
            from xml.etree import ElementTree as ET
            with zipfile.ZipFile(path) as file:
                root = ET.fromstring(file.read('Document.xml'))
                nodes = [node for node in root.findall('./ObjectData/Object') if node.get('name') == ident(s['object'])]
                if len(nodes) != 1:
                    raise ValueError('Missing source sketch')
                raw = nodes[0].find("./Properties/Property[@name='Geometry']/GeometryList")
                if raw is None:
                    raise ValueError('Missing sketch geometry')
                sk = self.doc.addObject('Sketcher::SketchObject', s['id'])
                for item in raw:
                    typ = item.get('type', '').split('::')[-1].removeprefix('Geom')
                    if typ not in ('LineSegment', 'Circle', 'ArcOfCircle', 'BSplineCurve', 'Ellipse'):
                        raise ValueError(f'Unsupported sketch geometry {typ}')
                import io
                for field, elements in [('Geometry', raw), ('Constraints', nodes[0].find(
                        "./Properties/Property[@name='Constraints']/ConstraintList"))]:
                    if not elements:
                        continue
                    data = io.BytesIO()
                    with zipfile.ZipFile(data, 'w') as archive:
                        archive.writestr('Persistence.xml', b'<Content>'+ET.tostring(elements)+b'</Content>')
                    sk.restorePropertyContent(field, bytearray(data.getvalue()))
                self.pose(sk, s)
                return sk
        else:
            raise ValueError('Expected SVG, DXF or FCStd sketch')
        importer.insert(str(path), self.doc.Name)
        self.doc.recompute()
        shapes = [o for o in self.doc.Objects[start:] if hasattr(o, 'Shape') and o.Shape.Edges]
        if not shapes:
            raise ValueError('No imported edges')
        import Draft
        sk = Draft.make_sketch(shapes, name=s['id'])
        if sk is None or not sk.GeometryCount:
            raise ValueError('No converted sketch geometry')
        if 'xyz' in s or 'ypr' in s:
            self.pose(sk, s)
        return sk


    def engineering(self, op, s, dims):
        A, P, v, n = self.A, self.P, self.vec, self.n
        if not all(x > 0 for x in dims):
            raise ValueError('Positive dimensions required')
        if op == 'slot':
            length, width, height = dims
            r = width / 2
            if length <= width:
                raise ValueError('slot length must exceed width')
            mid = P.makeBox(length-width, width, height, v([0, -r, 0]))
            ends = [P.makeCylinder(r, height, v([x, 0, 0])) for x in (0, length-width)]
            sh = mid.fuse(ends).removeSplitter()
        elif op == 'thread':
            # Printed trapezoidal thread. Helix overruns are clipped at both ends.
            diameter, pitch, height, depth = dims
            r = diameter / 2 - depth
            if r <= 0 or height / pitch > 150:
                raise ValueError('Thread core or turn count')
            rail = P.makeHelix(pitch, height + 2*pitch, r)
            pts = [v([r + depth*x, 0, pitch*y]) for x, y in
                   [(-.1, -.4), (1, -.12), (1, .12), (-.1, .4), (-.1, -.4)]]
            ridge = P.Wire(rail.Edges).makePipeShell([P.makePolygon(pts)], True, True)
            ridge.translate(v([0, 0, -pitch]))
            core = P.makeCylinder(r, height+4*pitch, v([0, 0, -2*pitch]))
            slab = P.makeBox(2*diameter, 2*diameter, height, v([-diameter, -diameter, 0]))
            sh = core.fuse(ridge, 1e-5).common(slab).removeSplitter()
            if len(sh.Solids) != 1 or not math.pi*r*r*height < sh.Volume < math.pi*(diameter/2)**2*height:
                raise ValueError('Thread failed core/envelope volume bounds')
        elif op == 'snap':
            length, thickness, width, hook = dims
            if length < 3*hook:
                raise ValueError('Snap too short for hook')
            outline = [[0, 0], [length, 0], [length, thickness], [length-2*hook, thickness+hook],
                       [length-2*hook, thickness], [0, thickness], [0, 0]]
            sh = P.Face(P.makePolygon([v(pt) for pt in outline])).extrude(v([0, 0, width]))
        elif op == 'stop':
            sh = P.makeBox(*dims)
        else:
            d, h, *extra = dims
            sh = P.makeCylinder(d/2, h)
            if op == 'hinge':
                bore, = extra
                sh = sh.cut(P.makeCylinder(bore/2, h))
            elif extra:
                counter_d, counter_h = extra
                sh = sh.fuse(P.makeCylinder(counter_d/2, counter_h)).removeSplitter()
        sh.Placement = A.Placement(v(s.get('xyz', ORIGIN)), A.Rotation(*[n(x) for x in s.get('ypr', ORIGIN)]))
        if 'base' in s:
            base = self.objs[s['base']].Shape
            subtract = s.get('subtract', op in ('hole', 'seat', 'slot', 'magnet'))
            sh = (base.cut(sh) if subtract else base.fuse(sh)).removeSplitter()
        return sh

    def feature(self, s):
        op, label = s['op'], s['id']
        n, v, P = self.n, self.vec, self.P
        new = lambda kind: self.doc.addObject('Part::'+kind, label)
        dims = [n(x) for x in s.get('size', [])]
        if op in TYPES:
            typ, names = TYPES[op]
            obj = new(typ)
            for key, raw, x in zip(names.split(), s['size'], dims, strict=True):
                if x <= 0 and not (typ == 'Cone' and key.startswith('Radius') and x == 0):
                    raise ValueError('Positive dimensions required')
                if key == 'Polygon':
                    integer(x, 3)
                n.assign(obj, key, raw)
            self.pose(obj, s)
            return obj
        if op == 'polygon' and any(self.vec(p).z != 0 for p in s['points']):
            vertices = [self.vec(p) for p in s['points']]
            if s.get('closed', True) and vertices[0] != vertices[-1]:
                vertices.append(vertices[0])
            obj = new('Feature')
            obj.Shape = P.makePolygon(vertices)
            self.pose(obj, s)
            self.snapshots.append(label)
            return obj
        if op in ('sketch', 'polygon', 'edit_sketch'):
            return self.sketch(s)
        if op == 'import':
            return self.imported(s)
        if op in ('compound', 'loft', 'sweep'):
            sections = [self.objs[k] for k in s['sections']]
            if op == 'compound':
                obj = new('Compound')
                obj.Links = sections
            else:
                obj = new(op.capitalize())
                obj.Sections = sections
                obj.Solid = True
                if op == 'sweep':
                    spine = self.objs[s['path']]
                    obj.Spine = (spine, ['Edge%d' % (i+1) for i in range(len(spine.Shape.Edges))])
                    obj.Frenet = s.get('frenet', False)
                else:
                    obj.Ruled = s.get('ruled', False)
            return obj
        axis = v(s.get('axis', Z))
        center = v(s.get('center', ORIGIN))
        if axis.Length == 0:
            raise ValueError('Zero axis')
        if op in ('hole', 'seat', 'slot', 'magnet', 'thread', 'snap', 'hinge', 'stop'):
            sh = self.engineering(op, s, dims)
        else:
            base = self.objs[s['base']]
            sh = base.Shape.copy()
            if op in BOOL:
                obj = new(BOOL[op])
                obj.Base, obj.Tool = base, self.objs[s['tool']]
                obj.Refine = True
                return obj
            if op == 'extrude':
                obj = new('Extrusion')
                obj.Base, obj.Solid, obj.DirMode, obj.Dir = base, True, 'Custom', axis
                n.assign(obj, 'LengthFwd', s['length'])
                return obj
            if op == 'revolve':
                obj = new('Revolution')
                obj.Source, obj.Solid, obj.Axis, obj.Base = base, True, axis, center
                n.assign(obj, 'Angle', s.get('angle', 360))
                return obj
            if op == 'mirror':
                obj = new('Mirroring')
                obj.Source, obj.Normal, obj.Base = base, axis, center
                return obj
            if op in ('fillet', 'chamfer'):
                indices = s.get('edges', 'all')
                if isinstance(indices, str):
                    if indices == 'all':
                        indices = list(range(1, len(sh.Edges)+1))
                    else:
                        unit = v({'x': [1, 0, 0], 'y': [0, 1, 0], 'z': Z}[indices])
                        indices = [i for i, e in enumerate(sh.Edges, 1)
                                   if isinstance(e.Curve, P.Line) and e.tangentAt(e.FirstParameter).cross(unit).Length < 1e-8]
                if not indices:
                    raise ValueError('No matching edges')
                obj = new(op.capitalize())
                if isinstance(s['radius'], str):
                    self.notes.append(f'{label}: edge dimensions require recipe rebuild')
                r = n(s['radius'])
                obj.Base, obj.Edges = base, [(integer(i, 1, len(sh.Edges)), r, r) for i in indices]
                return obj
            if op in ('shell', 'offset'):
                if op == 'shell':
                    obj = new('Thickness')
                    select = s.get('faces', ['top'])
                    faces = []
                    for i in select:
                        if i in ('top', 'bottom'):
                            idx = (max if i == 'top' else min)(range(len(sh.Faces)), key=lambda k: sh.Faces[k].CenterOfMass.z)
                            i = idx+1
                        faces.append('Face%d' % integer(i, 1, len(sh.Faces)))
                    obj.Faces = (base, faces)
                else:
                    obj = new('Offset')
                    obj.Source = base
                n.assign(obj, 'Value', s['distance'])
                return obj
            if op in ('polar_pattern', 'linear_pattern'):
                count = integer(n(s['count']))
                shapes = []
                for i in range(count):
                    copy = sh.copy()
                    if op == 'polar_pattern':
                        copy.rotate(center, axis, i*n(s.get('step', 360/count)))
                    else:
                        copy.translate(v(s['step'])*i)
                    shapes.append(copy)
                sh = shapes[0].fuse(shapes[1:]).removeSplitter() if s.get('fuse') and count > 1 else P.makeCompound(shapes)
            elif op == 'split':
                tool = self.objs[s['tool']].Shape
                _, pieces = sh.generalFuse([tool])
                solids = [solid for piece in pieces[0] for solid in piece.Solids]
                solids.sort(key=lambda t: tuple(t.CenterOfMass))
                if len(solids) < 2:
                    raise ValueError('Tool does not divide the solid')
                sh = solids[s['index']] if 'index' in s else P.makeCompound(solids)
            elif op == 'move':
                sh.translate(v(s['xyz']))
            elif op == 'rotate':
                sh.rotate(center, axis, n(s['angle']))
            elif op == 'scale':
                sh.scale(n(s['factor']), center)
            else:
                raise ValueError(f'Unsupported step {op}')
        obj = new('Feature')
        obj.Shape = sh
        self.snapshots.append(label)
        return obj

    def run(self, steps):
        if not 1 <= len(steps) <= 500:
            raise ValueError('Expected 1..500 CAD steps')
        for s in steps:
            key = ident(s['id'])
            if key in self.objs:
                raise ValueError(f'Duplicate CAD identifier {key}')
            try:
                obj = self.feature(s)
                obj.Label = key
                self.doc.recompute()
                if not obj.isValid() or obj.Shape.isNull() or not obj.Shape.isValid():
                    raise ValueError(f'Invalid geometry: {obj.State}')
                self.objs[key] = obj
            except Exception as e:
                raise ValueError(f"{key} ({s['op']}): {e}") from e

    @staticmethod
    def measure(fixed, moving):
        overlap = fixed.common(moving)
        volume = sum(abs(o.Volume) for o in overlap.Solids)
        return dict(distance_mm=0 if volume > 1e-9 else fixed.distToShape(moving)[0],
                    interference_mm3=volume, collision=volume > 1e-7)

    def motion(self, spec):
        fixed = self.objs[spec['fixed']].Shape
        movable = self.objs[spec['moving']].Shape
        axis, center = self.vec(spec.get('axis', Z)), self.vec(spec.get('center', ORIGIN))
        begin, end, step = [self.n(x) for x in spec['range']]
        count = math.ceil(abs(end-begin)/step) if step > 0 else -1
        if not 0 <= count <= 1440:
            raise ValueError('Invalid motion step or too many samples')
        def check(angle):
            copy = movable.copy()
            copy.rotate(center, axis, angle)
            return dict(angle_deg=angle, **self.measure(fixed, copy))
        sign = 1 if end > begin else -1
        rows = [check(begin+i*sign*step) for i in range(count)] + [check(end)]
        return dict(method='sampled OCC common + distToShape', samples=rows,
                    collisions=sum(x['collision'] for x in rows), probes=[check(self.n(x)) for x in spec.get('probe', [])])


def bounding(shape):
    bb = shape.optimalBoundingBox(False, False)
    return [bb.XLength, bb.YLength, bb.ZLength]


def export(shape, dest):
    import MeshPart
    if not shape.Solids or not shape.isValid() or shape.Volume <= 0 or not all(sh.isClosed() for sh in shape.Shells):
        raise ValueError('Expected valid closed solid(s) with positive volume')
    shape.exportStep(str(dest.with_suffix('.step')))
    mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=.025, AngularDeflection=.15, Relative=False)
    mesh.write(str(dest.with_suffix('.stl')))
    bb = mesh.BoundBox
    mm = bounding(shape)
    dims = [bb.XLength, bb.YLength, bb.ZLength]
    return dict(mm=mm, volume=shape.Volume, facets=mesh.CountFacets, solids=len(shape.Solids),
                valid=True, closed=True, mesh_mm=dims, mesh_minus_cad_mm=[x-y for x, y in zip(dims, mm)])


def one(spec, out, single):
    import FreeCAD as A
    import Part
    doc = A.newDocument()
    try:
        model = Model(doc, spec.get('parameters', {}))
        model.run(spec['steps'])
        names = spec.get('outputs', [spec['steps'][-1]['id']])
        if not names or len(set(names)) != len(names):
            raise ValueError('Specify unique output names')
        objects = [model.objs[key] for key in names]
        for obj in doc.Objects:
            if hasattr(obj, 'Shape'):
                obj.Visibility = obj in objects
        doc.recompute()
        shapes = [obj.Shape for obj in objects]
        final = shapes[0] if len(names) == 1 else Part.makeCompound(shapes)
        if single and len(final.Solids) != 1:
            raise ValueError('Expected a single solid')
        result = export(final, out/'part')
        result.update(folder=str(out), parameters=model.n.values, snapshot_steps=model.snapshots,
                      outputs=names, components={}, measurements=[], freecad=A.Version()[:3],
                      notes=model.notes)
        if len(names) > 1:
            for i, (name, shape) in enumerate(zip(names, shapes), 1):
                prefix = f'component_{i:02d}_{name}'
                result['components'][name] = dict(prefix=prefix, **export(shape, out/prefix))
        pairs = spec['measure'] if 'measure' in spec else combinations(names, 2)
        for left, right in pairs:
            result['measurements'].append(dict(a=left, b=right, **model.measure(
                model.objs[left].Shape, model.objs[right].Shape)))
        if 'motion' in spec:
            result['motion'] = model.motion(spec['motion'])
        doc.saveAs(str(out/'part.FCStd'))
        if not (out/'part.FCStd').is_file():
            raise IOError('FCStd export failed')
        (out/'recipe.json').write_text(json.dumps(spec, ensure_ascii=False, indent=2), 'utf8')
        (out/'cad_report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
        return result
    finally:
        A.closeDocument(doc.Name)


def build(a, out):
    out = Path(out)
    single = 'parts' in a
    spec = legacy(a['parts']) if single else dict(a)
    params = dict(spec.get('parameters', {}))
    variants = spec.pop('variants', [])
    overrides = spec.pop('overrides', {})
    if len(variants) > 20 or any(set(row)-set(params) for row in [overrides, *variants]):
        raise ValueError('Unknown override or too many variants')
    params.update(overrides)
    result = one(dict(spec, parameters=params), out, single)
    result['variants'] = []
    for i, row in enumerate(variants, 1):
        sub = out / f'variant_{i:02d}'
        sub.mkdir()
        variant = one(dict(spec, parameters=params | row), sub, single)
        result['variants'].append({k: variant[k] for k in ('folder', 'mm', 'parameters', 'volume')})
    return result
