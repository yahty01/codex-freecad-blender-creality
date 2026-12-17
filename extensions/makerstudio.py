bl_info = {"name":"MakerStudio","author":"MakerStudio","version":(2,0,0),
           "blender":(5,3,0),"category":"Interface","description":"Local CAD bridge for Codex"}
_stop=None
def register():
    global _stop
    import bpy,runpy
    if not bpy.app.background:
        _stop=runpy.run_path(__BRIDGE_PATH__)['attach']('Blender')
def unregister():
    global _stop
    if _stop:_stop()
    _stop=None
