"""Write the generated SV wrapper: python gen_wrap.py <out.sv>"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import spec

Path(sys.argv[1]).write_text(spec.gen_sv())
