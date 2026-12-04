#!/usr/bin/env python3
"""Drift hook: stdlib only, one-shot, no daemon, never dispatches workers.
Core is imported in-process when possible; a subprocess is the fallback.
  check  WS [--close TICKET] [--no-append] [--no-fix] [--core PATH] [--subprocess]
  append WS TICKET [--by X] [--status S] [--stage ID] [--note TEXT] [--handoff-to Y] [--bind KIND=PATH] [--spec FILE|JSON] [--evidence PATH]
helpers (hook/workspace.py): init | install | open | claim | close | status | show (stages: hook/stages.py)   (run with no args for usage)
exit: 0 pass | 2 block / refused | 3 usage or tool error | 4 routed to hub/.
stdout = one JSON object (errors: {"ok": false, "rc", "error", "fix"}), stderr = human-readable summary. Core: installed `harness`, or CORE_PATH / --core."""
import sys
sys.dont_write_bytecode = True
import json, os, re, ast, hashlib, contextlib, io, subprocess, argparse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import stages as S

ROOT = Path(__file__).resolve().parent.parent
PRODUCT = json.loads((ROOT / "product.json").read_text(encoding="utf-8"))
BLOCK = {"domain_invalid", "stale_or_dead_ref", "dangling_edge", "misrouted_path", "ticket_unknown_contract", "ticket_schema",
         "pack_schema", "registry_schema", "unreadable_json", "log_tampered", "single_writer_violation", "close_with_open_drift", "core_missing", "stage_violation"}
INFO = {"pack_recommended", "core_too_old"}
FAN, LIMIT, ACCEPT, JOURNAL = 3, 2, "rerun hook, this drift key absent", "_autofix.json"
VIA = "auto"
USAGE = __doc__

def q(x):
    x = str(x); return '"%s"' % x if (" " in x and not x.startswith('"')) else x
def hookcmd():
    """The command the user actually invoked, so Fix: lines can be copied as-is."""
    a0 = Path(sys.argv[0]) if sys.argv and sys.argv[0] else ROOT / "hook"
    if a0.name in ("__main__.py", "drift_hook.py"): a0 = a0.parent
    elif a0.suffix == ".py": a0 = ROOT / "hook"
    return "python " + q(a0)
def cmdsub(text): return str(text).replace("python hook", hookcmd())
def err(text): print(cmdsub(text), file=sys.stderr)
def fail(rc, msg, **extra):
    """Uniform error: JSON object on stdout, text (with Fix:) on stderr, return the exit code."""
    msg = cmdsub(msg); e, _, fix = msg.partition("\nFix:")
    obj = {"ok": False, "rc": rc, "error": e.strip()}
    if fix.strip(): obj["fix"] = fix.strip()
    obj.update(extra)
    print(json.dumps(obj, ensure_ascii=True)); print(msg, file=sys.stderr); return rc

def slash(s): return str(s).replace("\\", "/").lstrip("/")
def rel(ws, p):
    try: return slash(Path(p).resolve().relative_to(Path(ws).resolve()))
    except (ValueError, OSError): return slash(p)
def wsp(ws, r): return ws / slash(r)
def vt(s): return tuple(int(x) for x in s.split("."))
def vkey(s):
    try: return vt(s)
    except ValueError: return (0,)

def set_core(path):
    if not path: return
    os.environ["CORE_PATH"] = str(path)
    p = str(path)
    if p in sys.path: sys.path.remove(p)
    sys.path.insert(0, p)

def policy(ws):
    p = json.loads((ROOT / "policy.json").read_text(encoding="utf-8"))
    ov = ws / "policy.json"
    if ov.exists():
        try:
            o = read_json(ov)
            p.setdefault("tiers", {}).update(o.get("tiers") or {}); p.setdefault("hints", {}).update(o.get("hints") or {})
            p["waive"] = list(o.get("waive") or [])
        except Exception: pass
    return p

def tier(d, pol):
    t = (pol.get("tiers") or {}).get(d["type"], {})
    return t["tier"] if t.get("tier") else ("block" if d["type"] in BLOCK else "info" if d["type"] in INFO else "route")
def hint(d, pol): return (pol.get("hints") or {}).get(d["type"], "")
def responsible(d, pol):
    r = dict(((pol.get("tiers") or {}).get(d["type"], {})).get("responsible") or {"zone": "skill"})
    parts = slash(d.get("target", "")).split("/")
    if parts[:1] == ["packs"] and len(parts) >= 2: r.setdefault("packId", parts[1])
    return r
def key_of(d): return d["type"] + "|" + slash(d.get("target", ""))

# ---- Core access: in-process first, subprocess fallback ----
def core(*a):
    if VIA != "subprocess":
        try: return core_in(*a)
        except Exception:
            if VIA == "inprocess": raise
    return core_sub(*a)

def core_in(*a):
    from harness.cli import validate
    from harness.host import HostGateway
    cmd, arg = a[0], a[1] if len(a) > 1 else None
    if cmd == "validate":
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = validate(arg)
        return rc, None, (buf.getvalue() or "")[-240:].strip()
    try:
        gw = HostGateway(arg)
        return 0, (gw.maintenance() if cmd == "maintain" else gw.catalog()), ""
    except Exception as x:
        return 1, None, ("%s: %s" % (type(x).__name__, x))[-240:]

def _sub(*a):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    if os.environ.get("CORE_PATH"): env["PYTHONPATH"] = os.environ["CORE_PATH"] + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, "-m", "harness", *a], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)

def core_sub(*a):
    p = _sub(*a)
    try: j = json.loads(p.stdout)
    except ValueError: j = None
    return p.returncode, j, (p.stderr or p.stdout)[-240:].strip()

def graph_findings(d):
    """Core's projected graph findings (entry_nodes, unsatisfied_inputs, ...) or None."""
    if VIA != "subprocess":
        try:
            from harness import Harness
            return Harness.load(d).project_graph()["findings"]
        except Exception:
            if VIA == "inprocess": return None
    out = {}
    for line in _sub("validate", str(d)).stdout.splitlines():
        m = re.match(r"\s+(entry_nodes|unsatisfied_inputs)\s+(\[.*\])\s*$", line)
        if m:
            try: out[m.group(1)] = ast.literal_eval(m.group(2))
            except Exception: pass
    return out or None

def in_range(v, spec):
    for part in spec.split(","):
        op, n = (part[:2], part[2:]) if part[:2] == ">=" else (part[:1], part[1:])
        if (op == ">=" and vt(v) < vt(n)) or (op == "<" and vt(v) >= vt(n)): return False
    return True

# ---- json, schema, hash chain ----
def read_json(path, add=None, ws=None):
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf") and add:
        typ = "bom_domain_json" if "domain" in Path(path).parts else "bom_json"
        add(typ, rel(ws, path) if ws else slash(path.name), "none", "skill", "UTF-8 BOM; Core cannot load it")
    return json.loads(raw.decode("utf-8-sig"))

def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

def check_schema(v, s, path, out):
    tm = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool, "number": (int, float), "null": type(None)}
    if "type" in s:
        ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not any(isinstance(v, tm[t]) for t in ts):
            out.append(path + ": wrong type"); return
    if "enum" in s and v not in s["enum"]: out.append("%s: %r not in %s" % (path, v, s["enum"]))
    if "anyOf" in s and not any(_branch_ok(v, sub) for sub in s["anyOf"]): out.append(path + ": no anyOf branch matches")
    if isinstance(v, dict):
        out += [path + "." + k + ": missing" for k in s.get("required", []) if k not in v]
        for k, sub in s.get("properties", {}).items():
            if k in v: check_schema(v[k], sub, path + "." + k, out)
        ap = s.get("additionalProperties")
        if isinstance(ap, dict):
            for k, x in v.items():
                if k not in s.get("properties", {}): check_schema(x, ap, path + "." + k, out)
    if isinstance(v, list) and "items" in s:
        for i, x in enumerate(v): check_schema(x, s["items"], "%s[%d]" % (path, i), out)
def _branch_ok(v, s):
    probe = []; check_schema(v, s, "", probe); return not probe
def schema(name): return json.loads((ROOT / "schemas" / (name + ".schema.json")).read_text(encoding="utf-8"))

def h(e): return hashlib.sha256(json.dumps({k: v for k, v in e.items() if k != "hash"}, sort_keys=True).encode()).hexdigest()
def chain_ok(log):
    prev = None
    for e in log:
        if e.get("prev") != prev or e.get("hash") != h(e): return False
        prev = e["hash"]
    return True
def add_row(t, by, note, **extra):
    e = {"by": by, "status": t.get("status", "open"), "note": note, **extra, "prev": t["log"][-1]["hash"] if t.get("log") else None}
    e["hash"] = h(e); t.setdefault("log", []).append(e)
    t["head"] = {"hash": e["hash"], "n": len(t["log"])}  # lets check notice a removed tail row

def log_problem(t):
    """Why this ticket's log/top-level state is not what the CLI would have written, or None. Catches accidental edits and drift; a person editing every field consistently is out of scope."""
    log = t.get("log") or []
    if not chain_ok(log): return "hash chain broken"
    if log:
        last, hd = log[-1], t.get("head")
        if isinstance(hd, dict) and (hd.get("hash") != last.get("hash") or hd.get("n") != len(log)):
            return "log head says %s row(s) ending %s, file has %d (a row was removed or added outside the CLI)" % (hd.get("n"), str(hd.get("hash"))[:8], len(log))
        if t.get("status") != last.get("status"): return "top-level status %r but the last log row says %r (status changes must go through the CLI)" % (t.get("status"), last.get("status"))

def writer_problem(t):
    cur = None
    for e in t["log"]:
        by = e.get("by", "")
        if by == t.get("owner") or by.startswith("hook:"):
            if e.get("handoff_to"): cur = e["handoff_to"]
            continue
        cur = cur or by
        if by != cur: return "row by %r while writer is %r" % (by, cur)
        if e.get("handoff_to"): cur = e["handoff_to"]
    if cur is not None and cur != t["agent"]: return "agent is %r but log says %r (handoff row must come first)" % (t["agent"], cur)

def is_core(d): return any((d / n).exists() for n in ("manifest.json", "nodes.json", "capabilities.json"))
def tgt_of(ws, d):
    try:
        p = Path(d).resolve().relative_to(Path(ws).resolve())
        return "/".join(p.parts[:3]) if p.parts[:1] == ("packs",) else slash(p)
    except ValueError: return slash(d)

# ---- detection ----
def detect(ws):
    D = []
    def add(typ, tgt, via, handler, detail=""): D.append({"type": typ, "target": slash(tgt), "core": via, "handler": handler, "detail": str(detail)[:160]})
    ip = ws / "host-index.json"; idx = {"capabilities": {}}
    try:
        if ip.exists():
            idx = read_json(ip, add, ws); out = []; check_schema(idx, schema("host-index"), "host-index", out)
            for m in out: add("registry_schema", "host-index.json", "none", "skill", m)
    except ValueError as x: add("unreadable_json", "host-index.json", "none", "human", x); idx = {"capabilities": {}}
    caps = idx.get("capabilities") if isinstance(idx.get("capabilities"), dict) else {}
    reg, seen, kinds = {}, {}, {}
    for k, e in caps.items():
        if not isinstance(e, dict) or "domain" not in e: continue
        dres = wsp(ws, e["domain"]).resolve()
        reg.setdefault(dres, []).append(e.get("capability_id")); seen.setdefault((e.get("capability_id"), dres), []).append(k)
        if e.get("kind"): kinds[dres] = e["kind"]
    for (cid, _), ks in seen.items():
        if len(ks) > 1: add("duplicate_registration", cid, "none (catalog lists both)", "human", ks)
    needs_core = any(is_core(pj.parent / "domain") for pj in ws.glob("packs/*/*/pack.json")) or any(is_core(d) for d in reg if d.is_dir())
    try:
        from harness._version import __version__ as cv
    except ImportError:
        cv = None
        if needs_core: add("core_missing", "harness", "none", "human", "Core package `harness` not found (needed because an installed pack has a Core domain: a domain/ folder with manifest.json, nodes.json or capabilities.json)")
    if cv and not in_range(cv, PRODUCT["core"]["range"]): add("core_out_of_range", "harness " + cv, "none", "human", PRODUCT["core"]["range"])
    packs, metas = {}, {}
    for pj in sorted(ws.glob("packs/*/*/pack.json")):
        key = "/".join(pj.parent.parts[-3:]); packs[key] = pj.parent
        try: meta = read_json(pj, add, ws)
        except ValueError as x: add("unreadable_json", key, "none", "skill", x); continue
        metas[key] = meta if isinstance(meta, dict) else {}
        out = []; check_schema(meta, schema("pack"), "pack", out)
        for m in out: add("pack_schema", key, "none", "skill", m)
        for k in schema("pack").get("x-recommended", []):
            if k not in metas[key]: add("pack_recommended", key, "none", "skill", "missing " + k)
        if cv and isinstance(metas[key].get("minimumCoreVersion"), str) and vkey(metas[key]["minimumCoreVersion"]) > vt(cv): add("core_too_old", key, "none", "human", cv)
        miss = [f for f in list(metas[key].get("files") or []) + list(metas[key].get("methods") or []) if isinstance(f, str) and not wsp(pj.parent, f).exists()]
        if miss: add("pack_file_missing", key, "none", "skill", sorted(set(miss))[:5])
        for m in S.validate_decl(metas[key]): add("pack_stages_invalid", key, "none", "skill", m)
        if not any(p == pj.parent.resolve() or p == (pj.parent / "domain").resolve() for p in reg): add("unregistered_pack", key, "none (disk vs host-index diff)", "skill")
    doms = {d: None for d in reg} | {(p / "domain").resolve(): None for p in packs.values() if is_core(p / "domain")}
    catalogs = {}
    for d in doms:
        t = tgt_of(ws, d)
        if not d.is_dir(): add("dangling_registration", t, "none (registered domain dir is missing)", "human", reg.get(d, [])); continue
        for jf in d.glob("*.json"):
            try: read_json(jf, add, ws)
            except ValueError as x: add("unreadable_json", rel(ws, jf), "none", "skill", x)
        if not is_core(d):
            pd = d if (d / "pack.json").exists() else d.parent if (d.parent / "pack.json").exists() else None
            if pd is None and d in reg and cv: add("domain_invalid", t, "none (no Core domain and no pack.json here)", "skill", "registered path is neither a Core domain nor a pack folder")
            continue
        if not cv: continue
        rc, _, err = core("validate", str(d))
        if rc: add("domain_invalid", t, "validate (exit %d)" % rc, "skill", err); continue
        rc, j, err = core("maintain", str(d))
        if j is None: add("stale_or_dead_ref", t, "maintain (exit %d)" % rc, "skill", "maintain crashed: " + err); continue
        hard = [f["kind"] for f in j["findings"] if f["kind"] in ("stale_reference", "stale_node_binding")]
        soft = [f["kind"] for f in j["findings"] if f["kind"] not in ("stale_reference", "stale_node_binding")]
        if hard: add("stale_or_dead_ref", t, "maintain (exit %d, %s)" % (rc, j["status"]), "skill", hard)
        if soft: add("maintain_finding", t, "maintain", "skill", soft)
        rc, c, _ = core("catalog", str(d))
        catalogs[d] = c if rc == 0 and c else {"capabilities": []}
        ids, needs = {x["capability_id"] for x in catalogs[d]["capabilities"]}, {n for x in catalogs[d]["capabilities"] for n in x.get("needs") or []}
        if d in reg:
            for cid in reg[d]:
                if rc == 0 and cid not in ids: add("registered_id_not_in_catalog", cid, "catalog", "human", "session would silently drop it")
        gf = graph_findings(d)
        if gf is not None:  # Core accepted the graph; an unfed input or a missing entry still stalls the loop -> route
            unmet = sorted(set(gf.get("unsatisfied_inputs") or []) - needs)
            if unmet: add("graph_gap", t, "validate (graph findings)", "skill", "inputs no node produces and no capability lists in `inputs`: %s" % unmet)
            elif not (gf.get("entry_nodes") or []) and not needs: add("graph_gap", t, "validate (graph findings)", "skill", "no entry node and no capability declares an external input")
    # package-root capability file vs Core catalog / registration
    for key, p in packs.items():
        meta = metas.get(key) or {}; cf = p / slash(meta.get("capability") or "capability.json")
        if not cf.is_file(): continue
        try: cap = read_json(cf, add, ws)
        except ValueError as x: add("unreadable_json", key + "/" + cf.name, "none", "skill", x); continue
        if not isinstance(cap, dict): continue
        dom = (p / "domain").resolve(); mine = reg.get(p.resolve(), []) + reg.get(dom, [])
        if dom in catalogs:
            ids = {x["capability_id"] for x in catalogs[dom]["capabilities"]}
            refs = sorted(set(re.findall(r"cap\.[A-Za-z0-9_.\-]*[A-Za-z0-9_]", json.dumps(cap))) - ids)
            if refs: add("capability_mismatch", key, "catalog (root capability file vs Core)", "skill", "%s references capability ids not in the Core catalog: %s" % (cf.name, refs))
        elif p.resolve() in reg and cap.get("id") and cap["id"] not in reg[p.resolve()]:
            add("capability_mismatch", key, "none (root capability file vs host-index)", "skill", "%s id %r is not the registered capability_id %s" % (cf.name, cap["id"], reg[p.resolve()]))
    graph(ws, packs, add)
    return D, packs, reg, idx

def graph(ws, packs, add):
    adj, nodes_of = {}, {}
    for key, p in packs.items():
        nf = p / "domain" / "nodes.json"
        try: ns = read_json(nf) if nf.exists() else []
        except ValueError: ns = []
        ns = [n for n in ns if isinstance(n, dict)] if isinstance(ns, list) else []; ids = {n.get("node_id") for n in ns}; nodes_of[key] = ids
        for n in ns:
            for r in n.get("return_to") or []:
                if r not in ids: add("dangling_edge", key, "none (graph; Core validate may also flag it)", "skill", "node %s return_to %s" % (n.get("node_id"), r))
        blob = "".join((p / n).read_text("utf-8", "replace") for n in ("SKILL.md", "profile.md") if (p / n).exists())
        try: meta = read_json(p / "pack.json")
        except ValueError: meta = {}
        declared = {x for k in ("requires", "dependencies", "dependsOn") for x in (meta.get(k) or []) if isinstance(x, str)}
        for okey in packs:
            oid = okey.split("/")[1]
            if oid != key.split("/")[1] and (oid in declared or "packs/" + oid in blob):
                add("module_direct_edge", key, "none (protocol graph)", "skill", "%s -> %s" % (key.split("/")[1], oid)); adj.setdefault(key.split("/")[1], set()).add(oid)
    seen = set()
    def cyc(n, st):
        if n in st: return True
        if n in seen: return False
        st.add(n); r = any(cyc(m, st) for m in adj.get(n, ())); st.discard(n); seen.add(n); return r
    for n in list(adj):
        if n not in seen and cyc(n, set()): add("cycle", n, "none (protocol graph)", "skill", "pack dependency cycle")
    fin = {}
    for a, bs in adj.items():
        for b in bs: fin[b] = fin.get(b, 0) + 1
    for n in set(fin) | set(adj):
        if fin.get(n, 0) >= FAN or len(adj.get(n, ())) >= FAN: add("high_junction", n, "none (protocol graph)", "skill", "fan-in=%d fan-out=%d" % (fin.get(n, 0), len(adj.get(n, ()))))
    by_id = {}
    for key in packs: by_id.setdefault(key.split("/")[1], []).append(key)
    for pid, ks in by_id.items():
        ks.sort(key=lambda k: vkey(k.split("/")[2]))
        for a, b in zip(ks, ks[1:]):
            if nodes_of[a] - nodes_of[b]: add("topology_changed", b, "none (graph diff between versions)", "skill", "nodes dropped since %s: %s" % (a.split("/")[2], sorted(nodes_of[a] - nodes_of[b])))

def tickets(ws, D, packs, reg, closing):
    T, pk = {}, lambda t: "packs/%s/%s" % (t["contract"]["packId"], t["contract"]["version"])
    files = []
    for folder in ("tickets", "hub"):
        if (ws / folder).exists(): files += sorted((ws / folder).glob("*.json"))
    for tp in files:
        if tp.name.startswith("_"): continue
        try: t = read_json(tp, None, ws)
        except ValueError as x: D.append({"type": "unreadable_json", "target": slash(tp.name), "core": "none", "handler": "human", "detail": str(x)}); continue
        tid = t.get("id", tp.stem) if isinstance(t, dict) else tp.stem; T[tid] = (tp, t)
        out = []; check_schema(t, schema("ticket"), "ticket", out)
        if out: D.append({"type": "ticket_schema", "target": tid, "core": "none", "handler": "skill", "detail": "; ".join(out)[:160]}); continue
        def add(typ, why, handler="human"): D.append({"type": typ, "target": tid, "core": "none", "handler": handler, "detail": str(why)[:160]})
        lp = log_problem(t)
        if lp: add("log_tampered", lp)
        w = writer_problem(t)
        if w: add("single_writer_violation", w)
        if t.get("drift") or "contract" not in t: continue
        sp = S.log_stage_problem(t, stage_ctx(ws, t))
        if sp: add("stage_violation", sp)
        c = t["contract"]; base = ws / pk(t)
        if not (base / "pack.json").exists(): add("ticket_unknown_contract", c)
        else:
            ok_ids = reg.get(base.resolve(), []) + reg.get((base / "domain").resolve(), [])
            if c["capability_id"] not in ok_ids: add("misrouted_path", "capability %s is not registered to %s" % (c["capability_id"], pk(t)), "skill")
        for a in t.get("artifacts") or []:
            ref = a.get("path") or a.get("pointer")
            if ref and not wsp(ws, ref).exists(): add("dangling_edge", "artifact " + ref, "skill")
        hit = [d["type"] for d in D if d["target"] == pk(t) and d["type"] in BLOCK]
        if hit and (t["status"] == "done" or closing == tid): add("close_with_open_drift", hit, "skill")
    return T, pk

# ---- autofix ----
def journal(ws):
    p = ws / "hub" / JOURNAL
    if p.exists():
        try: return p, read_json(p)
        except ValueError: pass
    return p, {"log": []}
def note_fix(ws, note, **extra):
    p, j = journal(ws); t = {"status": "applied", "log": j.get("log", [])}
    add_row(t, "hook:autofix", note, **extra); j["log"] = t["log"]; write_json(p, j)

def unique_domain(ws, packs, cid):
    hits = []
    for key, p in packs.items():
        d = p / "domain"
        if not (d / "capabilities.json").exists(): continue
        rc, c, _ = core("catalog", str(d))
        if rc == 0 and c and cid in {x["capability_id"] for x in c.get("capabilities") or []}: hits.append(slash(d.relative_to(ws)))
    return hits[0] if len(hits) == 1 else None

def apply_fixes(ws, D, packs, idx):
    applied = []
    for d in list(D):  # 1. strip UTF-8 BOM
        if d["type"] not in ("bom_json", "bom_domain_json"): continue
        path = wsp(ws, d["target"]); raw = path.read_bytes() if path.exists() else b""
        if raw.startswith(b"\xef\xbb\xbf"):
            path.write_bytes(raw[3:]); note_fix(ws, "stripped UTF-8 BOM", target=d["target"], reversible={"kind": "bom", "path": d["target"]})
            applied.append({"type": d["type"], "target": d["target"]})
    if any(d["type"] == "duplicate_registration" for d in D) and isinstance(idx.get("capabilities"), dict):  # 2. same capability_id AND same domain twice: keep first
        new, removed, seen = {}, [], set()
        for k, e in idx["capabilities"].items():
            sig = (e.get("capability_id"), str(wsp(ws, e.get("domain", "")).resolve())) if isinstance(e, dict) and "domain" in e else None
            if sig and sig in seen: removed.append(k); continue
            if sig: seen.add(sig)
            new[k] = e
        if removed:
            idx["capabilities"] = new; write_json(ws / "host-index.json", idx)
            note_fix(ws, "removed duplicate registration keys", reversible={"kind": "duplicate_keys", "removed": removed, "kept": list(new)})
            applied.append({"type": "duplicate_registration", "target": ",".join(removed)})
    for d in list(D):  # 3. dangling registration with exactly one catalog hit
        if d["type"] != "dangling_registration": continue
        cids = d.get("detail") or []
        if isinstance(cids, str):
            try: cids = ast.literal_eval(cids)
            except Exception: cids = []
        paths = {unique_domain(ws, packs, c) for c in cids if c}; paths.discard(None)
        if len(paths) != 1: continue
        dest, changed = next(iter(paths)), []
        for k, e in (idx.get("capabilities") or {}).items():
            if isinstance(e, dict) and e.get("capability_id") in cids and not wsp(ws, e.get("domain", "")).is_dir(): e["domain"] = dest; changed.append(k)
        if changed:
            write_json(ws / "host-index.json", idx)
            note_fix(ws, "remapped dangling domain to the unique catalog hit", reversible={"kind": "remap", "keys": changed, "from": d["target"], "to": dest})
            applied.append({"type": "dangling_registration", "target": d["target"], "to": dest})
    return applied

# ---- hub (route) ----
def hub_files(ws):
    out = []
    if (ws / "hub").exists():
        for p in sorted((ws / "hub").glob("*.json")):
            if p.name.startswith("_"): continue
            try: out.append((p, read_json(p)))
            except ValueError: pass
    return out

def route_hub(ws, D, pol, idx):
    routed, owner, existing = [], idx.get("owner") or "owner", {}
    for p, t in hub_files(ws):
        k = (t.get("drift") or {}).get("key")
        if k: existing[k] = (p, t)
    for d in D:
        if tier(d, pol) != "route": continue
        k = key_of(d)
        ev = {"target": d.get("target"), "detail": d.get("detail"), "core": d.get("core"), "graph": d["type"] in {"module_direct_edge", "cycle", "high_junction", "topology_changed", "dangling_edge", "graph_gap"}}
        if k in existing:
            p, t = existing[k]
            if t.get("status") in ("open", "in_progress"): routed.append(t); continue
            attempts = int((t.get("drift") or {}).get("attempts") or 0) + (1 if t.get("status") == "done" else 0)
            t["status"] = "open"; t["drift"].update({"attempts": attempts, "evidence": ev, "hint": hint(d, pol)})
            if attempts >= LIMIT:
                t["zone"] = "owner"; who = t.get("owner") or "owner"
                add_row(t, "hook:route", "escalated to owner after %d closed attempts" % attempts, handoff_to=who); t["agent"] = who
            else:
                t["zone"] = "hub"; add_row(t, "hook:route", "drift reappeared; reopened for harness dispatch", handoff_to="hook:route"); t["agent"] = "hook:route"
            write_json(p, t); routed.append(t); continue
        hid = "hub-" + hashlib.sha256(k.encode()).hexdigest()[:12]
        t = {"id": hid, "status": "open", "zone": "hub", "owner": owner, "agent": "hook:route", "responsible": responsible(d, pol),
             "drift": {"type": d["type"], "key": k, "evidence": ev, "hint": hint(d, pol), "acceptance": ACCEPT, "attempts": 0}, "log": []}
        add_row(t, "hook:route", "routed for harness dispatch")
        write_json(ws / "hub" / (hid + ".json"), t); existing[k] = (ws / "hub" / (hid + ".json"), t); routed.append(t)
    return routed

def settle_hub(ws, D):
    """Close open hub tickets whose drift key is gone (the acceptance rule is 'rerun hook, this key absent')."""
    present_keys = {key_of(d) for d in D}
    closed = []
    for p, t in hub_files(ws):
        if t.get("status") not in ("open", "in_progress"): continue
        k = (t.get("drift") or {}).get("key")
        if not k or k in present_keys: continue
        if log_problem(t): continue
        t["status"] = "done"
        add_row(t, "hook:route", "closed: drift key absent")
        write_json(p, t); closed.append(t)
    return closed

def workspace_blocks(ws, closing=None):
    """Block-tier findings of a full check (after waive). Detect only; does not autofix or write tickets."""
    pol = policy(ws)
    D, packs, reg, idx = detect(ws)
    waive = set(pol.get("waive") or [])
    D = [d for d in D if key_of(d) not in waive]
    tickets(ws, D, packs, reg, closing)
    return [d for d in D if tier(d, pol) == "block"]

def acceptance_of(t):
    acc = (t.get("contract") or {}).get("acceptance")
    return acc if isinstance(acc, dict) and acc.get("required") else None

def exists_in(ws, x):
    """True if x is an existing path inside the workspace."""
    try: (ws / slash(x)).resolve().relative_to(Path(ws).resolve())
    except (ValueError, OSError): return False
    return wsp(ws, x).exists()

def acceptance_check(ws, t, offered):
    """-> (problems, recorded). problems = [(error, fix)]. Evidence declared at open must all exist (no --evidence needed); --evidence adds items and each must exist; if nothing was declared at least one existing path (--evidence or artifacts[].path) is required."""
    acc = acceptance_of(t)
    if not acc: return [], []
    declared = [slash(x) for x in (acc.get("evidence") or []) if isinstance(x, str)]
    arts = [slash(a.get("path") or a.get("pointer")) for a in (t.get("artifacts") or []) if a.get("path") or a.get("pointer")]
    offered = [slash(x) for x in offered]
    probs = []
    miss_d = [x for x in declared if not exists_in(ws, x)]
    miss_o = [x for x in offered if not exists_in(ws, x)]
    stg = stage_ctx(ws, t)
    staged = {S.norm(sp) for st_ in stg for sp, _, _ in S.ev_items(st_) if sp}
    for x in declared + offered:
        sh = S.shape_of(stg, x) if x not in staged else None  # stage evidence is reported by the stage gate
        if sh and exists_in(ws, x):
            ok, why = S.evidence_status(ws, x, sh, exists_in)
            if not ok: probs.append(("acceptance evidence %s does not have the shape the pack declares: %s" % (x, why), "complete %s (python hook show WORKSPACE TICKET lists the required shape)" % x))
    if miss_d: probs.append(("acceptance evidence declared at open is missing in the workspace: %s" % miss_d, "create these files (or correct the paths in the ticket's contract), then rerun close; declared evidence needs no --evidence flag"))
    if miss_o: probs.append(("--evidence path(s) not found inside the workspace: %s" % miss_o, "pass paths of files that exist under the workspace folder"))
    have = [x for x in declared + arts + offered if exists_in(ws, x)]
    uniq = list(dict.fromkeys(have))
    if not declared and not uniq and not miss_o and not staged: probs.append(("this ticket requires acceptance evidence and none was given", "python hook close WORKSPACE TICKET --evidence PATH   (PATH = an existing file in the workspace; or add artifacts[].path)"))
    return probs, uniq

def close_problems(ws, t, tid, offered):
    """Everything that refuses a close to done, all at once: [(error, fix)]."""
    pol = policy(ws); probs = []
    if t.get("drift") and present(ws, t["drift"]["key"]):
        probs.append(("hub acceptance failed: drift key %s is still present" % t["drift"]["key"], (t["drift"].get("hint") or "fix the cause named in the ticket") + "; then rerun: python hook check WORKSPACE"))
    for d in workspace_blocks(ws, tid):
        fix = "set CORE_PATH to the folder that contains the `harness` package, or pass --core PATH" if d["type"] == "core_missing" else (hint(d, pol) or "python hook check WORKSPACE, then fix the [block] items")
        probs.append(("block-tier drift %s on %s%s" % (d["type"], d["target"], (": " + d["detail"]) if d.get("detail") else ""), fix))
    ap, _ = acceptance_check(ws, t, offered); probs += ap
    probs += S.close_stage_problems(ws, t, stage_ctx(ws, t), exists_in)
    for p, what in S.spec_files(S.latest_spec(t)):
        if not exists_in(ws, p): probs.append(("review spec: the reviewer must write %s%s, and it is missing" % (p, (" (" + what + ")") if what else ""), "write %s (python hook show WORKSPACE TICKET lists the review spec)" % p))
    return probs

def find_ticket(ws, tid):
    for folder in ("tickets", "hub"):
        p = ws / folder / (tid + ".json")
        if p.exists(): return p
    for p, t in hub_files(ws):
        if t.get("id") == tid or (t.get("drift") or {}).get("key") == tid: return p
def known_ids(ws): return sorted(p.stem for f in ("tickets", "hub") if (ws / f).exists() for p in (ws / f).glob("*.json") if not p.name.startswith("_"))

def identity(ws):
    try: return read_json(ws / "host-index.json").get("writer_id")
    except Exception: return None

def who(ws, ns, t=None):
    """Caller identity -> (name, explicit). --by, then env LOOM_AGENT; otherwise the ticket's current agent (append/close)
    or the workspace writer_id (open/claim), marked not explicit."""
    if getattr(ns, "by", None): return ns.by, True
    if os.environ.get("LOOM_AGENT"): return os.environ["LOOM_AGENT"], True
    if t is not None and t.get("agent") and not str(t["agent"]).startswith("hook:"): return t["agent"], False
    return identity(ws), False

def known_agents(ws):
    seen = set()
    try:
        idx = read_json(ws / "host-index.json"); seen |= {idx.get("owner"), idx.get("writer_id")} | set(idx.get("agents") or [])
    except Exception: pass
    for folder in ("tickets", "hub"):
        for p in (ws / folder).glob("*.json") if (ws / folder).exists() else []:
            try: t = read_json(p)
            except Exception: continue
            if not isinstance(t, dict): continue
            seen.add(t.get("agent"))
            for e in t.get("log") or []: seen |= {e.get("by"), e.get("handoff_to")}
    return {a for a in seen if isinstance(a, str) and a and not a.startswith("hook:")}

def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1): cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]

def near_agents(name, known):
    """Known agent names within a small edit distance of `name` (a likely typo): distance 1, or 2 for names of 8+ characters."""
    lim = 2 if len(name) >= 8 else 1
    return sorted(a for a in known if a != name and len(name) >= 4 and lev(a.lower(), name.lower()) <= lim)

def register_agent(ws, name):
    """First handoff to a new name: add it to host-index agents. -> (newly_registered, near_known_names)"""
    hp = ws / "host-index.json"; idx = read_json(hp)
    if name in ({idx.get("owner"), idx.get("writer_id")} | set(idx.get("agents") or [])): return False, []
    near = [] if name in known_agents(ws) else near_agents(name, known_agents(ws))
    idx.setdefault("agents", []).append(name); write_json(hp, idx)
    return True, near

def stage_ctx(ws, t):
    if t.get("drift") or not isinstance(t.get("contract"), dict): return []
    return S.stages_of(S.pack_meta(ws, t), t)

# ---- commands ----
def human(ws, D, pol, fixed, waived, hubs, rc, closed=None):
    out = ["check %s: %s (exit %d)" % (ws, {0: "PASS", 2: "BLOCK", 4: "ROUTED"}.get(rc, "?"), rc)]
    hubby = {t["drift"]["key"]: t for t in hubs}
    for d in D:
        tr = tier(d, pol); ln = "  [%s] %s  %s" % (tr, d["type"], d["target"])
        if d.get("detail"): ln += "  - " + d["detail"]
        out.append(ln)
        if hint(d, pol) and tr in ("block", "route"): out.append("      fix: " + hint(d, pol))
        if key_of(d) in hubby: out.append("      hub ticket %s (zone %s, responsible %s)" % (hubby[key_of(d)]["id"], hubby[key_of(d)]["zone"], json.dumps(hubby[key_of(d)].get("responsible"))))
    out += ["  [autofix] applied: %s %s" % (f["type"], f["target"]) for f in fixed]
    out += ["  [closed] %s  %s  (drift key absent)" % (t["id"], t["drift"]["key"]) for t in (closed or [])]
    out += ["  [waived] " + w for w in waived]
    if rc == 4: out.append("next: have your harness dispatch the open hub tickets (python hook status %s); each closes when this check no longer reports its drift." % ws)
    if rc == 2: out.append("next: fix the [block] items above, then rerun: python hook check %s" % ws)
    err("\n".join(out))

def check(ws, ns):
    pol = policy(ws)
    if not (ws / "host-index.json").exists() and not (ws / "packs").exists():
        return fail(3, "no workspace here: %s has no host-index.json or packs/.\nFix: python hook init %s" % (ws, q(ws)))
    D, packs, reg, idx = detect(ws)
    waive = set(pol.get("waive") or []); waived = sorted(key_of(d) for d in D if key_of(d) in waive); D = [d for d in D if key_of(d) not in waive]
    closing = ns.close
    fixed = []
    if not ns.no_fix and any(tier(d, pol) == "autofix" or d["type"] == "dangling_registration" for d in D):
        fixed = apply_fixes(ws, D, packs, idx)
        if fixed:
            D, packs, reg, idx = detect(ws); D = [d for d in D if key_of(d) not in waive]
    T, pkfn = tickets(ws, D, packs, reg, closing)
    routed = []
    closed = []
    if not ns.no_append:
        routed = route_hub(ws, D, pol, idx)
        closed = settle_hub(ws, D)
        for tid, (tp, t) in T.items():
            if t.get("drift") or t.get("zone") == "hub" or not isinstance(t.get("log"), list) or log_problem(t): continue
            ev = [d for d in D if d.get("target") in (t.get("id"), pkfn(t) if t.get("contract") else "") and tier(d, pol) == "block"]
            if ev and (not t["log"] or t["log"][-1].get("evidence") != ev): add_row(t, "hook:drift", "block-level drift detected", evidence=ev); write_json(tp, t)
    if closing and closing in T and not T[closing][1].get("drift"):
        t = T[closing][1]; pool = [d for d in D if d.get("target") in (t.get("id"), pkfn(t) if t.get("contract") else "")]
    else: pool = D
    worst = {tier(d, pol) for d in pool}
    rc = 2 if "block" in worst else 4 if "route" in worst else 0
    print(json.dumps({"ok": rc == 0, "rc": rc, "product": PRODUCT["NAME"], "drift": [{**d, "severity": tier(d, pol)} for d in D], "fixed": fixed, "waived": waived,
                      "hub": [{"id": t["id"], "key": t["drift"]["key"], "zone": t["zone"]} for t in routed],
                      "closed": [{"id": t["id"], "key": t["drift"]["key"]} for t in closed]}, ensure_ascii=True))
    human(ws, D, pol, fixed, waived, routed, rc, closed)
    return rc

def present(ws, key):
    pol = policy(ws); D, _, _, _ = detect(ws); waive = set(pol.get("waive") or [])
    return any(key_of(d) == key and key not in waive for d in D)

def refuse_all(tid, ws, head, probs, rc=2):
    n = len(probs)
    sub = lambda x: cmdsub(x).replace("WORKSPACE", q(ws)).replace("TICKET", tid)
    text = "refused: %s (%d reason%s):\n" % (head, n, "" if n == 1 else "s") + "\n".join("  %d. %s\n     Fix: %s" % (i + 1, e, f) for i, (e, f) in enumerate(probs))
    obj = {"ok": False, "rc": rc, "error": head, "reasons": [{"error": sub(e), "fix": sub(f)} for e, f in probs]}
    obj["fix"] = "; ".join(r["fix"] for r in obj["reasons"])
    print(json.dumps(obj, ensure_ascii=True)); print(sub(text), file=sys.stderr); return rc

def append(ws, ns):
    tid = ns.ticket
    tp = find_ticket(ws, tid)
    if not tp: return fail(3, "no ticket %r. Known: %s\nFix: python hook status %s" % (tid, ", ".join(known_ids(ws)) or "(none)", q(ws)))
    t = read_json(tp); by, explicit = who(ws, ns, t); status, note = ns.status or t["status"], ns.note or ""
    if not by: return fail(3, "who is writing?\nFix: pass --by NAME or set LOOM_AGENT=NAME.")
    if status not in ("open", "in_progress", "done", "cancelled"): return fail(3, "bad status %r.\nFix: use one of: open, in_progress, done, cancelled." % status)
    if by not in (t["agent"], t.get("owner")):
        cur = t["agent"]; take = "python hook claim %s %s --by %s" % (q(ws), tid, by)
        if str(cur).startswith("hook:"):
            return fail(2, "refused: %s is held by the hook, not by %r.\nFix: take it over (logged as a takeover): %s" % (tid, by, take))
        return fail(2, "refused: %r is not the writer of %s (the current writer is %r).\nFix: 1) ask %r to hand it off: python hook append %s %s --by %s --handoff-to %s --note \"handing over\"; 2) if %r is unavailable, take it over (logged as a takeover): %s" % (by, tid, cur, cur, q(ws), tid, cur, by, cur, take))
    lp = log_problem(t)
    if lp and status != "done": return fail(2, "refused: the log of %s is tampered (%s).\nFix: restore the ticket from a copy; never edit log rows or top-level status by hand." % (tid, lp))
    target = getattr(ns, "stage", None); to = ns.handoff_to
    pend, berr = S.parse_binds(getattr(ns, "bind", None), S.stages_of(S.pack_meta(ws, t))) if getattr(ns, "bind", None) else ({}, [])
    if getattr(ns, "bind", None) and not berr and not S.stages_of(S.pack_meta(ws, t)): berr = ["%s has no stages/evidence kinds (its pack declares none)" % tid]
    if berr: return fail(3, "bad --bind: %s.\nFix: use --bind kind=path with a kind the pack declares (python hook show %s %s lists them)." % ("; ".join(berr), q(ws), tid))
    spec = None
    if getattr(ns, "spec", None):
        spec, serr = S.parse_spec(ns.spec, Path.cwd())
        if serr: return fail(3, "bad --spec: %s.\nFix: pass a JSON object (text or file) with keys %s; use \"none\" for a key that does not apply." % ("; ".join(serr), ", ".join(S.REVIEW_KEYS)))
    if pend: t["_pending_bind"] = pend
    stg = stage_ctx(ws, t)
    if target and not stg: return fail(3, "%s has no stages (its pack declares none).\nFix: drop --stage, or use a pack version whose pack.json declares stages (see PACKS.md)." % tid)
    probs = []
    if target: probs += S.move_problems(ws, t, stg, target, exists_in)
    if status not in ("cancelled",): probs += S.role_problems(t, stg, by, target, to, status == "done", explicit)
    if probs and status != "done": return refuse_all(tid, ws, "%s cannot %s" % (tid, "move to stage " + target if target else "take this write"), probs)
    recorded = None
    if status == "done":
        probs += close_problems(ws, t, tid, ns.evidence)
        if probs: return refuse_all(tid, ws, "cannot close %s to done" % tid, probs)
        if acceptance_of(t): recorded = acceptance_check(ws, t, ns.evidence)[1]
    warn, hints = [], []
    t.pop("_pending_bind", None)
    if status == "open" and target: status = "in_progress"
    t["status"] = status
    extra = {}
    if target: extra["stage"] = target
    if to: extra["handoff_to"] = to
    if pend: extra["bind"] = pend
    if spec: extra["spec"] = spec
    newly = False
    if to:
        newly, near = register_agent(ws, to)
        if newly: extra["agent_registered"] = to
        if near: warn.append("%r is new here and looks like %s; if that was a typo, the ticket is now held by a name nobody uses: ask %r to hand it back, or take it over: python hook claim %s %s --by <right name>" % (to, " / ".join(repr(x) for x in near), to, q(ws), tid))
    rv_now = [x for x in stg if x.get("role") == "reviewer"]
    if to and rv_now and S.role_of(stg, target or S.current_stage(t, stg)) == "reviewer":
        miss = S.spec_missing(spec or S.latest_spec(t))
        if miss: hints.append("review spec incomplete (missing or empty: %s). The reviewer then has to guess these; hand it over with the spec: python hook append %s %s --stage <review stage> --handoff-to %s --spec FILE|JSON (keys: %s; write \"none\" for one that does not apply). If it is already handed over, the reviewer hands it back first (append --stage <earlier stage> --handoff-to <you>)." % (", ".join(miss), q(ws), tid, to, ", ".join(S.REVIEW_KEYS)))
    if not explicit: extra["by_default"] = True
    if recorded is not None: extra["evidence"] = recorded
    add_row(t, by, note, **extra)
    if to: t["agent"] = to
    out = {"ok": True, "id": tid, "status": status, "agent": t["agent"]}
    if stg: out["stage"] = S.current_stage(t, stg)
    if recorded is not None: out["evidence"] = recorded
    if warn: out["warnings"] = warn
    if hints: out["hints"] = hints
    if newly: out["agent_registered"] = to
    write_json(tp, t); print(json.dumps(out))
    msg = "%s -> %s%s (agent %s)" % (tid, status, (" at stage " + out["stage"]) if stg else "", t["agent"])
    if not explicit: msg += "\nnote: written as %r (no --by and no LOOM_AGENT; assumed the ticket's agent). Set LOOM_AGENT=<you> so the writer check means something." % by
    for w in warn: msg += "\nwarning: " + w
    for x in hints: msg += "\nhint: " + x
    if newly: msg += "\nregistered agent %r in host-index.json (logged on this row)" % to
    if to: msg += "\nnext for %s: python hook show %s %s" % (to, q(ws), tid)
    err(msg); return 0

SPEC = {  # command: (positionals, [(flag, kind)])  kind: bool | multi | value
    "init": (["ws"], [("--owner", "v"), ("--agent", "v")]),
    "install": (["ws", "pack"], []),
    "open": (["ws"], [("--by", "v"), ("--capability", "v"), ("--pack", "v"), ("--version", "v"), ("--agent", "v"), ("--id", "v"), ("--acceptance", "bool"), ("--evidence", "multi"), ("--bind", "multi")]),
    "check": (["ws"], [("--close", "v"), ("--no-fix", "bool"), ("--no-append", "bool")]),
    "claim": (["ws", "ticket"], [("--by", "v")]),
    "close": (["ws", "ticket"], [("--by", "v"), ("--note", "v"), ("--evidence", "multi")]),
    "append": (["ws", "ticket"], [("--by", "v"), ("--status", "v"), ("--note", "v"), ("--handoff-to", "v"), ("--stage", "v"), ("--evidence", "multi"), ("--bind", "multi"), ("--spec", "v")]),
    "status": (["ws"], []),
    "show": (["ws", "ticket"], []),
}
class _Parser(argparse.ArgumentParser):
    def error(self, message): raise ValueError(message)

def parse(cmd, a):
    pos, opts = SPEC[cmd]
    p = _Parser(prog="hook " + cmd, add_help=False, allow_abbrev=False)
    for n in pos: p.add_argument(n)
    for flag, kind in opts:
        if kind == "bool": p.add_argument(flag, action="store_true")
        elif kind == "multi": p.add_argument(flag, action="append", default=[])
        else: p.add_argument(flag)
    return p.parse_known_args(a)

def main(argv):
    global VIA
    try:
        argv = list(argv)
        if "--subprocess" in argv: VIA = "subprocess"; argv.remove("--subprocess")
        if "--core" in argv:
            i = argv.index("--core")
            if i + 1 >= len(argv): return fail(3, "--core needs a folder.\nFix: --core /path/that/contains/harness")
            set_core(argv[i + 1]); del argv[i:i + 2]
        elif os.environ.get("CORE_PATH"): set_core(os.environ["CORE_PATH"])
        cmd = argv[0] if argv else None
        if cmd not in SPEC:
            import workspace
            return fail(3, ("unknown command %r.\n" % cmd if cmd else "no command given.\n") + "Fix: use one of: " + ", ".join(SPEC) + "\n\n" + workspace.HELP)
        try: ns, extra = parse(cmd, argv[1:])
        except ValueError as x:
            return fail(3, "python hook %s: %s.\nFix: run `python hook` with no arguments for the usage of every command." % (cmd, x))
        if extra:
            if cmd == "close" and any(e.startswith("--status") for e in extra):
                return fail(3, "close has no --status option (close always means done).\nFix: to abandon a ticket use: python hook append WORKSPACE TICKET --status cancelled --note \"why\"")
            return fail(3, "unknown option(s) %s for `%s`.\nFix: run `python hook` with no arguments for the options of every command." % (" ".join(extra), cmd))
        ws = Path(ns.ws).resolve()
        if cmd == "check": return check(ws, ns)
        if cmd in ("append",): return append(ws, ns)
        import workspace
        if cmd == "close":
            ns.status, ns.handoff_to = "done", None; ns.note = ns.note or "closed"
            return append(ws, ns)
        return getattr(workspace, {"open": "open_ticket"}.get(cmd, cmd))(sys.modules[__name__], ws, ns)
    except Exception as x:
        return fail(3, "tool error: %r\nFix: run `python hook check WORKSPACE` and fix reported problems; if a JSON file is corrupt, restore it from a copy." % x)

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
