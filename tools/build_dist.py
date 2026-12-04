#!/usr/bin/env python3
"""Build the distributions from this tree: <NAME>-<version>.zip (everything) and <NAME>-slim-<version>.zip
(runtime + schemas + policy + docs + one example workspace pack, under a file-count cap for skill packaging).
NAME and version come from product.json; nothing here knows the product name.
usage: python tools/build_dist.py [--out DIR] [--cap 100]"""
import json, sys, zipfile
from pathlib import Path
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__", ".venv", ".venv-test", "node_modules"}
SLIM_TOP = ["README.md", "SKILL.md", "PROTOCOL.md", "PACKS.md", "policy.json", "product.json"]
SLIM_DIRS = ["hook", "schemas", "examples/ok", "examples/cases/method_pack_ok", "examples/staged_pack", "examples/research_brief"]

def files(base):
    for p in sorted(base.rglob("*")):
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP_DIRS) and p.suffix not in (".pyc", ".zip"):
            yield p

def write(zpath, paths, top):
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in paths: z.write(p, "%s/%s" % (top, p.relative_to(ROOT).as_posix()))
    return len(paths)

def main(argv):
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else Path.cwd()
    cap = int(argv[argv.index("--cap") + 1]) if "--cap" in argv else 100
    prod = json.loads((ROOT / "product.json").read_text("utf-8")); name, ver = prod["NAME"], prod["version"]
    out.mkdir(parents=True, exist_ok=True)
    full = [p for p in files(ROOT) if p.name != ".gitignore"]
    slim = [ROOT / n for n in SLIM_TOP] + [p for d in SLIM_DIRS for p in files(ROOT / d)]
    if len(slim) >= cap:
        print("slim distribution has %d files, cap is %d (exclusive)" % (len(slim), cap), file=sys.stderr); return 2
    fz, sz = out / ("%s-%s.zip" % (name, ver)), out / ("%s-slim-%s.zip" % (name, ver))
    nf, ns = write(fz, full, "%s-%s" % (name, ver)), write(sz, slim, "%s-slim-%s" % (name, ver))
    print(json.dumps({"full": str(fz), "full_files": nf, "slim": str(sz), "slim_files": ns, "cap": cap}))
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
