"""Input schema shared by the MCP server and Blender worker."""
OPERATIONS = "box sphere cylinder torus mesh import text curve relief bevel subdivide solidify remesh decimate shrinkwrap boolean nodes edit normals transform material".split()


def schema():
    number = {"type": "number"}
    string = {"type": "string"}
    index = dict(type="integer", minimum=0)
    xyz = dict(type="array", minItems=3, maxItems=3, items=number)
    operation = dict(
        type="object", required=["op"],
        properties={
            "op": dict(type="string", enum=OPERATIONS),
            "id": string, "target": string, "tool": string, "path": string,
            "xyz": xyz, "mm": xyz, "rotate": xyz, "scale": xyz,
            "radius": number, "height": number, "width": number, "minor": number,
            "angle": number, "segments": dict(type="integer"), "offset": number,
            "closed": dict(type="boolean"), "keep_tool": dict(type="boolean"),
            "spacing": number, "inset": number, "domain": string, "merge": number,
            "roughness": number, "metallic": number,
            "text": string, "font": string, "size_mm": number,
            "depth_mm": number, "round_mm": number, "color": xyz,
            "points": dict(type="array", items=xyz), "action": string,
            "mode": string, "levels": dict(type="integer"),
            "ratio": number, "thickness": number, "voxel": number,
            "vertices": dict(type="array", items=xyz),
            "edges": dict(type="array", items=dict(type="array", items=index, minItems=2, maxItems=2)),
            "faces": dict(type="array", items=dict(type="array", items=index, minItems=3)),
            "indices": dict(type="array", items=index),
            "nodes": dict(type="array", items=dict(type="object")),
            "links": dict(type="array", items=dict(type="array", items=dict(anyOf=[index, string]), minItems=4, maxItems=4)),
        },
        description="Create named meshes with id and xyz in mm. Edit target (default last). boolean tool=object id, mode=UNION/DIFFERENCE/INTERSECT. relief places raised text centered on flat +Z face. See docs/blender.md for per-op options."
    )
    return dict(type="object", properties={
        "path": dict(type="string", description="Absolute local STL to import as base"),
        "ops": dict(type="array", maxItems=150, items=operation),
        "protect_below_z": dict(type="number", description="Require unchanged imported surfaces at or below world Z (mm)"),
        "render": dict(type="boolean"), "camera": dict(type="object"),
        "lights": dict(type="array", items=dict(type="object")), "samples": dict(type="integer", minimum=1, maximum=256),
        "resolution": dict(type="integer", minimum=128, maximum=2048),
        "nozzle_mm": number, "list_fonts": dict(type="boolean"),
    }, additionalProperties=False)
