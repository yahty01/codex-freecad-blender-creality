# MakerStudio. Loaded by FreeCAD's standard user Mod search path.
def _start_makerstudio():
    import runpy
    from pathlib import Path
    bridge=Path(__BRIDGE_PATH__)
    if bridge.is_file():
        runpy.run_path(str(bridge))['attach']('FreeCAD')
_start_makerstudio()
