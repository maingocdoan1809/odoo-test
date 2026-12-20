from pathlib import Path
import sys


BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND.parents[1] / "plugin"))
sys.path.insert(0, str(BACKEND))
