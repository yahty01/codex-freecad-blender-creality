"""Run in Blender with --background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/blender_test.py."""
from pathlib import Path
import tempfile
import uuid
import runpy
import json
import sys

repo = Path(__file__).resolve().parents[1]
worker = runpy.run_path(str(repo/"studio/blender.py"))
out = Path(sys.argv[-1] if "--" in sys.argv else tempfile.gettempdir()).resolve() / ("MeshTest-"+uuid.uuid4().hex)
out.mkdir()
print("Test output:", out, flush=True)


def exercise(name, args, closed=True, n=1, dims=None):
    target = out/name
    target.mkdir()
    (target/"input.json").write_text(json.dumps(args), "utf-8")
    info = worker["run"](args, target)
    (target/"result.json").write_text(json.dumps(info, indent=2), "utf-8")
    for result in [info]+([info["export_check"]] if "export_check" in info else []):
        print(name, result["mm"], result["shells"], result["bad_edges"],
              result["heuristics"]["bvh_self_intersection_pairs"], flush=True)
        if closed:
            assert not result["bad_edges"] and not result["bad_vertices"] and not result["negative_shells"]
            assert result["volume"] > 0 and result["shells"] == n
            assert not result["heuristics"]["bvh_self_intersection_pairs"] and not result["zero_area_faces"]
        if dims:
            assert all(abs(x-y) < .001 for x,y in zip(result["mm"], dims))
    assert (target/"check.blend").stat().st_size > 1000
    if args.get("render"):
        assert (target/"render.png").read_bytes()[:4] == b"\x89PNG"
    return info


def ops(name, *items, **kwargs):
    return exercise(name, dict(ops=items), **kwargs)


assert worker["run"]({"list_fonts":True}, out)["fonts"]
box = dict(op="box", id="block", mm=[12,10,8], xyz=[0,0,4])
hole = dict(op="cylinder", id="bit", radius=1.5, height=10, xyz=[0,0,4])
saved = ops("Solid", box, dims=[12,10,8])
exercise("Inspect", dict(path=saved["stl"]), dims=[12,10,8])
ops("Import", dict(op="import", path=saved["stl"]), dict(op="transform", scale=[2,2,1], rotate=[0,0,90]),
    dims=[20,24,8])
ops("Through", box, hole, dict(op="boolean", target="block", tool="bit", mode="DIFFERENCE"))
ops("Union", box, hole, dict(op="boolean", target="block", tool="bit", mode="UNION"), dims=[12,10,10])
ops("Intersection", box, hole, dict(op="boolean", target="block", tool="bit", mode="INTERSECT"), dims=[3,3,8])
ops("Organic", box, dict(op="subdivide", levels=2), dict(op="remesh", voxel=.6), dict(op="decimate", ratio=.45))
ops("Curve", dict(op="curve", points=[[0,0,0],[0,2,3],[2,4,6],[4,2,8]], radius=.45))
ops("Shrink", dict(op="sphere", id="orb", radius=2), dict(op="sphere", id="surface", radius=2.2),
    dict(op="shrinkwrap", target="orb", tool="surface"))
ops("Torus", dict(op="torus", radius=8, minor=1.5), dict(op="normals"), dict(op="material", color=[.1,.4,.7]))
ops("Nodes", box, dict(op="nodes", nodes=[{"type":"GeometryNodeTransform", "id":"a", "values":{"Scale":[2,1,1]}}],
                        links=[["in", "Geometry", "a", "Geometry"],["a","Geometry","out","Geometry"]]),dims=[24,10,8])
plane = dict(op="mesh", vertices=[[0,0,0],[4,0,0],[4,4,0],[0,4,0]], faces=[[0,1,2,3]])
ops("Skin", plane, dict(op="solidify", thickness=2), dims=[4,4,2])
open_mesh = ops("Open", plane, closed=False)
assert open_mesh["bad_edges"] == 4
ops("Mesh", plane, dict(op="edit", action="extrude", domain="FACES", indices=[0], xyz=[0,0,3]),
    dict(op="normals"), dims=[4,4,3])
ops("Move", box, dict(op="edit", action="move", domain="VERTS", indices=[1], xyz=[.02,.04,.05]),
    dict(op="edit", action="move", domain="EDGES", indices=[3], xyz=[.01,.02,.03]))
flipped = ops("Inverted", box, dict(op="edit", action="reverse", domain="FACES", indices=list(range(6))), closed=False)
assert flipped["negative_shells"] == 1
ops("Repair", box, dict(op="edit", action="reverse", domain="FACES", indices=[3]), dict(op="normals"))
ops("Append", dict(plane, faces=[]), dict(op="edit", action="append", edges=[[0,1]], faces=[[0,1,2,3]]),
    dict(op="solidify", thickness=1))
ops("Delete", box, dict(op="edit", action="delete", domain="FACES", indices=[0]), closed=False)
overlap = ops("Conflict", box, hole, closed=False)
assert overlap["heuristics"]["bvh_self_intersection_pairs"] > 0
ops("Multiple", box, dict(hole, xyz=[15,0,5]), n=2)
exercise("Legacy", dict(text="М", size_mm=12, depth_mm=2))
ops("Cyrillic", dict(op="text", text="МЕХ", size_mm=14, depth_mm=2), n=3)
plate = ops("Plate", dict(op="box", mm=[60,30,4], xyz=[30,15,2]))
relief = dict(op="relief", text="МЕХ", size_mm=16, depth_mm=1.2, round_mm=.14)
guarded = exercise("Protected", dict(path=plate["stl"], protect_below_z=3.7, ops=[relief],
                                     render=True, resolution=256, samples=2, camera=dict(direction=[.5,-1,1.8]),
                                     lights=[dict(xyz=[0,-1,2], size=1, power=70)]), dims=[60,30,5.2])
assert guarded["protected_after_export"]["max_distance_mm"] < .001
try:
    exercise("Reject", dict(path=plate["stl"], protect_below_z=3.7, ops=[dict(op="bevel", width=.5)]))
except ValueError as exc:
    assert "Protected surface" in str(exc)
else:
    raise AssertionError("Should reject changed protected surface")
exercise("Test4", json.loads((repo/"tests/bl4.json").read_text("utf-8")), dims=[94,36,7.2])
print("Blender integration checks passed", flush=True)
