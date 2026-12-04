#!/usr/bin/env python3
"""Drift hook: stdlib only, one-shot, no daemon, never dispatches workers.
Core is imported in-process when possible; a subprocess is the fallback.
  check  WS [--close TICKET] [--no-append] [--no-fix] [--core PATH] [--subprocess]
  append WS TICKET [--by X] [--status S] [--note TEXT] [--handoff-to Y] [--evidence PATH]
helpers (hook/workspace.py): init | install | open | claim | close | status   (run with no args for usage)
exit: 0 pass | 2 block / refused | 3 usage or tool error | 4 routed to hub/.
stdout = JSON, stderr = human-readable summary. Core: installed `harness`, or CORE_PATH / --core."""
import sys
sys.dont_write_bytecode = True
import json, os, re, ast, hashlib, contextlib, io, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCT = json.loads((ROOT / "product.json").read_text(encoding="utf-8"))
BLOCK = {"domain_invalid", "stale_or_dead_ref", "dangling_edge", "misrouted_path", "ticket_unknown_contract", "ticket_schema",
         "pack_schema", "registry_schema", "unreadable_json", "log_tampered", "single_writer_violation", "close_with_open_drift", "core_missing"}
INFO = {"pack_recommended", "core_too_old"}
FAN, LIMIT, ACCEPT, JOURNAL = 3, 2, "rerun hook, this drift key absent", "_autofix.json"
VIA = "auto"
USAGE = __doc__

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
    try:
        from harness._version import __version__ as cv
    except ImportError:
        cv = None; add("core_missing", "harness", "none", "human", "Core package `harness` not found")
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
        if not chain_ok(t.get("log") or []): add("log_tampered", "hash chain broken")
        w = writer_problem(t)
        if w: add("single_writer_violation", w)
        if t.get("drift") or "contract" not in t: continue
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
        if not chain_ok(t.get("log") or []): continue
        t["status"] = "done"
        add_row(t, "hook:route", "closed: drift key absent")
        write_json(p, t); closed.append(t)
    return closed

def flags(a, k):
    """All values of a repeated flag, e.g. --evidence PATH."""
    out, i = [], 0
    while i < len(a):
        if a[i] == k and i + 1 < len(a): out.append(a[i + 1]); i += 2
        else: i += 1
    return out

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

def acceptance_paths(ws, t, offered):
    """Return (ok, found, missing) for a required-acceptance ticket. declared evidence paths must all exist; otherwise at least one existing artifact or --evidence path."""
    acc = acceptance_of(t) or {}
    declared = [slash(x) for x in (acc.get("evidence") or []) if isinstance(x, str)]
    arts = [slash(a.get("path") or a.get("pointer")) for a in (t.get("artifacts") or []) if a.get("path") or a.get("pointer")]
    offered = [slash(x) for x in offered]
    found = [x for x in declared + arts + offered if x and wsp(ws, x).exists()]
    # unique, stable
    seen, uniq = set(), []
    for x in found:
        if x not in seen: seen.add(x); uniq.append(x)
    if declared:
        missing = [x for x in declared if not wsp(ws, x).exists()]
        return (not missing, uniq, missing)
    return (bool(uniq), uniq, [])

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
    print("\n".join(out), file=sys.stderr)

def check(ws, a):
    pol = policy(ws)
    if not (ws / "host-index.json").exists() and not (ws / "packs").exists():
        print("no workspace here: %s has no host-index.json or packs/.\nFix: python hook init %s" % (ws, ws), file=sys.stderr); return 3
    D, packs, reg, idx = detect(ws)
    waive = set(pol.get("waive") or []); waived = sorted(key_of(d) for d in D if key_of(d) in waive); D = [d for d in D if key_of(d) not in waive]
    closing = a[a.index("--close") + 1] if "--close" in a else None
    fixed = []
    if "--no-fix" not in a and any(tier(d, pol) == "autofix" or d["type"] == "dangling_registration" for d in D):
        fixed = apply_fixes(ws, D, packs, idx)
        if fixed:
            D, packs, reg, idx = detect(ws); D = [d for d in D if key_of(d) not in waive]
    T, pkfn = tickets(ws, D, packs, reg, closing)
    routed = []
    closed = []
    if "--no-append" not in a:
        routed = route_hub(ws, D, pol, idx)
        closed = settle_hub(ws, D)
        for tid, (tp, t) in T.items():
            if t.get("drift") or t.get("zone") == "hub" or not isinstance(t.get("log"), list) or not chain_ok(t["log"]): continue
            ev = [d for d in D if d.get("target") in (t.get("id"), pkfn(t) if t.get("contract") else "") and tier(d, pol) == "block"]
            if ev and (not t["log"] or t["log"][-1].get("evidence") != ev): add_row(t, "hook:drift", "block-level drift detected", evidence=ev); write_json(tp, t)
    if closing and closing in T and not T[closing][1].get("drift"):
        t = T[closing][1]; pool = [d for d in D if d.get("target") in (t.get("id"), pkfn(t) if t.get("contract") else "")]
    else: pool = D
    worst = {tier(d, pol) for d in pool}
    rc = 2 if "block" in worst else 4 if "route" in worst else 0
    print(json.dumps({"product": PRODUCT["NAME"], "drift": [{**d, "severity": tier(d, pol)} for d in D], "fixed": fixed, "waived": waived,
                      "hub": [{"id": t["id"], "key": t["drift"]["key"], "zone": t["zone"]} for t in routed],
                      "closed": [{"id": t["id"], "key": t["drift"]["key"]} for t in closed]}, ensure_ascii=True))
    human(ws, D, pol, fixed, waived, routed, rc, closed)
    return rc

def present(ws, key):
    pol = policy(ws); D, _, _, _ = detect(ws); waive = set(pol.get("waive") or [])
    return any(key_of(d) == key and key not in waive for d in D)

def append(ws, a):
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    tid = a[0] if a and not a[0].startswith("--") else None
    if not tid: print("usage: python hook append WORKSPACE TICKET [--by X] [--status S] [--note T] [--handoff-to Y] [--evidence PATH]", file=sys.stderr); return 3
    tp = find_ticket(ws, tid)
    if not tp: print("no ticket %r. Known: %s\nFix: python hook status %s" % (tid, ", ".join(known_ids(ws)) or "(none)", ws), file=sys.stderr); return 3
    t = read_json(tp); by = opt("--by") or identity(ws); status, note = opt("--status") or t["status"], opt("--note") or ""
    if not by: print("who is writing? Fix: pass --by NAME (or run init so host-index.json has writer_id).", file=sys.stderr); return 3
    if status not in ("open", "in_progress", "done", "cancelled"): print("bad status %r. Use one of: open, in_progress, done, cancelled." % status, file=sys.stderr); return 3
    if by not in (t["agent"], t.get("owner")):
        if str(t["agent"]).startswith("hook:"):
            print("refused: %s is held by the hook; claim it first.\nFix: python hook claim %s %s --by %s" % (tid, ws, tid, by), file=sys.stderr); return 2
        print("refused: %r is not the writer of %s (agent is %r).\nFix: have %r append, or take it over: python hook claim %s %s --by %s" % (by, tid, t["agent"], t["agent"], ws, tid, by), file=sys.stderr); return 2
    if not chain_ok(t.get("log") or []): print("refused: the log hash chain of %s is broken.\nFix: restore the ticket from a copy; never edit log rows." % tid, file=sys.stderr); return 2
    if status == "done":
        if t.get("drift") and present(ws, t["drift"]["key"]):
            print("refused: acceptance failed, drift key %s is still present.\nFix: %s\nThen rerun: python hook check %s" % (t["drift"]["key"], t["drift"].get("hint") or "see the ticket evidence", ws), file=sys.stderr); return 2
        bl = workspace_blocks(ws, tid)
        if bl:
            kinds = [d["type"] for d in bl]
            hint = "python hook check %s" % ws
            if any(d["type"] == "core_missing" for d in bl):
                hint = "set CORE_PATH to the folder that contains the `harness` package, or pass --core PATH, then: python hook check %s" % ws
            print("refused: close to done is blocked while check would exit 2 (%s).\nFix: %s" % (kinds, hint), file=sys.stderr); return 2
        if acceptance_of(t):
            ok_acc, found, missing = acceptance_paths(ws, t, flags(a, "--evidence"))
            if not ok_acc:
                need = ("these evidence paths must exist in the workspace: %s" % missing) if missing else "pass --evidence PATH (a file in the workspace) or add an artifacts[].path that exists"
                print("refused: this ticket requires acceptance evidence; %s.\nFix: python hook close %s %s --evidence PATH" % (need, ws, tid), file=sys.stderr); return 2
    t["status"] = status; to = opt("--handoff-to")
    extra = {}
    if to: extra["handoff_to"] = to
    if status == "done" and acceptance_of(t):
        _, found, _ = acceptance_paths(ws, t, flags(a, "--evidence")); extra["evidence"] = found
    add_row(t, by, note, **extra)
    if to: t["agent"] = to
    out = {"id": tid, "status": status, "agent": t["agent"]}
    if extra.get("evidence") is not None: out["evidence"] = extra["evidence"]
    write_json(tp, t); print(json.dumps(out)); print("%s -> %s (agent %s)" % (tid, status, t["agent"]), file=sys.stderr); return 0

def main(argv):
    global VIA
    try:
        argv = list(argv)
        if "--subprocess" in argv: VIA = "subprocess"; argv.remove("--subprocess")
        if "--core" in argv:
            i = argv.index("--core"); set_core(argv[i + 1]); del argv[i:i + 2]
        elif os.environ.get("CORE_PATH"): set_core(os.environ["CORE_PATH"])
        if len(argv) >= 2 and argv[0] == "check": return check(Path(argv[1]).resolve(), argv[2:])
        if len(argv) >= 2 and argv[0] == "append": return append(Path(argv[1]).resolve(), argv[2:])
        if argv and argv[0] in ("init", "install", "open", "claim", "close", "status"):
            import workspace; return workspace.run(sys.modules[__name__], argv)
    except Exception as x:
        print("tool error: %r" % x, file=sys.stderr); return 3
    print(USAGE, file=sys.stderr); return 3

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
