"""Tiny helpers on the same CLI: init | install | open | claim | close | status. stdlib only; writes only inside the workspace."""
import sys
sys.dont_write_bytecode = True
import json, shutil
from pathlib import Path

HELP = """usage: python hook <command> WORKSPACE [options]
  init    WS [--owner NAME] [--agent NAME]        create an empty workspace (host-index.json, packs/, tickets/, hub/)
  install WS PACK_FOLDER                          copy the pack to packs/<id>/<version>/ and register its capabilities
  open    WS --capability ID [--pack ID] [--version V] [--agent NAME] [--id T] [--acceptance] [--evidence PATH]   open a worker ticket
  check   WS [--close T] [--no-fix] [--no-append] run the drift hook (0 pass, 2 block, 4 routed to hub/, 3 error)
  claim   WS TICKET [--by NAME]                   take over a ticket (hub tickets are claimed this way)
  close   WS TICKET [--by NAME] [--note TEXT] [--evidence PATH]   close a ticket (done is refused while check would block, or when required evidence is missing)
  append  WS TICKET [--by X] [--status S] [--note T] [--handoff-to Y] [--evidence PATH]
  status  WS [--json]                             packs, tickets, hub tickets, next step
Options anywhere: --core PATH (folder containing `harness`; or env CORE_PATH), --subprocess."""

def opt(a, k, d=None): return a[a.index(k) + 1] if k in a and a.index(k) + 1 < len(a) else d
def say(msg): print(msg, file=sys.stderr)
def need_ws(H, a):
    if len(a) < 2 or a[1].startswith("--"): say(HELP); return None
    return Path(a[1]).resolve()

def run(H, a):
    cmd = a[0]
    if cmd == "init": return init(H, a)
    ws = need_ws(H, a)
    if ws is None: return 3
    return {"install": install, "open": open_ticket, "claim": claim, "close": close, "status": status}[cmd](H, ws, a[2:])

def init(H, a):
    ws = need_ws(H, a)
    if ws is None: return 3
    hi = ws / "host-index.json"
    if hi.exists(): say("already initialised: %s" % hi); print(json.dumps({"ok": True, "created": False})); return 0
    for d in ("packs", "tickets", "hub"): (ws / d).mkdir(parents=True, exist_ok=True)
    H.write_json(hi, {"owner": opt(a, "--owner", "owner"), "writer_id": opt(a, "--agent", "agent"), "capabilities": {}})
    say("initialised %s\nnext: python hook install %s <pack folder>" % (ws, ws)); print(json.dumps({"ok": True, "created": True})); return 0

def pack_caps(H, src, meta):
    """-> (kind, [capability ids]) for a pack folder."""
    d = src / "domain"
    if H.is_core(d):
        rc, c, err = H.core("catalog", str(d))
        if rc != 0 or not c: raise SystemExit("cannot read the Core catalog of %s (%s).\nFix: set CORE_PATH to the folder that contains the `harness` package, or pass --core PATH, then rerun install." % (d, err))
        return "core", [x["capability_id"] for x in c["capabilities"]]
    cf = src / H.slash(meta.get("capability") or "capability.json"); cid = meta["packId"]
    if cf.is_file():
        try: cid = json.loads(cf.read_bytes().decode("utf-8-sig")).get("id") or cid
        except ValueError: pass
    return "method", [cid]

def install(H, ws, a):
    if not a or a[0].startswith("--"): say("usage: python hook install WORKSPACE PACK_FOLDER"); return 3
    src = Path(a[0]).resolve(); hi = ws / "host-index.json"
    if not hi.exists(): say("%s is not a workspace.\nFix: python hook init %s" % (ws, ws)); return 3
    if not (src / "pack.json").exists(): say("%s has no pack.json.\nFix: the pack folder must contain pack.json with packId and version." % src); return 3
    try: meta = json.loads((src / "pack.json").read_bytes().decode("utf-8-sig"))
    except ValueError as x: say("pack.json is not valid JSON (%s)." % x); return 3
    miss = [k for k in ("packId", "version") if not isinstance(meta.get(k), str)]
    if miss: say("pack.json is missing %s.\nFix: add them in the pack (packs are never edited by install; make a wrapper pack folder if the source is read-only)." % miss); return 3
    dest = ws / "packs" / meta["packId"] / meta["version"]
    if dest.exists(): say("already installed: %s\nFix: versions coexist; ship a new version folder instead of overwriting." % dest.relative_to(ws)); return 3
    try: kind, ids = pack_caps(H, src, meta)
    except SystemExit as x: say(str(x)); return 3
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", ".git", "node_modules"))
    idx = H.read_json(hi); caps = idx.setdefault("capabilities", {}); dom = ("packs/%s/%s/domain" if kind == "core" else "packs/%s/%s") % (meta["packId"], meta["version"]); added = []
    for cid in ids:
        key = cid if cid not in caps else "%s@%s" % (cid, meta["version"])
        caps[key] = {"domain": dom, "capability_id": cid, **({"kind": "method"} if kind == "method" else {})}; added.append(key)
    H.write_json(hi, idx)
    try:
        from harness._version import __version__ as cv
    except ImportError:
        cv = None
    note = ""
    if cv and not H.in_range(cv, H.PRODUCT["core"]["range"]):
        note = "\nnote: Core %s is outside the supported range %s; python hook check will route this." % (cv, H.PRODUCT["core"]["range"])
    say("installed %s %s (%s pack) -> %s\nregistered: %s%s\nnext: python hook open %s --capability %s" % (meta["packId"], meta["version"], kind, dest.relative_to(ws), ", ".join(added) or "(no capabilities found)", note, ws, ids[0] if ids else "ID"))
    print(json.dumps({"packId": meta["packId"], "version": meta["version"], "kind": kind, "registered": added})); return 0

def open_ticket(H, ws, a):
    cid = opt(a, "--capability")
    if not cid: say("usage: python hook open WORKSPACE --capability ID [--pack ID] [--version V] [--agent NAME] [--id T] [--acceptance] [--evidence PATH]"); return 3
    idx = H.read_json(ws / "host-index.json") if (ws / "host-index.json").exists() else {}
    hits = []
    for k, e in (idx.get("capabilities") or {}).items():
        parts = H.slash(e.get("domain", "")).split("/")
        if e.get("capability_id") == cid and parts[:1] == ["packs"] and len(parts) >= 3: hits.append((parts[1], parts[2]))
    pid, ver = opt(a, "--pack"), opt(a, "--version")
    hits = [h for h in hits if (not pid or h[0] == pid) and (not ver or h[1] == ver)]
    if not hits:
        regd = ", ".join(sorted({e.get("capability_id", "?") for e in (idx.get("capabilities") or {}).values()})) or "none"
        say("capability %r is not registered%s.\nFix: python hook install %s <pack folder>   (registered: %s)" % (cid, " for that pack/version" if pid or ver else "", ws, regd)); return 3
    pid, ver = sorted(hits, key=lambda h: H.vkey(h[1]))[-1]
    tid = opt(a, "--id") or "t-%04d" % (1 + max([int(p.stem[2:]) for p in (ws / "tickets").glob("t-*.json") if p.stem[2:].isdigit()] or [0]))
    if (ws / "tickets" / (tid + ".json")).exists(): say("ticket %s exists.\nFix: choose another --id, or continue it with append." % tid); return 3
    contract = {"packId": pid, "version": ver, "capability_id": cid}
    if "--acceptance" in a:
        acc = {"required": True}
        ev = H.flags(a, "--evidence")
        if ev: acc["evidence"] = ev
        contract["acceptance"] = acc
    t = {"id": tid, "status": "open", "zone": "worker", "owner": idx.get("owner", "owner"), "agent": opt(a, "--agent") or idx.get("writer_id", "agent"),
         "contract": contract, "artifacts": [], "log": []}
    H.add_row(t, t["owner"], "opened against %s %s" % (pid, ver)); H.write_json(ws / "tickets" / (tid + ".json"), t)
    say("opened %s (agent %s) on %s %s %s\nnext: do the work, then: python hook check %s && python hook close %s %s" % (tid, t["agent"], pid, ver, cid, ws, ws, tid))
    print(json.dumps({"id": tid, "agent": t["agent"], "contract": t["contract"]})); return 0

def claim(H, ws, a):
    if not a or a[0].startswith("--"): say("usage: python hook claim WORKSPACE TICKET [--by NAME]"); return 3
    tid, by = a[0], opt(a, "--by") or H.identity(ws); tp = H.find_ticket(ws, tid)
    if not tp: say("no ticket %r. Known: %s\nFix: python hook status %s" % (tid, ", ".join(H.known_ids(ws)) or "(none)", ws)); return 3
    t = H.read_json(tp)
    if not by: say("who is claiming? Fix: pass --by NAME."); return 3
    if t["status"] in ("done", "cancelled"): say("%s is %s; nothing to claim." % (tid, t["status"])); return 2
    if t["agent"] == by: say("%s is already yours." % tid); print(json.dumps({"id": tid, "agent": by})); return 0
    if (t.get("zone") == "owner"): say("%s was escalated to the owner (a person); do not claim it from a harness.\nFix: the owner takes it: python hook claim %s %s --by %s" % (tid, ws, tid, t["owner"])); return 2
    if not H.chain_ok(t.get("log") or []): say("refused: the log hash chain of %s is broken." % tid); return 2
    prev = t["agent"]; t["status"] = "in_progress"
    H.add_row(t, prev, "claimed by %s" % by, handoff_to=by); t["agent"] = by; H.write_json(tp, t)
    hint = (t.get("drift") or {}).get("hint")
    say("%s is now yours (was %s).%s\nwhen done: python hook close %s %s" % (tid, prev, ("\nwhat to fix: " + hint) if hint else "", ws, tid)); print(json.dumps({"id": tid, "agent": by})); return 0

def close(H, ws, a):
    if not a or a[0].startswith("--"): say("usage: python hook close WORKSPACE TICKET [--by NAME] [--note TEXT] [--evidence PATH]"); return 3
    extra = []
    if opt(a, "--by"): extra += ["--by", opt(a, "--by")]
    for ev in H.flags(a, "--evidence"): extra += ["--evidence", ev]
    return H.append(ws, [a[0], "--status", "done", "--note", opt(a, "--note", "closed")] + extra)

def status(H, ws, a):
    if not (ws / "host-index.json").exists(): say("%s is not a workspace.\nFix: python hook init %s" % (ws, ws)); return 3
    idx = H.read_json(ws / "host-index.json"); info = {"workspace": str(ws), "owner": idx.get("owner"), "agent": idx.get("writer_id"), "registered": [], "tickets": [], "hub": [], "autofix_rows": 0}
    for k, e in (idx.get("capabilities") or {}).items(): info["registered"].append({"key": k, "capability_id": e.get("capability_id"), "domain": e.get("domain"), "kind": e.get("kind", "core")})
    for folder, dst in (("tickets", "tickets"), ("hub", "hub")):
        for p in sorted((ws / folder).glob("*.json")) if (ws / folder).exists() else []:
            if p.name.startswith("_"): continue
            try: t = H.read_json(p)
            except ValueError: info[dst].append({"id": p.stem, "status": "UNREADABLE"}); continue
            info[dst].append({"id": t.get("id"), "status": t.get("status"), "zone": t.get("zone"), "agent": t.get("agent"), "drift": (t.get("drift") or {}).get("type"), "target": ((t.get("drift") or {}).get("evidence") or {}).get("target"),
                              "responsible": t.get("responsible"), "hint": (t.get("drift") or {}).get("hint")})
    jp = ws / "hub" / H.JOURNAL; info["autofix_rows"] = len(json.loads(jp.read_text("utf-8")).get("log", [])) if jp.exists() else 0
    if "--json" in a: print(json.dumps(info, ensure_ascii=False)); return 0
    L = ["workspace %s   owner=%s  agent=%s" % (ws, info["owner"], info["agent"]), "registered (%d):" % len(info["registered"])]
    L += ["  %-34s %-6s %s" % (r["capability_id"], r["kind"], r["domain"]) for r in info["registered"]] or ["  (none)  -> python hook install %s <pack folder>" % ws]
    L.append("worker tickets (%d):" % len(info["tickets"])); L += ["  %-10s %-12s agent=%s" % (t["id"], t["status"], t.get("agent")) for t in info["tickets"]]
    op = [t for t in info["hub"] if t.get("status") in ("open", "in_progress")]
    L.append("hub tickets: %d open, %d total" % (len(op), len(info["hub"])))
    ready = set()
    try:
        D, _, _, _ = H.detect(ws)
        present_keys = {H.key_of(d) for d in D}
        for t in op:
            p = H.find_ticket(ws, t["id"])
            if not p: continue
            k = (H.read_json(p).get("drift") or {}).get("key")
            if k and k not in present_keys: ready.add(t["id"])
    except Exception:
        present_keys = set()
    for t in op:
        L += ["  %s  zone=%s agent=%s  %s %s" % (t["id"], t["zone"], t["agent"], t["drift"], t["target"]), "      responsible %s" % json.dumps(t["responsible"])]
        if t["id"] in ready:
            L.append("      ready to close (drift key gone): python hook close %s %s" % (ws, t["id"]))
        else:
            L += ["      to do: %s" % (t.get("hint") or "see ticket"), "      claim: python hook claim %s %s   then fix, then: python hook close %s %s" % (ws, t["id"], ws, t["id"])]
    L.append("autofix journal rows: %d" % info["autofix_rows"]); L.append("next: python hook check %s" % ws)
    print("\n".join(L)); return 0
