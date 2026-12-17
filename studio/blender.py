"""MakerStudio offline mesh worker. Runs only inside a dedicated Blender process."""
import json
import math
import os
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def num(x, low=-10000, high=10000):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not low <= x <= high:
        raise ValueError(f"Number expected in [{low}, {high}], got {x!r}")
    return x


def vec(p):
    if len(p) != 3:
        raise ValueError("Expected 3 coordinates")
    return Vector([num(x) for x in p])


def count(n, low=1, high=256):
    if not isinstance(n, int):
        raise ValueError("Integer expected")
    return num(n, low, high)


def fonts():
    roots = [Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts",
             Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "Microsoft/Windows/Fonts",
             Path("/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"),
             Path.home() / "Library/Fonts", Path("/usr/share/fonts/truetype/dejavu")]
    return {f.name.casefold(): f for root in roots if root.is_dir()
            for f in root.iterdir() if f.suffix.lower() in (".ttf", ".otf") and f.is_file()}


def activate(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.context.view_layer.update()


def bounds(obj):
    return [Vector(f(v.co[i] for v in obj.data.vertices) for i in range(3)) for f in (min, max)]


def bake(obj):
    """Keep vertices in world millimetres. Avoid hidden object scale in modifiers."""
    activate(obj)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    obj.data.update()
    if not len(obj.data.vertices):
        raise ValueError(f"Empty mesh {obj.name}")
    return obj


def import_stl(path):
    p = Path(path)
    if not p.is_absolute() or str(p).startswith(("//", "\\\\")) or p.suffix.lower() != ".stl" or not p.is_file():
        raise ValueError("Absolute local STL expected")
    bpy.ops.object.select_all(action="DESELECT")
    if "FINISHED" not in bpy.ops.wm.stl_import(filepath=str(p), use_scene_unit=False, use_mesh_validate=False):
        raise ValueError("STL import failed")
    return bake(bpy.context.object)


def new_mesh(o):
    data = bpy.data.meshes.new("Mesh")
    vertices = [vec(p) for p in o["vertices"]]
    for domain, minimum in (("edges", 2), ("faces", 3)):
        for loop in o.get(domain, []):
            if len(loop) < minimum or (domain == "edges" and len(loop) != 2) or len(set(loop)) != len(loop):
                raise ValueError(f"Invalid {domain}")
            for idx in loop:
                count(idx, 0, len(vertices)-1)
    data.from_pydata(vertices, o.get("edges", []), o.get("faces", []))
    if data.validate():
        raise ValueError("Invalid vertex indices or duplicate geometry")
    obj = bpy.data.objects.new("Mesh", data)
    bpy.context.collection.objects.link(obj)
    return obj


def edit(obj, o):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    try:
        action = o.get("action", "normals")
        if action == "normals":
            if o.get("merge"):
                bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=num(o["merge"], 0, 1))
            bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        elif action == "append":
            for p in o.get("vertices", []):
                bm.verts.new(vec(p))
            bm.verts.ensure_lookup_table()
            for indices in o.get("edges", []):
                bm.edges.new([bm.verts[i] for i in indices])
            for indices in o.get("faces", []):
                bm.faces.new([bm.verts[i] for i in indices])
        else:
            domain = o.get("domain", "VERTS")
            seq = {"VERTS": bm.verts, "EDGES": bm.edges, "FACES": bm.faces}[domain]
            seq.ensure_lookup_table()
            selected = [seq[count(i, 0, len(seq)-1)] for i in o["indices"]]
            if action == "delete":
                bmesh.ops.delete(bm, geom=selected, context=domain)
            elif action == "extrude":
                fn = {"VERTS": bmesh.ops.extrude_vert_indiv, "EDGES": bmesh.ops.extrude_edge_only,
                      "FACES": bmesh.ops.extrude_face_region}[domain]
                result = fn(bm, **{{"VERTS": "verts", "EDGES": "edges", "FACES": "geom"}[domain]: selected})
                verts = [v for v in result.get("geom", result.get("verts", [])) if isinstance(v, bmesh.types.BMVert)]
                bmesh.ops.translate(bm, verts=verts, vec=vec(o["xyz"]))
            elif action == "move":
                verts = selected if domain == "VERTS" else list({v for e in selected for v in e.verts})
                bmesh.ops.translate(bm, verts=verts, vec=vec(o["xyz"]))
            elif action == "reverse" and domain == "FACES":
                bmesh.ops.reverse_faces(bm, faces=selected)
            else:
                raise ValueError(action)
        bm.normal_update()
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()


def retain_source(obj):
    collection = bpy.data.collections.get("Construction")
    if collection is None:
        collection = bpy.data.collections.new("Construction")
        bpy.context.scene.collection.children.link(collection)
        collection.hide_render = collection.hide_viewport = True
    src = obj.copy()
    src.data = obj.data.copy()
    src.name = obj.name + " source"
    collection.objects.link(src)
    return src


def curve(o):
    if len(o["points"]) < 2:
        raise ValueError("At least two curve points required")
    data = bpy.data.curves.new("Guide", "CURVE")
    data.dimensions = "3D"
    data.bevel_depth = num(o["radius"], .001)
    data.bevel_resolution = count(o.get("segments", 5), 1, 16)
    data.use_fill_caps = True
    spline = data.splines.new("BEZIER")
    spline.bezier_points.add(len(o["points"])-1)
    for pt, xyz in zip(spline.bezier_points, o["points"]):
        pt.co = vec(xyz)
        pt.handle_left_type = pt.handle_right_type = "AUTO"
    spline.use_cyclic_u = bool(o.get("closed", False))
    obj = bpy.data.objects.new("Curve", data)
    bpy.context.collection.objects.link(obj)
    src = retain_source(obj)
    src.location = vec(o.get("xyz", [0,0,0]))
    src.rotation_euler = [math.radians(x) for x in vec(o.get("rotate", [0,0,0]))]
    src.scale = vec(o.get("scale", [1,1,1]))
    activate(obj)
    bpy.ops.object.convert(target="MESH")
    edit(obj, {"merge": .00001})
    return obj


def text(o, placement=None):
    installed = fonts()
    default = next((k for k in ("arialbd.ttf", "arial bold.ttf", "dejavusans-bold.ttf") if k in installed), "")
    font = o.get("font", default).casefold()
    if not font or font not in installed:
        raise ValueError("Choose installed .ttf/.otf filename with list_fonts")
    body = o["text"]
    if not (0 < len(body.strip()) and len(body) <= 160):
        raise ValueError("Expected 1..160 characters")
    bpy.ops.object.text_add()
    obj = bpy.context.object
    data = obj.data
    data.font = bpy.data.fonts.load(str(installed[font]), check_existing=True)
    data.body = body
    data.size = num(o["size_mm"], .1, 1000)
    depth = num(o["depth_mm"], .01, 1000)
    bevel = num(o.get("round_mm", 0), 0, depth * .49)
    data.extrude = depth * .5 - bevel
    data.resolution_u = 12
    data.bevel_depth = bevel
    data.bevel_resolution = 4
    data.space_character = num(o.get("spacing", 1.0), .1, 5)
    src = retain_source(obj)
    bpy.ops.object.convert(target="MESH")
    edit(obj, {"merge": .00004})
    low, high = bounds(obj)
    obj.location = (-(low.x+high.x)/2, -(low.y+high.y)/2, -low.z)
    src.rotation_euler = [math.radians(x) for x in vec(o.get("rotate", [0,0,0]))]
    src.scale = vec(o.get("scale", [1,1,1]))
    src.location = src.rotation_euler.to_matrix() @ (src.scale * obj.location) + (
        placement if placement is not None else vec(o.get("xyz", [0,0,0])))
    return bake(obj)


def primitive(o):
    op = o["op"]
    if op == "box":
        bpy.ops.mesh.primitive_cube_add(size=1)
        bpy.context.object.dimensions = [num(x, .001) for x in vec(o["mm"])]
    elif op == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=num(o["radius"], .001), segments=count(o.get("segments", 48), 3))
    elif op == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(radius=num(o["radius"], .001), depth=num(o["height"], .001),
                                           vertices=count(o.get("segments", 64), 3))
    elif op == "torus":
        bpy.ops.mesh.primitive_torus_add(major_radius=num(o["radius"], .001), minor_radius=num(o["minor"], .001))
    elif op == "mesh":
        return new_mesh(o)
    elif op == "import":
        return import_stl(o["path"])
    elif op == "text":
        return text(o)
    else:
        return curve(o)
    return bake(bpy.context.object)


def transform(obj, o):
    obj.location = vec(o.get("xyz", [0, 0, 0]))
    obj.rotation_euler = [math.radians(x) for x in vec(o.get("rotate", [0, 0, 0]))]
    obj.scale = vec(o.get("scale", [1, 1, 1]))
    return bake(obj)


def apply_modifier(obj, typ, **options):
    activate(obj)
    mod = obj.modifiers.new(typ, typ)
    for k, v in options.items():
        setattr(mod, k, v)
    if "FINISHED" not in bpy.ops.object.modifier_apply(modifier=mod.name):
        raise ValueError(f"{typ} could not be applied")
    return bake(obj)


def geometry_nodes(obj, o):
    graph = bpy.data.node_groups.new("MakerGraph", "GeometryNodeTree")
    graph.use_fake_user = True
    for direction in ("INPUT", "OUTPUT"):
        graph.interface.new_socket(name="Geometry", in_out=direction, socket_type="NodeSocketGeometry")
    nodes = {"in": graph.nodes.new("NodeGroupInput"), "out": graph.nodes.new("NodeGroupOutput")}
    allow = {"GeometryNodeTransform", "GeometryNodeSetPosition", "GeometryNodeInputPosition",
             "GeometryNodeInputNormal", "GeometryNodeMeshToPoints", "GeometryNodePointsToVertices",
             "GeometryNodeSubdivideMesh", "GeometryNodeSetShadeSmooth", "ShaderNodeMath",
             "ShaderNodeVectorMath", "ShaderNodeTexNoise", "ShaderNodeCombineXYZ", "ShaderNodeSeparateXYZ"}
    if not 0 < len(o["nodes"]) <= 64:
        raise ValueError("Expected 1..64 nodes")
    for index, config in enumerate(o["nodes"]):
        if config["type"] not in allow or config["id"] in nodes:
            raise ValueError("Unsupported or duplicate node")
        n = nodes[config["id"]] = graph.nodes.new(config["type"])
        n.location = (index*220, 0)
        if "operation" in config:
            n.operation = config["operation"]
        for socket, val in config.get("values", {}).items():
            n.inputs[int(socket) if socket.isdigit() else socket].default_value = val
    nodes["in"].location = (-240, 0)
    nodes["out"].location = (len(o["nodes"])*220, 0)
    for n1, output, n2, inp in o["links"]:
        graph.links.new(nodes[n1].outputs[output], nodes[n2].inputs[inp])
    if not nodes["out"].inputs[0].is_linked:
        raise ValueError("Graph has no output")
    apply_modifier(obj, "NODES", node_group=graph)


def material(name, color, roughness=.35, metallic=0):
    m = bpy.data.materials.new(name=name)
    if m.node_tree is None:
        m.use_nodes = True
    col = tuple(num(x, 0, 1) for x in vec(color)) + (1,)
    m.diffuse_color = col
    bs = m.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = col
    bs.inputs["Roughness"].default_value = num(roughness, 0, 1)
    bs.inputs["Metallic"].default_value = num(metallic, 0, 1)
    return m


def paint(obj, opts):
    obj.data.materials.clear()
    obj.data.materials.append(material("Polymer", opts.get("color", [.032, .15, .21]),
                                       opts.get("roughness", .36), opts.get("metallic", .08)))


def relief(obj, o):
    low, high = bounds(obj)
    # Sink into the face slightly so the Boolean operation has a real overlap.
    inset = num(o.get("inset", .23), .001, high.z-low.z)
    z = high.z
    offset = vec(o.get("xyz", [0, 0, 0]))
    if offset.z:
        raise ValueError("Relief: use inset and depth_mm for Z")
    pos = Vector(((low.x+high.x)*.5+offset.x, (low.y+high.y)*.5+offset.y, z-inset))
    letters = text(dict(o, depth_mm=num(o["depth_mm"], .01)+inset), placement=pos)
    letters.location = pos
    bake(letters)
    a, b = bounds(letters)
    if any(a[i] <= low[i] or b[i] >= high[i] for i in (0, 1)):
        raise ValueError(f"Text exceeds top surface bounds: {list(b-a)}")
    apply_modifier(obj, "BOOLEAN", object=letters, operation="UNION", solver="EXACT")
    bpy.data.objects.remove(letters, do_unlink=True)
    obj.data.materials.append(material("Inlay", o.get("color", [.93, .57, .17]), .32, .24))
    for f in obj.data.polygons:
        if f.center.z > z+.0001:
            f.material_index = len(obj.data.materials)-1
    if abs(bounds(obj)[1].z - z - o["depth_mm"]) > .002:
        raise ValueError("Unexpected height after adding relief")


def perform(o, objects, last):
    op = o["op"]
    if op in ("box", "sphere", "cylinder", "torus", "mesh", "import", "curve", "text"):
        key = o.get("id", f"{op}_{len(objects)}")
        if key in objects:
            raise ValueError(f"Duplicate id {key}")
        obj = objects[key] = transform(primitive(o), o)
        obj.name = key
        paint(obj, o)
        return key
    key = o.get("target", last)
    obj = objects[key]
    if op == "boolean":
        tool = objects[o["tool"]]
        if tool == obj:
            raise ValueError("Self boolean")
        apply_modifier(obj, "BOOLEAN", object=tool, operation=o.get("mode", "UNION"), solver="EXACT",
                       material_mode="TRANSFER")
        bpy.data.objects.remove(objects.pop(o["tool"]), do_unlink=True)
    elif op == "shrinkwrap":
        tool = objects[o["tool"]]
        if tool == obj:
            raise ValueError("Self shrinkwrap")
        apply_modifier(obj, "SHRINKWRAP", target=tool, offset=num(o.get("offset", 0)))
        if not o.get("keep_tool"):
            bpy.data.objects.remove(objects.pop(o["tool"]), do_unlink=True)
    elif op == "bevel":
        apply_modifier(obj, "BEVEL", width=num(o["width"], .001), segments=count(o.get("segments", 5), 1, 32),
                       limit_method="ANGLE", angle_limit=math.radians(num(o.get("angle", 30), 0, 180)))
    elif op == "subdivide":
        levels = count(o.get("levels", 1), 1, 4)
        if len(obj.data.polygons)*4**levels > 1500000:
            raise ValueError("Too many faces after subdivision")
        apply_modifier(obj, "SUBSURF", levels=levels, render_levels=levels,
                       subdivision_type=o.get("mode", "CATMULL_CLARK"))
    elif op == "solidify":
        apply_modifier(obj, "SOLIDIFY", thickness=num(o["thickness"]), offset=num(o.get("offset", 0), -1, 1))
    elif op == "remesh":
        voxel = num(o["voxel"], .005)
        if math.prod(max(1, x/voxel) for x in obj.dimensions) > 16000000:
            raise ValueError("Excessive voxel grid")
        apply_modifier(obj, "REMESH", mode="VOXEL", voxel_size=voxel)
    elif op == "decimate":
        apply_modifier(obj, "DECIMATE", ratio=num(o["ratio"], .00001, 1))
    elif op == "nodes":
        geometry_nodes(obj, o)
    elif op in ("edit", "normals"):
        edit(obj, o)
    elif op == "transform":
        transform(obj, o)
    elif op == "material":
        paint(obj, o)
    elif op == "relief":
        relief(obj, o)
    else:
        raise ValueError(f"Unknown operation {op}")
    return key


def guard_surface(obj, z):
    # Sample the original triangles clipped at the upper boundary of the protected region.
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.normal_update()
    points = []
    triangles = set()
    for f in bm.faces:
        vs = [v.co.copy() for v in f.verts]
        clipped = []
        for a, b in zip(vs, vs[1:]+vs[:1]):
            if a.z <= z:
                clipped.append(a)
            if (a.z < z < b.z) or (b.z < z < a.z):
                clipped.append(a.lerp(b, (z-a.z)/(b.z-a.z)))
        if len(clipped) >= 3:
            triangles.add(tuple(sorted(tuple(v) for v in vs)))
            points.extend(clipped)
            points.append(sum(clipped, Vector())/len(clipped))
    if not points:
        raise ValueError("No protected faces below this Z")
    tree = BVHTree.FromBMesh(bm)
    bm.free()
    return {tuple(p) for p in points}, tree, triangles


def verify_guard(obj, protected, z):
    current = guard_surface(obj, z)
    # Identical samples have zero distance by construction. Blender's float32
    # nearest-point query can be inaccurate even for a skinny triangle's own
    # centroid, so only query new points after a change of tessellation.
    error = max((other[1].find_nearest(p)[3] for source, other in
                 [(protected, current), (current, protected)]
                 for p in source[0] - other[0]), default=0.0)
    if error > .001:
        raise ValueError(f"Protected surface changed by {error:.6f} mm")
    return dict(below_z=z, samples=len(current[0])+len(protected[0]), max_distance_mm=error, tolerance_mm=.001,
                original_triangles=len(protected[2]), identical_unoriented_triangles=current[2] == protected[2])


def audit(obj, nozzle):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bm.faces.index_update()
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    faces = set(bm.faces)
    if not faces:
        raise ValueError("No faces for STL")
    volumes = []
    while faces:
        stack = [faces.pop()]
        volume = 0.
        ref = stack[0].verts[0].co
        while stack:
            f = stack.pop()
            a, b, c = (v.co-ref for v in f.verts)
            volume += a.dot(b.cross(c))/6
            for edge in f.edges:
                for adjacent in edge.link_faces:
                    if adjacent in faces:
                        faces.remove(adjacent)
                        stack.append(adjacent)
        volumes.append(volume)
    lo, hi = bounds(obj)
    tree = BVHTree.FromBMesh(bm)
    overlap = [(i, j) for i, j in tree.overlap(tree)
               if i < j and not set(bm.faces[i].verts).intersection(bm.faces[j].verts)]
    zero = sum(f.calc_area() < 1e-10 for f in bm.faces)
    contact = sum(f.calc_area() for f in bm.faces if all(v.co.z < lo.z+.0005 for v in f.verts))
    bridges = overhang = 0.
    distances = []
    stride = max(1, len(bm.faces)//16000)
    for i, f in enumerate(bm.faces):
        c = f.calc_center_median()
        if c.z-lo.z > .001 and f.normal.z < -.707107:
            overhang += f.calc_area()
            if f.normal.z < -.995:
                bridges += f.calc_area()
        if i % stride == 0 and f.normal.length > .9:
            p, normal, index, d = tree.ray_cast(c-f.normal*.0002, -f.normal)
            if p is not None and normal.dot(f.normal) < -.5:
                distances.append(d+.0002)
    result = dict(mm=list(hi-lo), min_xyz=list(lo), max_xyz=list(hi),
                  volume=bm.calc_volume(signed=True), facets=len(bm.faces), shells=len(volumes),
                  shell_volumes_mm3=volumes[:128], negative_shells=sum(v < 0 for v in volumes),
                  bad_edges=sum(not e.is_manifold or not e.is_contiguous for e in bm.edges),
                  bad_vertices=sum(not v.is_manifold for v in bm.verts),
                  inconsistent_edges=sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
                  zero_area_faces=zero, contact_mm2=contact,
                  within_i7_bounds=all(0 < x <= m+.00001 for x,m in zip(hi-lo,[260,260,255])),
                  heuristics=dict(bvh_self_intersection_pairs=len(overlap), first_pairs=overlap[:8],
                      ray_samples=len(distances), min_wall_sample_mm=min(distances, default=None),
                      under_nozzle_samples=sum(d < nozzle for d in distances), nozzle_mm=nozzle,
                      downward_45_mm2=overhang, possible_bridge_mm2=bridges,
                      consider_supports=overhang > nozzle**2))
    bm.free()
    return result


def look_at(obj, target):
    obj.rotation_euler = (target-obj.location).to_track_quat("-Z", "Y").to_euler()


def setup_render(a, obj, out, info):
    scene = bpy.context.scene
    res = count(a.get("resolution", 960), 128, 2048)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = count(a.get("samples", 12), 1, 256)
    scene.cycles.use_denoising = True
    scene.render.resolution_x = res
    scene.render.resolution_y = int(res*.75)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(out/"render.png")
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (.22, .26, .33)
    lo, hi = bounds(obj)
    center = (lo+hi)*.5
    scale = max(hi-lo)
    opts = a.get("camera", {})
    direction = vec(opts.get("direction", [.33, -1.35, 1.65]))
    if direction.length < .001:
        raise ValueError("Invalid camera direction")
    bpy.ops.object.camera_add(location=center+direction.normalized()*scale*3.5)
    cam = scene.camera = bpy.context.object
    look_at(cam, center)
    cam.data.type = "ORTHO"
    cam.data.clip_start = max(.001, scale*.001)
    cam.data.clip_end = max(100, scale*20)
    bpy.context.view_layer.update()
    inv = cam.matrix_world.inverted()
    projected = [inv @ v.co for v in obj.data.vertices]
    fit = 2*max(max(abs(p.x), abs(p.y)*4/3) for p in projected)
    cam.data.ortho_scale = num(opts.get("width", fit*1.21), .001, 100000)
    lighting = a.get("lights", [
        {"xyz": [-.8,-1,1.9], "power": 66, "size": 1.4, "color": [1,.93,.84]},
        {"xyz": [1,.6,1.2], "power": 45, "size": 1.2, "color": [.68,.82,1]},
        {"xyz": [-.7,1.3,.7], "power": 24, "size": .85, "color": [1,.82,.6]}])
    for light in lighting:
        bpy.ops.object.light_add(type="AREA", location=center+vec(light["xyz"])*scale)
        lamp = bpy.context.object
        lamp.data.shape = "DISK"
        lamp.data.size = num(light["size"], .01, 20)*scale
        lamp.data.energy = num(light["power"], 0, 1000)*scale**2
        lamp.data.color = tuple(num(x, 0, 1) for x in vec(light.get("color", [1,1,1])))
        look_at(lamp, center)
    bpy.ops.mesh.primitive_plane_add(size=scale*100, location=(center.x, center.y, lo.z-.0005))
    floor = bpy.context.object
    floor.name = "Studio ground – render only"
    floor.data.materials.append(material("Slate", [.115,.146,.19], .72))
    floor.hide_set(True)
    floor.hide_select = True
    for area in bpy.context.screen.areas if bpy.context.screen else []:
        if area.type == "VIEW_3D":
            area.spaces.active.region_3d.view_perspective = "CAMERA"
    activate(obj)
    bpy.ops.render.render(write_still=True)
    info["render"] = str(out/"render.png")


def run(a, out):
    if not bpy.app.background:
        raise RuntimeError("Run as a separate background worker")
    if any((out/name).exists() for name in ("check.blend", "part.stl", "text.stl", "render.png", "result.json")):
        raise FileExistsError("Use a fresh output directory")
    if a.get("list_fonts"):
        return dict(fonts=sorted(f.name for f in fonts().values()))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.file_preview_type = "NONE"
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = .001
    scene.unit_settings.length_unit = "MILLIMETERS"
    objects = {}
    last = None
    protected = None
    z = a.get("protect_below_z")
    if "path" in a:
        last = perform(dict(op="import", id="base", path=a["path"]), objects, None)
        if z is not None:
            protected = guard_surface(objects[last], num(z))
    elif z is not None:
        raise ValueError("Protection requires source STL in path")
    if "text" in a:
        last = perform(dict(a, op="text"), objects, last)
    ops = a.get("ops", [])
    if len(ops) > 150:
        raise ValueError("Too many operations")
    for i, o in enumerate(ops):
        try:
            last = perform(o, objects, last)
        except Exception as exc:
            raise ValueError(f"Operation {i} {o.get('op')}: {exc}") from exc
    if not objects:
        raise ValueError("Expected text, path or ops")
    obj = objects[last]
    activate(obj)
    if len(objects) > 1:
        for item in objects.values():
            item.select_set(True)
        bpy.ops.object.join()
    nozzle = num(a.get("nozzle_mm", .4), .05, 5)
    info = audit(obj, nozzle)
    info.update(folder=str(out), blender=bpy.app.version_string)
    if protected:
        info["protected"] = verify_guard(obj, protected, z)
    if "text" in a or ops:
        filename = "text.stl" if "text" in a else "part.stl"
        path = str(out/filename)
        activate(obj)
        if "FINISHED" not in bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True, use_scene_unit=False):
            raise RuntimeError("STL export failed")
        info["stl"] = path
        imported = import_stl(path)
        exported = audit(imported, nozzle)
        info["export_delta_mm"] = [b-a for a,b in zip(info["mm"], exported["mm"])]
        info["export_check"] = exported
        if max(map(abs, info["export_delta_mm"])) > .002:
            raise ValueError("STL dimensions changed on re-import")
        if protected:
            info["protected_after_export"] = verify_guard(imported, protected, z)
        bpy.data.objects.remove(imported, do_unlink=True)
    if a.get("render"):
        setup_render(a, obj, out, info)
    activate(obj)
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(out/"check.blend"), relative_remap=True, copy=True):
        raise RuntimeError("Blend save failed")
    return info


if __name__ == "__main__":
    folder = Path(sys.argv[-1]).resolve(strict=True)
    result = run(json.loads((folder/"input.json").read_text("utf-8-sig")), folder)
    (folder/"result.json").write_text(json.dumps(result, allow_nan=False, indent=2), "utf-8")

