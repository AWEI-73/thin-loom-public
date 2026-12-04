"""Stages, soft roles, evidence shapes and `show` (stdlib). A pack may declare in pack.json:
  "stages": [ {"stage_id": "collect", "role": "doer", "optional": false,
               "evidence": ["out/data.csv", {"path": "out/review.md", "shape": {...}}]}, ... ]
  "roles":  {"doer": "hint text", "reviewer": "hint text"}
Enforced: stage order (no skipping a non-optional stage), the leaving stage's evidence (exists + shape) at each gate,
and reviewer != any agent who wrote a doer stage. Everything else (how a stage is done, role hints) is shown, not enforced.
Evidence entries: a path string; {"path", "shape"}; or a KIND {"kind": "brief", "path": "out/brief.md" (default), "shape": {...}}.
A kind is a role the pack declares (data folder, script, metrics, brief, review...); the ticket binds it to the task's own path
(`open --bind kind=path`, later `append --bind kind=path`), else the pack's default path is used. A pack therefore needs no edit per task.
Shape keys (all optional, mechanical): min_lines, headings, patterns, folder {min_files}, verdict {words, min, items, keys, keys_from}.
A ticket may also carry a review spec (REVIEW_KEYS) on a handoff row; `show` prints it and the reviewer's extra files are required at close."""
import json, re
from pathlib import Path, PurePosixPath

SHAPE_KEYS = {"min_lines", "headings", "patterns", "folder", "verdict"}
VERDICT_KEYS = {"words", "min", "items", "keys", "keys_from"}
REVIEW_KEYS = ("out_dir", "sample", "defs", "extra_files")
ROLE_DOER, ROLE_REVIEWER = "doer", "reviewer"

def pack_dir(ws, t):
    c = t.get("contract") or {}
    return ws / "packs" / str(c.get("packId")) / str(c.get("version"))

def pack_meta(ws, t):
    try: return json.loads((pack_dir(ws, t) / "pack.json").read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError): return {}

def bindings(t):
    """{kind: path} for a ticket: every `bind` on a log row, in order (later wins), plus a not-yet-written one in t['_pending_bind']."""
    out = {}
    for e in (t.get("log") or []) if isinstance(t, dict) else []:
        if isinstance(e.get("bind"), dict): out.update({k: v for k, v in e["bind"].items() if isinstance(k, str) and isinstance(v, str)})
    if isinstance(t, dict) and isinstance(t.get("_pending_bind"), dict): out.update(t["_pending_bind"])
    return out

def kinds_of(stages):
    """{kind: default path or None} over all stages."""
    out = {}
    for s in stages:
        for e in s.get("evidence") or []:
            if isinstance(e, dict) and isinstance(e.get("kind"), str): out[e["kind"]] = e.get("path") if isinstance(e.get("path"), str) else None
    return out

def stages_of(meta, t=None):
    """The pack's stages; with a ticket, each evidence KIND is resolved to the path the ticket bound (else the pack's default)."""
    s = meta.get("stages") if isinstance(meta, dict) else None
    st = [x for x in s if isinstance(x, dict) and isinstance(x.get("stage_id"), str)] if isinstance(s, list) else []
    if t is None: return st
    bind = bindings(t); kinds = kinds_of(st); res = []
    for x in st:
        ev = []
        for e in x.get("evidence") or []:
            if isinstance(e, dict) and isinstance(e.get("kind"), str):
                e = dict(e); e["path"] = bind.get(e["kind"]) or e.get("path") if isinstance(bind.get(e["kind"]) or e.get("path"), str) else None
                sh = e.get("shape")
                if isinstance(sh, dict) and isinstance(sh.get("verdict"), dict) and sh["verdict"].get("keys_from") in kinds:
                    kf = sh["verdict"]["keys_from"]; sh = {**sh, "verdict": {**sh["verdict"], "keys_from": bind.get(kf) or kinds[kf]}}; e["shape"] = sh
            ev.append(e)
        res.append({**x, "evidence": ev})
    return res

def ev_items(stage):
    """-> [(path or None (an unbound kind), shape or None, kind or None)]"""
    out = []
    for e in stage.get("evidence") or []:
        if isinstance(e, str): out.append((e, None, None))
        elif isinstance(e, dict) and (isinstance(e.get("path"), str) or isinstance(e.get("kind"), str)):
            out.append((e["path"] if isinstance(e.get("path"), str) else None, e.get("shape") if isinstance(e.get("shape"), dict) else None, e.get("kind")))
    return out

def norm(p): return str(p).replace("\\", "/").lstrip("/")

def shape_of(stages, path):
    for s in stages:
        for p, sh, _ in ev_items(s):
            if p is not None and norm(p) == norm(path) and sh: return sh
    return None

def safe_rel(p):
    """A workspace-relative path with no drive, no leading slash and no '..'."""
    q = PurePosixPath(norm(p))
    return bool(str(p).strip()) and not str(p).startswith(("/", "\\")) and ":" not in str(p).split("/")[0] and ".." not in q.parts

def parse_binds(items, stages):
    """['kind=path', ...] -> ({kind: path}, [errors])"""
    kinds = kinds_of(stages); out, errs = {}, []
    for it in items or []:
        k, eq, v = str(it).partition("=")
        if not eq or not k or not v: errs.append("%r is not kind=path" % it); continue
        if k not in kinds: errs.append("this pack declares no evidence kind %r (kinds: %s)" % (k, ", ".join(sorted(kinds)) or "none"))
        elif not safe_rel(v): errs.append("%r: the path must be relative to the workspace and contain no '..'" % it)
        else: out[k] = norm(v)
    return out, errs

def parse_spec(raw, ws_dir=None):
    """--spec JSON text or a JSON file -> (spec dict, [errors]). Only REVIEW_KEYS are kept; unknown keys are an error."""
    try:
        txt = raw if raw.lstrip().startswith("{") else None
        if txt is None:
            for c in (Path(raw), (ws_dir / raw) if ws_dir else None):
                if c is not None and c.is_file(): txt = c.read_bytes().decode("utf-8-sig"); break
        if txt is None: return None, ["--spec %r is neither JSON text nor an existing file" % raw]
        spec = json.loads(txt)
    except ValueError as x: return None, ["--spec is not valid JSON (%s)" % x]
    if not isinstance(spec, dict): return None, ["--spec must be a JSON object with keys: %s" % ", ".join(REVIEW_KEYS)]
    errs = []
    bad = sorted(set(spec) - set(REVIEW_KEYS))
    if bad: errs.append("unknown review spec key(s) %s (keys: %s)" % (bad, ", ".join(REVIEW_KEYS)))
    ef = spec.get("extra_files")
    if ef is not None and not (isinstance(ef, str) or (isinstance(ef, list) and all(isinstance(x, str) or (isinstance(x, dict) and isinstance(x.get("path"), str)) for x in ef))):
        errs.append("extra_files must be \"none\", or a list of paths / {\"path\", \"what\"}")
    for p, _ in spec_files(spec):
        if not safe_rel(p): errs.append("extra_files path %r must be relative to the workspace with no '..'" % p)
    return {k: spec[k] for k in REVIEW_KEYS if k in spec}, errs

def latest_spec(t):
    for e in reversed(t.get("log") or []):
        if isinstance(e.get("spec"), dict): return e["spec"]
    return None

def spec_missing(spec):
    return [k for k in REVIEW_KEYS if not spec or spec.get(k) in (None, "", [], {})]

def spec_files(spec):
    """[(path, what)] the reviewer must write besides the declared evidence."""
    ef = (spec or {}).get("extra_files"); out = []
    for x in ef if isinstance(ef, list) else []:
        if isinstance(x, str): out.append((x, ""))
        elif isinstance(x, dict) and isinstance(x.get("path"), str): out.append((x["path"], str(x.get("what") or "")))
    return out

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
            if isinstance(e, dict) and not isinstance(e.get("path"), str) and not isinstance(e.get("kind"), str): probs.append("stage %s: evidence object needs a path or a kind" % s.get("stage_id"))
            if isinstance(e, dict) and "kind" in e and (not isinstance(e["kind"], str) or not e["kind"]): probs.append("stage %s: evidence kind must be a non-empty string" % s.get("stage_id"))
            if isinstance(sh, dict):
                bad = sorted(set(sh) - SHAPE_KEYS)
                if bad: probs.append("stage %s: unknown shape key(s) %s (known: %s)" % (s.get("stage_id"), bad, sorted(SHAPE_KEYS)))
                if "folder" in sh:
                    fo = sh["folder"]
                    if not (fo is True or (isinstance(fo, dict) and set(fo) <= {"min_files"} and isinstance(fo.get("min_files", 1), int))): probs.append("stage %s: shape.folder must be true or {\"min_files\": N}" % s.get("stage_id"))
                    if set(sh) - {"folder"}: probs.append("stage %s: shape.folder cannot be combined with file shapes %s" % (s.get("stage_id"), sorted(set(sh) - {"folder"})))
                vd = sh.get("verdict")
                if isinstance(vd, dict):
                    vb = sorted(set(vd) - VERDICT_KEYS)
                    if vb: probs.append("stage %s: unknown verdict key(s) %s (known: %s)" % (s.get("stage_id"), vb, sorted(VERDICT_KEYS)))
                    if "keys" in vd and not (isinstance(vd["keys"], list) and all(isinstance(k, str) and k for k in vd["keys"])): probs.append("stage %s: verdict.keys must be a list of strings" % s.get("stage_id"))
                    if "keys_from" in vd and not isinstance(vd["keys_from"], str): probs.append("stage %s: verdict.keys_from must be a kind or a path to a JSON file" % s.get("stage_id"))
                for rx in list(sh.get("patterns") or []) + [w for w in (sh.get("verdict") or {}).get("words") or []]:
                    try: re.compile(rx)
                    except (re.error, TypeError): probs.append("stage %s: bad regex %r" % (s.get("stage_id"), rx))
    kinds = [e["kind"] for x in st or [] if isinstance(x, dict) for e in x.get("evidence") or [] if isinstance(e, dict) and isinstance(e.get("kind"), str)]
    dk = sorted({k for k in kinds if kinds.count(k) > 1})
    if dk: probs.append("duplicate evidence kind %s (a kind names one path across the whole pack)" % dk)
    return probs

def check_shape(text, sh, ws=None):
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
        wrx = re.compile(r"\b(%s)\b" % "|".join(words)); keys = None
        if "keys" in v or "keys_from" in v:
            keys = list(v.get("keys") or [])
            kf = v.get("keys_from")
            if kf:
                try:
                    kd = json.loads((ws / norm(kf)).read_bytes().decode("utf-8-sig")) if ws is not None else None
                    if not isinstance(kd, dict): fails.append("keys_from %s is not a JSON object" % kf)
                    else: keys += [k for k in kd if k not in keys]
                except (OSError, ValueError): fails.append("keys_from %s is missing or not valid JSON" % kf)
        if keys is not None:
            pre = r"^[\s>*\-+|`]*(?:\d+[.)]\s*)?"; post = r"[\s`*|]*[:：]\s*\**\s*(?:%s)\b" % "|".join(words)
            krx = re.compile(pre + "(?:%s)" % "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True)) + post) if keys else None
            grx = re.compile(pre + r"([^\s:：`|*]+)" + post)
            vl = [l for l in lines if krx and krx.search(l)]
            have = {k for k in keys if any(re.search(pre + re.escape(k) + post, l) for l in vl)}
            miss = [k for k in keys if k not in have]
            if miss: fails.append("no 'key: %s' verdict line for key(s) %s" % ("|".join(words), miss[:10] + (["... +%d" % (len(miss) - 10)] if len(miss) > 10 else [])))
            unk = sorted({m.group(1) for m in (grx.search(l) for l in lines) if m and m.group(1) not in keys})
            if unk: fails.append("verdict line(s) name key(s) %s that are not declared keys" % unk[:10])
        else: vl = [l for l in lines if wrx.search(l)]
        if len(vl) < int(v.get("min") or 1): fails.append("has %d verdict line(s) (%s), needs at least %d" % (len(vl), "|".join(words), int(v.get("min") or 1)))
        for it in v.get("items") or []:
            if not any(str(it) in l for l in vl): fails.append("no verdict line for item %r" % it)
    return fails

def count_files(p):
    """Files under a folder, recursively, ignoring dot-files (a .gitkeep does not make a folder non-empty)."""
    return sum(1 for x in p.rglob("*") if x.is_file() and not any(part.startswith(".") for part in x.relative_to(p).parts))

def evidence_status(ws, path, sh, exists_in, kind=None):
    """-> (ok, detail). shape.folder: exists, is a folder, holds at least min_files (default 1) files."""
    if path is None: return False, "kind %r is not bound to a path (bind it: python hook append WORKSPACE TICKET --bind %s=PATH)" % (kind, kind)
    if not exists_in(ws, path): return False, "missing"
    p = ws / norm(path)
    if not sh: return True, "exists"
    if "folder" in sh:
        fo = sh["folder"]; mn = int(fo.get("min_files", 1)) if isinstance(fo, dict) else 1
        if not p.is_dir(): return False, "is a file; this evidence must be a folder"
        n = count_files(p)
        return (n >= mn), ("folder, %d file(s)" % n if n >= mn else "folder has %d file(s), needs at least %d" % (n, mn))
    if p.is_dir(): return False, "is a folder; this shape expects a file"
    try: text = p.read_text("utf-8", errors="replace")
    except OSError as x: return False, "unreadable (%s)" % x
    f = check_shape(text, sh, ws)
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
        for p, sh, kd in ev_items(s):
            ok, why = evidence_status(ws, p, sh, exists_in, kd)
            if not ok: probs.append(("%s: evidence %s %s" % (label or "stage " + sid, p or "kind " + str(kd), why),
                                     ("bind it or create it" if p is None else "create or fix %s as the pack's method describes" % p) + " (python hook show WORKSPACE TICKET prints it)"))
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
