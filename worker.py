import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from studio.runtime import read,write
kind,out=sys.argv[1],Path(sys.argv[2])
if kind=='cad':from studio.cad import build
elif kind=='preview':from studio.visual import build
elif kind=='quality':from studio.quality import build
else:raise ValueError(kind)
write(out/'result.json',build(read(out/'input.json'),out))