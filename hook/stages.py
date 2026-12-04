"""Stages, soft roles, evidence shapes and `show` (stdlib). A pack may declare in pack.json:
  "stages": [ {"stage_id": "collect", "role": "doer", "optional": false,
               "evidence": ["out/data.csv", {"path": "out/review.md", "shape": {...}}]}, ... ]
  "roles":  {"doer": "hint text", "reviewer": "hint text"}
Enforced: stage order (no skipping a non-optional stage), the leaving stage's evidence (exists + shape) at each gate,
and reviewer != any agent who wrote a doer stage. Everything else (how a stage is done, role hints) is shown, not enforced.
Shape keys (all optional, mechanical): min_lines, headings, patterns, verdict {words, min, items}."""
import json, re
from pathlib import Path

SHAPE_KEYS = {"min_lines", "headings", "patterns", "verdict"}
ROLE_DOER, ROLE_REVIEWER = "doer", "reviewer"

def pack_dir(ws, t):
    c = t.get("contract") or {}
    return ws / "packs" / str(c.get("packId")) / str(c.get("version"))

def pack_meta(ws, t):
    try: return json.loads((pack_dir(ws, t) / "pack.json").read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError): return {}

def stages_of(meta):
    s = meta.get("stages") if isinstance(meta, dict) else None
    return [x for x in s if isinstance(x, dict) and isinstance(x.get("stage_id"), str)] if isinstance(s, list) else []

def ev_items(stage):
    """-> [(path, shape or None)]"""
    out = []
    for e in stage.get("evidence") or []:
        if isinstance(e, str): out.append((e, None))
        elif isinstance(e, dict) and isinstance(e.get("path"), str): out.append((e["path"], e.get("shape") if isinstance(e.get("shape"), dict) else None))
    return out

def shape_of(stages, path):
    for s in stages:
        for p, sh in ev_items(s):
            if p.replace("\\", "/").lstrip("/") == path.replace("\\", "/").lstrip("/") and sh: return sh
    return None

def validate_decl(meta):
    """Problems in a pack's stages/roles declaration (for check: route to the pack's skill zone)."""
    if not isinstance(meta, dict) or ("stages" not in meta and "roles" not in meta): return []
    probs, st = [], meta.get("stages")
    if "stages" in meta and not isinstance(st, list): return ["stages must be a list"]
    ids = [s.get("stage_id") if isinstance(s, dict) else None for s in st or []]
    if any(not isinstance(i, str) or not i for i in ids): probs.append("every stage needs a stage_id string")
    dup = sorted({i for i in ids if isinstance(i, str) and ids.count(i) > 1})
    if dup: probs.append("duplicate stage_id %s" % dup)
    roles = meta.get("roles")
    if roles is not None and not isinstance(roles, dict): probs.append("roles must be an object {role: hint}")
    for s in st or []:
        if not isinstance(s, dict): continue
        r = s.get("role")
        if r is not None and isinstance(roles, dict) and r not in roles: probs.append("stage %s uses role %r not listed in roles" % (s.get("stage_id"), r))
        for e in s.get("evidence") or []:
            sh = e.get("shape") if isinstance(e, dict) else None
            if isinstance(e, dict) and not isinstance(e.get("path"), str): probs.append("stage %s: evidence object needs a path" % s.get("stage_id"))
            if isinstance(sh, dict):
                bad = sorted(set(sh) - SHAPE_KEYS)
                if bad: probs.append("stage %s: unknown shape key(s) %s (known: %s)" % (s.get("stage_id"), bad, sorted(SHAPE_KEYS)))
                for rx in list(sh.get("patterns") or []) + [w for w in (sh.get("verdict") or {}).get("words") or []]:
                    try: re.compile(rx)
                    except (re.error, TypeError): probs.append("stage %s: bad regex %r" % (s.get("stage_id"), rx))
    return probs

def check_shape(text, sh):
    """-> list of shape failures (empty = ok)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    fails = []
    if isinstance(sh.get("min_lines"), int) and len(lines) < sh["min_lines"]:
        fails.append("has %d non-empty line(s), needs at least %d" % (len(lines), sh["min_lines"]))
    heads = [re.sub(r"^#+\s*", "", l).strip().lower() for l in lines if l.startswith("#")]
    for hd in sh.get("headings") or []:
        if not any(str(hd).lower() in x for x in heads): fails.append("missing heading %r" % hd)
    for rx in sh.get("patterns") or []:
        if not re.search(rx, text, re.M): fails.append("no line matches pattern %r" % rx)
    v = sh.get("verdict")
    if isinstance(v, dict):
        words = v.get("words") or ["AGREE", "DISAGREE"]
        wrx = re.compile(r"\b(%s)\b" % "|".join(words))
        vl = [l for l in lines if wrx.search(l)]
        if len(vl) < int(v.get("min") or 1): fails.append("has %d verdict line(s) (%s), needs at least %d" % (len(vl), "|".join(words), int(v.get("min") or 1)))
        for it in v.get("items") or []:
            if not any(str(it) in l for l in vl): fails.append("no verdict line for item %r" % it)
    return fails

def evidence_status(ws, path, sh, exists_in):
    """-> (ok, detail)"""
    if not exists_in(ws, path): return False, "missing"
    p = ws / path.replace("\\", "/").lstrip("/")
    if not sh: return True, "exists"
    if p.is_dir(): return (any(p.iterdir()), "folder" if any(p.iterdir()) else "empty folder")
    try: text = p.read_text("utf-8", errors="replace")
    except OSError as x: return False, "unreadable (%s)" % x
    f = check_shape(text, sh)
    return (not f), ("exists, shape ok" if not f else "shape: " + "; ".join(f))

def current_stage(t, stages):
    if not stages: return None
    cur = None
    for e in t.get("log") or []:
        if isinstance(e.get("stage"), str): cur = e["stage"]
    ids = [s["stage_id"] for s in stages]
    return cur if cur in ids else ids[0]

def role_of(stages, sid):
    for s in stages:
        if s["stage_id"] == sid: return s.get("role")

def doers(t, stages):
    """Agents who wrote a row while the ticket was in a doer stage (the opening row and hook rows excluded).
    The row that moves the ticket out of a doer stage counts: its author did that stage's work."""
    ids = [s["stage_id"] for s in stages]; cur = ids[0] if ids else None; out = set()
    for i, e in enumerate(t.get("log") or []):
        by = str(e.get("by", ""))
        if i and not by.startswith("hook:") and role_of(stages, cur) == ROLE_DOER: out.add(by)
        if isinstance(e.get("stage"), str): cur = e["stage"]
    return out

def gate_problems(ws, stages, sid, exists_in, label=None):
    """Evidence of stage sid: [(error, fix)]."""
    probs = []
    for s in stages:
        if s["stage_id"] != sid: continue
        for p, sh in ev_items(s):
            ok, why = evidence_status(ws, p, sh, exists_in)
            if not ok: probs.append(("%s: evidence %s %s" % (label or "stage " + sid, p, why),
                                     "create or fix %s as the pack's method describes (python hook show WORKSPACE TICKET prints it)" % p))
    return probs

def move_problems(ws, t, stages, target, exists_in):
    """Moving the ticket to stage `target`: [(error, fix)]. Forward = next stage (optional ones may be skipped) and the
    leaving stage's evidence must pass. Backward (rework) is always allowed."""
    ids = [s["stage_id"] for s in stages]
    if target not in ids: return [("unknown stage %r" % target, "use one of: %s" % ", ".join(ids))]
    cur = current_stage(t, stages); i, j = ids.index(cur), ids.index(target)
    if j <= i: return []
    skipped = [s["stage_id"] for s in stages[i + 1:j] if not s.get("optional")]
    probs = []
    if skipped: probs.append(("stage order: cannot go from %s to %s, skipping %s" % (cur, target, skipped), "advance one stage at a time: python hook append WORKSPACE TICKET --stage %s" % ids[i + 1]))
    probs += gate_problems(ws, stages, cur, exists_in)
    return probs

def close_stage_problems(ws, t, stages, exists_in):
    if not stages: return []
    ids = [s["stage_id"] for s in stages]; cur = current_stage(t, stages); i = ids.index(cur)
    probs = []
    rest = [s["stage_id"] for s in stages[i + 1:] if not s.get("optional")]
    if rest: probs.append(("stage order: the ticket is at %s; %s still to come" % (cur, rest), "python hook append WORKSPACE TICKET --stage %s" % rest[0]))
    visited = {cur} | {e.get("stage") for e in t.get("log") or []}
    for s in stages[:i + 1]:
        if not s.get("optional") or s["stage_id"] in visited: probs += gate_problems(ws, stages, s["stage_id"], exists_in)
    return probs

def role_problems(t, stages, by, target_stage, handoff_to, closing, explicit):
    """reviewer != doer. -> [(error, fix)]"""
    if not stages or not any(s.get("role") == ROLE_REVIEWER for s in stages): return []
    cur = current_stage(t, stages); d = doers(t, stages); probs = []
    stage_after = target_stage or cur
    if role_of(stages, stage_after) != ROLE_REVIEWER: return []
    entering = target_stage and role_of(stages, cur) != ROLE_REVIEWER
    if handoff_to and handoff_to in d:
        probs.append(("role: %r wrote doer stages (%s) and cannot be the reviewer" % (handoff_to, ", ".join(sorted(d))), "hand off to an agent who did not do the work"))
    if entering and handoff_to and not closing: return probs
    if by in d:
        probs.append(("role: %r wrote doer stages and cannot write the reviewer stage %s%s" % (by, stage_after, " or close it" if closing else ""),
                      "hand it to a reviewer: python hook append WORKSPACE TICKET --by %s --stage %s --handoff-to <reviewer>" % (by, stage_after) if entering else "the reviewer (an agent who did not write doer stages) does this"))
    elif not explicit:
        probs.append(("role: the reviewer stage needs an explicit identity (no --by and no LOOM_AGENT; the ticket's agent was assumed)", "pass --by NAME or set LOOM_AGENT=NAME"))
    return probs

def log_stage_problem(t, stages):
    """For check: stage rows in the log that the CLI would have refused (skips, reviewer==doer)."""
    if not stages: return None
    ids = [s["stage_id"] for s in stages]; cur = ids[0]; seen_doers = set()
    for n, e in enumerate(t.get("log") or []):
        st = e.get("stage"); by = str(e.get("by", ""))
        if isinstance(st, str):
            if st not in ids: return "row %d: unknown stage %r" % (n + 1, st)
            i, j = ids.index(cur), ids.index(st)
            if j > i + 1 and any(not s.get("optional") for s in stages[i + 1:j]): return "row %d: skipped from %s to %s" % (n + 1, cur, st)
        prev = cur
        if isinstance(st, str): cur = st
        if n == 0 or by.startswith("hook:"): continue
        if role_of(stages, prev) == ROLE_DOER: seen_doers.add(by); continue
        if role_of(stages, cur) == ROLE_REVIEWER and by in seen_doers and not e.get("handoff_to"): return "row %d: %r wrote a doer stage and then the reviewer stage" % (n + 1, by)
    return None

def method_file(ws, t, meta):
    d = pack_dir(ws, t)
    for name in list(meta.get("methods") or []) + ["SKILL.md", "profile.md"]:
        if isinstance(name, str) and (d / name).is_file(): return d / name
    return None

def section(text, sid):
    lines = text.splitlines(); start = lvl = None
    for i, l in enumerate(lines):
        m = re.match(r"^(#+)\s+(.*)$", l)
        if not m: continue
        if start is None and re.search(r"(?i)\b%s\b" % re.escape(sid), m.group(2)): start, lvl = i, len(m.group(1)); continue
        if start is not None and len(m.group(1)) <= lvl: return "\n".join(lines[start:i]).strip()
    return "\n".join(lines[start:]).strip() if start is not None else None
