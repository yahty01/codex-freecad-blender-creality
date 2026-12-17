"""B-rep measurements of full vertical cylindrical bores on STEP solids."""
from itertools import combinations
from pathlib import Path
import math
import json

TOL = 1e-5
VOLUME_TOL = 1e-7


def schema():
    positive = {'type': 'number', 'exclusiveMinimum': 0}
    count = {'type': 'integer', 'minimum': 1}
    wall = {'type': 'number', 'minimum': 0}
    return {'type': 'object', 'required': ['path'], 'additionalProperties': False, 'properties': {
        'path': {'type': 'string', 'description': 'Absolute local .step or .stp file'},
        'insert': {'type': 'object', 'required': ['diameter', 'height'], 'additionalProperties': False,
                   'description': 'mm. Height is TOTAL stack height. Count is informational.',
                   'properties': {'diameter': positive, 'height': positive, 'count': count}},
        'expected': {'type': 'object', 'additionalProperties': False,
                     'description': 'Expected common bore dimensions and total number of complete vertical bores',
                     'properties': {'diameter': positive, 'depth': positive,
                                    'bottom': wall, 'top': wall, 'count': count}},
    }}


def volume(shape):
    return sum(abs(solid.Volume) for solid in shape.Solids)


def bore(shape, face, insert):
    import FreeCAD as A
    import Part
    surface = face.Surface
    if not isinstance(surface, Part.Cylinder) or abs(surface.Axis.z) < 1 - 1e-12:
        return None
    r = surface.Radius
    x, y = surface.Center.x, surface.Center.y
    bound = face.optimalBoundingBox(False, False)
    z0, z1 = bound.ZMin, bound.ZMax
    u0, u1, v0, v1 = face.ParameterRange
    u, v = (u0+u1)/2, (v0+v1)/2
    normal = face.normalAt(u, v)
    radial = face.valueAt(u, v)-A.Vector(x, y, z0)
    if normal.dot(radial) >= 0 or abs(u1-u0-2*math.pi) > 1e-7:
        return None
    if not math.isclose(face.Area, 2*math.pi*r*(z1-z0), rel_tol=1e-6, abs_tol=1e-8):
        return None

    bb = shape.optimalBoundingBox(False, False)
    low, high = bb.ZMin-1, bb.ZMax+1
    def point(z):
        return A.Vector(x, y, z)
    def collision(radius, start, end):
        probe = Part.makeCylinder(radius, end-start, point(start))
        return volume(shape.common(probe))

    # Distinguish thickness on the axis from free access over the full disk.
    line = Part.makeLine(point(low), point(high))
    segments = [e.optimalBoundingBox(False, False) for e in shape.common(line).Edges]
    bottom = sum(e.ZLength for e in segments if abs(e.ZMax-z0) <= TOL)
    top = sum(e.ZLength for e in segments if abs(e.ZMin-z1) <= TOL)
    depth = z1-z0
    probe_radius = insert['diameter']/2 if insert else max(r-10*TOL, r*.99)
    swept = collision(probe_radius, z0, z1)
    info = dict(center=[x, y], z_min=z0, z_max=z1, diameter=2*r, depth=depth, bottom=bottom, top=top,
                probe_diameter=probe_radius*2, swept_interference_mm3=swept,
                accessible_top=collision(probe_radius, z0, high) <= VOLUME_TOL,
                accessible_bottom=collision(probe_radius, low, z1) <= VOLUME_TOL)
    if insert:
        h = insert['height']
        clearance, axial = 2*r - insert['diameter'], depth-h
        interference = collision(probe_radius, z0, z0+h)
        info.update(diametral_clearance=clearance, height_clearance=axial,
                    insert_interference_mm3=interference,
                    insert_fits=min(clearance, axial) >= -TOL and max(interference, swept) <= VOLUME_TOL)
    return info


def build(a, out):
    import FreeCAD
    import Part
    path = Path(a['path'])
    if (not path.is_absolute() or path.as_posix().startswith('//') or
            path.suffix.lower() not in ('.step', '.stp') or not path.is_file()):
        raise ValueError('Absolute local STEP file required')
    spec, insert = a.get('expected', {}), a.get('insert')
    if insert and not all(math.isfinite(insert[k]) and insert[k] > 0 for k in ('diameter','height')):
        raise ValueError('Invalid insert diameter or total stack height')
    if set(spec) - {'diameter', 'depth', 'bottom', 'top', 'count'}:
        raise ValueError('Unknown bore measurement')
    shape = Part.read(str(path))
    if shape.isNull() or not shape.Solids:
        raise ValueError('No STEP solids')
    errors = []
    valid = shape.isValid()
    closed = all(s.isClosed() for s in shape.Shells)
    if not valid or not closed:
        raise ValueError('STEP is invalid or has open shells')
    boxes = shape.optimalBoundingBox(False, False)
    result = dict(valid=valid, closed=closed, solids=len(shape.Solids), volume=volume(shape),
                  mm=[boxes.XLength, boxes.YLength, boxes.ZLength], errors=errors,
                  expected=spec, insert=insert, pairs=[], pockets=[],
                  method='OCC B-rep, complete vertical cylindrical faces, axial walls and cylindrical sweeps',
                  tolerance_mm=TOL, volume_tolerance_mm3=VOLUME_TOL)
    for (i, first), (j, second) in combinations(enumerate(shape.Solids), 2):
        overlap = volume(first.common(second))
        result['pairs'].append(dict(a=i, b=j, interference_mm3=overlap,
                                    distance_mm=0 if overlap > VOLUME_TOL else first.distToShape(second)[0]))
        if overlap > VOLUME_TOL:
            errors.append(f'Solid interference {i}/{j}')
    for face in shape.Faces:
        sample = bore(shape, face, insert)
        if sample:
            result['pockets'].append(sample)
    pockets = sorted(result['pockets'], key=lambda p: (p['center'],p['z_min']))
    result['pockets'] = pockets
    if not pockets and (insert or spec):
        errors.append('No complete vertical bores')
    if 'count' in spec and len(pockets) != spec['count']:
        errors.append(f'Found {len(pockets)} bores, expected {spec["count"]}')
    for i, sample in enumerate(pockets):
        for key in spec:
            if key != 'count' and not math.isclose(spec[key], sample[key], abs_tol=TOL):
                errors.append(f'Bore {i}: expected {key} {spec[key]}, measured {sample[key]}')
        if insert and not sample['insert_fits']:
            errors.append(f'Bore {i}: insert collision or insufficient room')
    result['matches'] = not errors if spec or insert else None
    result['requires_during_build'] = bool(insert) and any(
        p['insert_fits'] and not (p['accessible_top'] or p['accessible_bottom']) for p in pockets)
    (Path(out)/'inspection.json').write_text(json.dumps(result, indent=2, allow_nan=False),'utf8')
    return result
