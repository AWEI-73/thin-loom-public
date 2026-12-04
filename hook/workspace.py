"""Tiny helpers on the same CLI: init | install | open | claim | close | status. stdlib only; writes only inside the workspace.
Every function takes the parsed options (argparse namespace) and returns an exit code; errors go through H.fail (JSON on stdout, text + Fix: on stderr)."""
import sys
sys.dont_write_bytecode = True
import json, shutil
from pathlib import Path

HELP = """usage: python hook <command> WORKSPACE [options]
  init    WS [--owner NAME] [--agent NAME]        create an empty workspace (host-index.json, packs/, tickets/, hub/)
  install WS PACK_FOLDER                          copy the pack to packs/<id>/<version>/ and register it (Core pack, or method-only pack)
  open    WS --capability ID [--pack ID] [--version V] [--by NAME] [--agent NAME] [--id T] [--bind KIND=PATH ...] [--acceptance [--evidence PATH ...]]   open a worker ticket
  check   WS [--close T] [--no-fix] [--no-append] run the drift hook (0 pass, 2 block, 4 routed to hub/, 3 error)
  claim   WS TICKET [--by NAME]                   explicit takeover when the current writer is unavailable (logged); owner-only on zone=owner tickets
  close   WS TICKET [--by NAME] [--note TEXT] [--evidence PATH ...]   close to done (refused while check would block, or required evidence is missing)
  append  WS TICKET [--by X] [--status S] [--stage ID] [--note T] [--handoff-to Y] [--bind KIND=PATH ...] [--spec FILE|JSON] [--evidence PATH ...]   continue, move stage, hand off (with the review spec), rebind evidence, or cancel (--status cancelled)
  show    WS TICKET                               everything the current holder needs: contract, stage, latest instructions, evidence status, method section
  status  WS                                      packs, tickets (stage, latest note), hub tickets, next step
Identity: --by, else env LOOM_AGENT, else the ticket's current agent (append/close) or host-index writer_id (open/claim).
Options anywhere: --core PATH (folder containing `harness`; or env CORE_PATH), --subprocess.
Every command prints one JSON object on stdout and a human summary on stderr; errors are {"ok": false, "rc", "error", "fix"}."""

def say(msg): print(msg, file=sys.stderr)

def init(H, ws, ns):
    hi = ws / "host-index.json"
    if hi.exists():
        idx = H.read_json(hi); added = False
        if ns.agent and ns.agent not in (idx.get("agents") or []) and ns.agent != idx.get("writer_id"):
            idx.setdefault("agents", []).append(ns.agent); H.write_json(hi, idx); added = True
        say("already initialised: %s%s" % (hi, ("\nadded agent %s to host-index.json agents" % ns.agent) if added else ""))
        print(json.dumps({"ok": True, "created": False, "agent_added": ns.agent if added else None})); return 0
    for d in ("packs", "tickets", "hub"): (ws / d).mkdir(parents=True, exist_ok=True)
    H.write_json(hi, {"owner": ns.owner or "owner", "writer_id": ns.agent or "agent", "capabilities": {}})
    H.err("initialised %s\nnext: python hook install %s <pack folder>" % (ws, H.q(ws))); print(json.dumps({"ok": True, "created": True})); return 0

def pack_caps(H, src, meta):
    """-> (kind, [capability ids]) for a pack folder."""
    d = src / "domain"
    if H.is_core(d):
        rc, c, err = H.core("catalog", str(d))
        if rc != 0 or not c:
            raise ValueError("cannot read the Core catalog of %s (%s).\nFix: set CORE_PATH to the folder that contains the `harness` package, or pass --core PATH, then rerun install. (Packs without a domain/ folder install without Core.)" % (d, err))
        return "core", [x["capability_id"] for x in c["capabilities"]]
    cf = src / H.slash(meta.get("capability") or "capability.json"); cid = meta["packId"]
    if cf.is_file():
        try: cid = json.loads(cf.read_bytes().decode("utf-8-sig")).get("id") or cid
        except ValueError: pass
    return "method", [cid]

def install(H, ws, ns):
    src = Path(ns.pack).resolve(); hi = ws / "host-index.json"
    if not hi.exists(): return H.fail(3, "%s is not a workspace.\nFix: python hook init %s" % (ws, H.q(ws)))
    if not src.exists(): return H.fail(3, "pack folder %s does not exist.\nFix: pass the path of a folder that contains pack.json." % src)
    if not src.is_dir(): return H.fail(3, "%s is a file, not a pack folder.\nFix: pass the folder that contains pack.json." % src)
    if not (src / "pack.json").exists(): return H.fail(3, "pack folder %s exists but has no pack.json.\nFix: add a pack.json with packId and version (see README), or point at the right folder." % src)
    try: meta = json.loads((src / "pack.json").read_bytes().decode("utf-8-sig"))
    except ValueError as x: return H.fail(3, "pack.json in %s is not valid JSON (%s).\nFix: correct the JSON syntax (no trailing commas, double quotes, UTF-8) and rerun install." % (src, x))
    if not isinstance(meta, dict): return H.fail(3, "pack.json in %s must be a JSON object.\nFix: wrap the fields in { } with packId and version." % src)
    miss = [k for k in ("packId", "version") if not isinstance(meta.get(k), str)]
    if miss: return H.fail(3, "pack.json is missing %s.\nFix: add them in the pack (install never edits a pack; make a wrapper folder if the source is read-only)." % miss)
    dest = ws / "packs" / meta["packId"] / meta["version"]
    if dest.exists(): return H.fail(3, "already installed: %s\nFix: versions coexist; ship a new version folder instead of overwriting." % dest.relative_to(ws))
    try: kind, ids = pack_caps(H, src, meta)
    except ValueError as x: return H.fail(3, str(x))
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
    H.err("installed %s %s (%s pack) -> %s\nregistered: %s%s\nnext: python hook open %s --capability %s" % (meta["packId"], meta["version"], kind, dest.relative_to(ws), ", ".join(added) or "(no capabilities found)", note, H.q(ws), ids[0] if ids else "ID"))
    print(json.dumps({"ok": True, "packId": meta["packId"], "version": meta["version"], "kind": kind, "registered": added})); return 0

def open_ticket(H, ws, ns):
    cid = ns.capability
    if not cid: return H.fail(3, "open needs --capability ID.\nFix: python hook open %s --capability <id>   (registered ids: python hook status %s)" % (H.q(ws), H.q(ws)))
    if ns.evidence and not ns.acceptance: return H.fail(3, "--evidence at open only makes sense with --acceptance.\nFix: add --acceptance, or drop --evidence (evidence can also be passed at close).")
    idx = H.read_json(ws / "host-index.json") if (ws / "host-index.json").exists() else {}
    hits = []
    for k, e in (idx.get("capabilities") or {}).items():
        parts = H.slash(e.get("domain", "")).split("/")
        if e.get("capability_id") == cid and parts[:1] == ["packs"] and len(parts) >= 3: hits.append((parts[1], parts[2]))
    pid, ver = ns.pack, ns.version
    hits = [h for h in hits if (not pid or h[0] == pid) and (not ver or h[1] == ver)]
    if not hits:
        regd = ", ".join(sorted({e.get("capability_id", "?") for e in (idx.get("capabilities") or {}).values()})) or "none"
        return H.fail(3, "capability %r is not registered%s.\nFix: python hook install %s <pack folder>   (registered: %s)" % (cid, " for that pack/version" if pid or ver else "", H.q(ws), regd))
    pid, ver = sorted(hits, key=lambda h: H.vkey(h[1]))[-1]
    tid = ns.id or "t-%04d" % (1 + max([int(p.stem[2:]) for p in (ws / "tickets").glob("t-*.json") if p.stem[2:].isdigit()] or [0]))
    if (ws / "tickets" / (tid + ".json")).exists(): return H.fail(3, "ticket %s exists.\nFix: choose another --id, or continue it with append." % tid)
    contract = {"packId": pid, "version": ver, "capability_id": cid}
    if ns.acceptance:
        acc = {"required": True}
        if ns.evidence: acc["evidence"] = list(ns.evidence)
        contract["acceptance"] = acc
    opener, _ = H.who(ws, ns); opener = opener or idx.get("owner", "owner")
    t = {"id": tid, "status": "open", "zone": "worker", "owner": idx.get("owner", "owner"), "agent": ns.agent or opener,
         "contract": contract, "artifacts": [], "log": []}
    meta_stg = H.S.stages_of(H.S.pack_meta(ws, t)); extra = {}
    if ns.bind:
        bnd, berr = H.S.parse_binds(ns.bind, meta_stg)
        if berr: return H.fail(3, "bad --bind: %s.\nFix: --bind kind=path, with a kind this pack declares (kinds are listed by: python hook show %s <ticket> after opening without --bind, or in the pack's pack.json)." % ("; ".join(berr), H.q(ws)))
        extra["bind"] = bnd
    if extra.get("bind"): t["_pending_bind"] = extra["bind"]
    stg = H.stage_ctx(ws, t); t.pop("_pending_bind", None)
    if stg: extra["stage"] = stg[0]["stage_id"]
    if t["agent"] != opener:
        extra["handoff_to"] = t["agent"]
        newly, near = H.register_agent(ws, t["agent"])
        if newly: extra["agent_registered"] = t["agent"]
    H.add_row(t, opener, "opened against %s %s" % (pid, ver), **extra); H.write_json(ws / "tickets" / (tid + ".json"), t)
    W = H.q(ws); L = ["opened %s (agent %s) on %s %s %s" % (tid, t["agent"], pid, ver, cid)]
    if stg:
        L.append("stages: %s; now at %s%s" % (" > ".join(x["stage_id"] + ("?" if x.get("optional") else "") for x in stg), stg[0]["stage_id"], (" (role %s)" % stg[0]["role"]) if stg[0].get("role") else ""))
    kinds = H.S.kinds_of(stg)
    if kinds:
        bd = extra.get("bind", {})
        L.append("evidence kinds (paths are per task; default = pack's): " + "  ".join("%s=%s%s" % (k, bd.get(k) or v or "UNBOUND", "" if k in bd else (" (default)" if v else "")) for k, v in kinds.items()))
        L.append("rebind for this task: python hook append %s %s --bind <kind>=<path>   (also allowed on any later stage move)" % (W, tid))
    L.append("read what this stage needs: python hook show %s %s" % (W, tid))
    if stg and len(stg) > 1: L.append("next: do %s, then: python hook append %s %s --stage %s --note \"<what you did>\"" % (stg[0]["stage_id"], W, tid, stg[1]["stage_id"]))
    rv = next((x["stage_id"] for x in stg if x.get("role") == "reviewer"), None)
    if rv: L.append("review: stage %s must be written and closed by someone who did not write the doer stages; hand it over with: python hook append %s %s --stage %s --handoff-to <reviewer> --note \"<what to check>\"" % (rv, W, tid, rv))
    if ns.acceptance:
        L.append("acceptance: closing to done needs %s%s; %s" % (
            ", ".join(contract["acceptance"].get("evidence") or []) or ("the evidence of every stage" if stg else "existing evidence (--evidence PATH at close)"), " in the declared shape" if stg else "",
            "the reviewer closes it." if rv else "when your part is done, hand it to the reviewer: python hook append %s %s --handoff-to <reviewer> --note \"<what to check>\"; the reviewer closes it." % (W, tid)))
    elif not stg: L.append("next: do the work, then: python hook check %s && python hook close %s %s" % (W, W, tid))
    H.err("\n".join(L))
    print(json.dumps({"ok": True, "id": tid, "agent": t["agent"], "contract": t["contract"], **({"stage": stg[0]["stage_id"]} if stg else {})})); return 0

def claim(H, ws, ns):
    tid = ns.ticket; by, _ = H.who(ws, ns); tp = H.find_ticket(ws, tid)
    if not tp: return H.fail(3, "no ticket %r. Known: %s\nFix: python hook status %s" % (tid, ", ".join(H.known_ids(ws)) or "(none)", H.q(ws)))
    t = H.read_json(tp)
    if not by: return H.fail(3, "who is claiming?\nFix: pass --by NAME.")
    if t["status"] in ("done", "cancelled"): return H.fail(2, "%s is %s; nothing to take over.\nFix: open a new ticket if the work continues: python hook open %s --capability <id>" % (tid, t["status"], H.q(ws)))
    if t["agent"] == by:
        H.err("%s is already yours." % tid); print(json.dumps({"ok": True, "id": tid, "agent": by})); return 0
    if t.get("zone") == "owner" and by != t.get("owner"):
        return H.fail(2, "%s was escalated to the owner (a person); only the owner can take it over.\nFix: the owner runs: python hook claim %s %s --by %s" % (tid, H.q(ws), tid, t.get("owner")))
    lp = H.log_problem(t)
    if lp: return H.fail(2, "refused: the log of %s is tampered (%s).\nFix: restore the ticket from a copy; never edit log rows or top-level status by hand." % (tid, lp))
    prev = t["agent"]; t["status"] = "in_progress"
    H.add_row(t, "hook:takeover", "takeover from %s" % prev, handoff_to=by, takeover={"from": prev, "to": by}); t["agent"] = by; H.write_json(tp, t)
    hint = (t.get("drift") or {}).get("hint")
    H.err("%s taken over from %s by %s (logged as a takeover).%s\nwhen done: python hook close %s %s" % (tid, prev, by, ("\nwhat to fix: " + hint) if hint else "", H.q(ws), tid))
    print(json.dumps({"ok": True, "id": tid, "agent": by, "takeover_from": prev})); return 0

def status(H, ws, ns):
    if not (ws / "host-index.json").exists(): return H.fail(3, "%s is not a workspace.\nFix: python hook init %s" % (ws, H.q(ws)))
    idx = H.read_json(ws / "host-index.json"); info = {"ok": True, "workspace": str(ws), "owner": idx.get("owner"), "agent": idx.get("writer_id"), "registered": [], "tickets": [], "hub": [], "autofix_rows": 0}
    for k, e in (idx.get("capabilities") or {}).items(): info["registered"].append({"key": k, "capability_id": e.get("capability_id"), "domain": e.get("domain"), "kind": e.get("kind", "core")})
    for folder, dst in (("tickets", "tickets"), ("hub", "hub")):
        for p in sorted((ws / folder).glob("*.json")) if (ws / folder).exists() else []:
            if p.name.startswith("_"): continue
            try: t = H.read_json(p)
            except ValueError: info[dst].append({"id": p.stem, "status": "UNREADABLE"}); continue
            info[dst].append({"id": t.get("id"), "status": t.get("status"), "zone": t.get("zone"), "agent": t.get("agent"), "drift": (t.get("drift") or {}).get("type"), "target": ((t.get("drift") or {}).get("evidence") or {}).get("target"),
                              "responsible": t.get("responsible"), "hint": H.cmdsub((t.get("drift") or {}).get("hint") or ""), "acceptance_required": bool(H.acceptance_of(t)) if isinstance(t.get("contract"), dict) else False,
                              "stage": H.S.current_stage(t, H.stage_ctx(ws, t)) if isinstance(t.get("contract"), dict) else None, "latest_note": latest_note(t)})
    jp = ws / "hub" / H.JOURNAL; info["autofix_rows"] = len(json.loads(jp.read_text("utf-8")).get("log", [])) if jp.exists() else 0
    L = ["workspace %s   owner=%s  default agent (writer_id)=%s" % (ws, info["owner"], info["agent"]), "registered (%d):" % len(info["registered"])]
    L += ["  %-34s %-6s %s" % (r["capability_id"], r["kind"], r["domain"]) for r in info["registered"]] or ["  (none)  -> python hook install %s <pack folder>" % H.q(ws)]
    L.append("worker tickets (%d):" % len(info["tickets"]))
    for t in info["tickets"]:
        L.append("  %-10s %-12s agent=%s%s%s" % (t["id"], t["status"], t.get("agent"), ("  stage=" + t["stage"]) if t.get("stage") else "", "  [acceptance required]" if t.get("acceptance_required") else ""))
        if t.get("latest_note"): L.append("      latest note: %s" % (t["latest_note"] if len(t["latest_note"]) <= 160 else t["latest_note"][:157] + "..."))
        if t.get("status") not in ("done", "cancelled"): L.append("      details: python hook show %s %s" % (H.q(ws), t["id"]))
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
        pass
    for t in op:
        L += ["  %s  zone=%s agent=%s  %s %s" % (t["id"], t["zone"], t["agent"], t["drift"], t["target"]), "      responsible %s" % json.dumps(t["responsible"])]
        if t["id"] in ready:
            L.append("      ready to close (drift key gone): python hook close %s %s" % (H.q(ws), t["id"]))
        else:
            L += ["      to do: %s" % (t.get("hint") or "see ticket"), "      claim: python hook claim %s %s   then fix, then: python hook close %s %s" % (H.q(ws), t["id"], H.q(ws), t["id"])]
    L.append("autofix journal rows: %d" % info["autofix_rows"]); L.append("next: python hook check %s" % H.q(ws))
    H.err("\n".join(L)); print(json.dumps(info, ensure_ascii=False)); return 0

def latest_note(t):
    for e in reversed(t.get("log") or []):
        if isinstance(e, dict) and e.get("note") and not str(e.get("by", "")).startswith("hook:"): return e["note"]
    return None

def show(H, ws, ns):
    """Everything the current holder needs, without reading JSON."""
    tid = ns.ticket; tp = H.find_ticket(ws, tid)
    if not tp: return H.fail(3, "no ticket %r. Known: %s\nFix: python hook status %s" % (tid, ", ".join(H.known_ids(ws)) or "(none)", H.q(ws)))
    t = H.read_json(tp); S = H.S; W = H.q(ws)
    meta = S.pack_meta(ws, t) if isinstance(t.get("contract"), dict) else {}; stg = S.stages_of(meta, t); cur = S.current_stage(t, stg)
    roles = meta.get("roles") if isinstance(meta.get("roles"), dict) else {}
    log = t.get("log") or []
    hand = next((e for e in reversed(log) if e.get("handoff_to") and not str(e.get("by", "")).startswith("hook:")), None)
    took = next((e for e in reversed(log) if e.get("takeover")), None)
    info = {"ok": True, "id": t.get("id"), "status": t.get("status"), "zone": t.get("zone"), "owner": t.get("owner"), "agent": t.get("agent"),
            "contract": t.get("contract"), "drift": t.get("drift"), "stage": cur, "stages": [], "latest_note": latest_note(t),
            "handoff": {"by": hand.get("by"), "to": hand.get("handoff_to"), "note": hand.get("note")} if hand else None,
            "takeover": took.get("takeover") if took else None, "evidence": [], "method": None, "roles": roles,
            "doers": sorted(S.doers(t, stg)) if stg else [], "bind": S.bindings(t), "kinds": S.kinds_of(stg),
            "review_spec": S.latest_spec(t), "review_spec_missing": S.spec_missing(S.latest_spec(t)) if any(x.get("role") == "reviewer" for x in stg) else []}
    ids = [x["stage_id"] for x in stg]
    for x in stg:
        i = ids.index(x["stage_id"])
        info["stages"].append({"stage_id": x["stage_id"], "role": x.get("role"), "optional": bool(x.get("optional")), "state": "done" if i < ids.index(cur) else "current" if x["stage_id"] == cur else "todo"})
    need = []
    for x in stg[: ids.index(cur) + 1] if stg else []:
        need += [(p, sh, x["stage_id"], kd) for p, sh, kd in S.ev_items(x)]
    acc = H.acceptance_of(t) or {}
    for p in acc.get("evidence") or []:
        if not any(n[0] == p for n in need): need.append((p, S.shape_of(stg, p), "acceptance", None))
    for p, what in S.spec_files(info["review_spec"]):
        if not any(n[0] == p for n in need): need.append((p, None, "review spec", None))
    for p, sh, where, kd in need:
        ok, why = S.evidence_status(ws, p, sh, H.exists_in, kd)
        info["evidence"].append({"path": p, "for": where, "ok": ok, "status": why, "shape": sh, "kind": kd})
    mf = S.method_file(ws, t, meta) if meta else None
    if mf:
        txt = mf.read_text("utf-8", errors="replace"); sec = S.section(txt, cur) if cur else None
        info["method"] = {"file": H.rel(ws, mf), "stage_section": sec}
    L = ["%s  status=%s  zone=%s  holder=%s  owner=%s" % (t.get("id"), t.get("status"), t.get("zone"), t.get("agent"), t.get("owner"))]
    c = t.get("contract") or {}
    if c: L.append("contract: %s %s  capability %s%s" % (c.get("packId"), c.get("version"), c.get("capability_id"), "  [acceptance required]" if acc else ""))
    if t.get("drift"): L.append("drift: %s %s\n  to do: %s" % (t["drift"].get("type"), t["drift"].get("key"), H.cmdsub(t["drift"].get("hint") or "")))
    if stg:
        L.append("stages: " + "  ".join(("[x] " if s_["state"] == "done" else "[>] " if s_["state"] == "current" else "[ ] ") + s_["stage_id"] + ("?" if s_["optional"] else "") + ("(" + s_["role"] + ")" if s_["role"] else "") for s_ in info["stages"]))
        r = S.role_of(stg, cur)
        if r: L.append("current stage %s, role %s%s" % (cur, r, (": " + str(roles.get(r))) if roles.get(r) else ""))
        if info["doers"] and any(x.get("role") == "reviewer" for x in stg): L.append("doers so far (cannot review): %s" % ", ".join(info["doers"]))
    if hand: L.append("handoff instructions (%s -> %s):\n  %s" % (hand.get("by"), hand.get("handoff_to"), hand.get("note") or "(no note)"))
    sp = info["review_spec"]
    if sp or (info["review_spec_missing"] and S.role_of(stg, cur) == "reviewer"):
        L.append("========== REVIEW SPEC (what the reviewer must follow; do not guess these) ==========")
        for k in S.REVIEW_KEYS:
            v = (sp or {}).get(k)
            if k == "extra_files" and isinstance(v, list):
                v = "; ".join("%s%s" % (a, (" - " + b) if b else "") for a, b in S.spec_files(sp)) or json.dumps(v, ensure_ascii=False)
            elif isinstance(v, (list, dict)): v = json.dumps(v, ensure_ascii=False)
            L.append("  %-12s %s" % (k + ":", v if v not in (None, "", [], {}) else "(NOT GIVEN - ask the handoff author to hand it over again with --spec FILE|JSON; python hook append WORKSPACE TICKET --stage <review stage> --handoff-to <you>)"))
        L.append("=======================================================================================")
    if info["bind"] or info["kinds"]:
        L.append("evidence kinds -> paths: " + "  ".join("%s=%s" % (k, info["bind"].get(k) or v or "UNBOUND") for k, v in info["kinds"].items()))
    if took: L.append("taken over: %s -> %s (logged)" % (took["takeover"].get("from"), took["takeover"].get("to")))
    if info["latest_note"] and (not hand or info["latest_note"] != hand.get("note")): L.append("latest note: %s" % info["latest_note"])
    if info["evidence"]:
        L.append("evidence:")
        for e in info["evidence"]:
            L.append("  [%s] %s  (%s%s) %s%s" % ("ok" if e["ok"] else "--", e["path"] or "(unbound)", e["for"], (", kind " + e["kind"]) if e.get("kind") else "", e["status"], ("  shape " + json.dumps(e["shape"], ensure_ascii=False)) if e["shape"] and not e["ok"] else ""))
    if info["method"]:
        L.append("method: %s" % info["method"]["file"])
        if info["method"]["stage_section"]: L.append("---- method for stage %s ----\n%s\n----" % (cur, info["method"]["stage_section"]))
        elif cur: L.append("  (no section titled %r in the method file; read the whole file)" % cur)
    if t.get("status") not in ("done", "cancelled"):
        if stg and ids.index(cur) + 1 < len(ids):
            L.append("next: python hook append %s %s --stage %s --note \"<what you did>\"   (gate: this stage's evidence must pass)" % (W, tid, ids[ids.index(cur) + 1]))
        else: L.append("next: python hook close %s %s" % (W, tid))
    H.err("\n".join(L)); print(json.dumps(info, ensure_ascii=True)); return 0
