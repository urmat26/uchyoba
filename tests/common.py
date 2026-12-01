import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_mod(name, subdir="api"):
    spec = importlib.util.spec_from_file_location(name, ROOT / subdir / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
