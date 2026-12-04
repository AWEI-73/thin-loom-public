#!/usr/bin/env python3
"""Run every example through the hook and assert expected severities, hub routing, autofix, and portable path checks.
usage: [CORE_PATH=/dir/containing/harness] python tests/run_examples.py [--dump DIR]
exit 0 = all pass. Requires the test-only package jsonschema (pip install jsonschema)."""
import json, os, shutil, subprocess, sys, tempfile, hashlib
from pathlib import Path
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
os.environ.pop("LOOM_AGENT", None)  # a caller's identity must not leak into the tests
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"
if os.environ.get("CORE_PATH"): sys.path.insert(0, os.environ["CORE_PATH"])
try:
    import harness, harness._version as _v
except ImportError:
    print("SKIP: Core package `harness` not importable; install it or set CORE_PATH"); sys.exit(3)
try:
    import jsonschema
except ImportError:
    print("FAIL: test-only dependency jsonschema is missing; pip install jsonschema"); sys.exit(3)
PRODUCT = json.loads((ROOT / "product.json").read_text("utf-8"))
FAILS, N = [], [0]

def ok(cond, label, extra=""):
    N[0] += 1
    if not cond: FAILS.append(label)
    print(("  PASS  " if cond else "  FAIL  ") + label + ("  " + extra if extra and not cond else ""))

def materialize(case, dest):
    shutil.copytree(EX / "ok", dest)
    if case:
        spec = json.loads((EX / "cases" / case / "case.json").read_text("utf-8"))
        for rel in spec["delete"]:
            p = dest / rel
            if p.is_dir(): shutil.rmtree(p)
            elif p.exists(): p.unlink()
        src = EX / "cases" / case / "files"
        if src.exists():
            for f in src.rglob("*"):
                if f.is_file():
                    (dest / f.relative_to(src)).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, dest / f.relative_to(src))
        return spec

def hook(*args, env=None, root=ROOT, cwd=None):
    e = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
    p = subprocess.run([sys.executable, str(root / "hook"), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=e, cwd=cwd)
    try: j = json.loads(p.stdout)
    except ValueError: j = None
    return p.returncode, j, (p.stderr or "").strip()

def tree(d):
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(Path(d).rglob("*")) if p.is_file()}

def hub_tickets(w):
    out = []
    if not (w / "hub").exists(): return out
    for p in sorted((w / "hub").glob("*.json")):
        if p.name.startswith("_"): continue
        out.append(json.loads(p.read_text("utf-8")))
    return out

def main():
    dump = Path(sys.argv[sys.argv.index("--dump") + 1]) if "--dump" in sys.argv else None
    print("Core %s (%s); range %s; python %s" % (_v.__version__, Path(harness.__file__).parent, PRODUCT["core"]["range"], sys.version.split()[0]))
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        print("[examples]")
        materialize(None, td / "ok")
        rc, j, err = hook("check", str(td / "ok"), "--no-append")
        ok(rc == 0 and j and j["drift"] == [], "ok: exit 0, no drift", "%s %s" % (rc, j and j["drift"]))
        for case in sorted(p.name for p in (EX / "cases").iterdir()):
            spec = materialize(case, td / case)
            if dump: shutil.copytree(td / case, dump / case)
            args = list(spec["args"])
            if "--no-append" not in args: args.append("--no-append")
            rc, j, err = hook("check", str(td / case), *args)
            got = {d["type"]: d["severity"] for d in (j or {"drift": []})["drift"]}
            miss = {t: s for t, s in spec["expect_types"].items() if got.get(t) != s}
            if spec.get("expect_clean") and (j or {}).get("drift"): miss["unexpected_drift"] = [d["type"] for d in j["drift"]]
            ok(rc == spec["expect_exit"] and not miss, "%-24s exit %d, %s" % (case, spec["expect_exit"], spec["expect_types"]), "got exit %s types %s %s" % (rc, got, err))

        print("[autofix: apply, idempotent, reversible journal, --no-fix, unique remap]")
        for name, typ in (("duplicate_registration", "duplicate_registration"), ("bom_json", "bom_json"), ("bom_domain_json", "bom_domain_json")):
            w = td / ("fix-" + name); materialize(name, w)
            before = tree(w)
            rc1, j1, err = hook("check", str(w), "--no-append")  # apply fix, no hub
            rc2, j2, _ = hook("check", str(w), "--no-append")
            types2 = {d["type"] for d in (j2 or {"drift": []})["drift"]}
            journal = w / "hub" / "_autofix.json"
            ok(rc1 == 0 and typ not in {d["type"] for d in (j1 or {"drift": []})["drift"]}, "autofix %s: first run clears it (exit 0)" % name, "exit %s drift %s %s" % (rc1, j1 and j1.get("drift"), err))
            ok(rc2 == 0 and typ not in types2 and journal.exists() and len(json.loads(journal.read_text())["log"]) >= 1, "autofix %s: second run stays clean; journal kept" % name, "exit %s types %s" % (rc2, types2))
            # journal must not grow on a clean rerun
            n1 = len(json.loads(journal.read_text())["log"])
            hook("check", str(w), "--no-append")
            n2 = len(json.loads(journal.read_text())["log"])
            ok(n1 == n2, "autofix %s: journal is idempotent" % name, "%s vs %s" % (n1, n2))
            # --no-fix leaves the file as the overlay
            w2 = td / ("nofix-" + name); materialize(name, w2); raw_before = tree(w2)
            hook("check", str(w2), "--no-fix", "--no-append")
            # overlay files should be unchanged (BOM still there / dups still there)
            changed = [k for k in raw_before if raw_before[k] != tree(w2).get(k)]
            ok(not changed, "autofix %s: --no-fix does not rewrite files" % name, str(changed))
        # unique remap
        w = td / "remap"; materialize(None, w)
        idx = json.loads((w / "host-index.json").read_text())
        idx["capabilities"]["cap.example.outline.v1"]["domain"] = "packs/demo/1.0.0/wrong-place"
        (w / "host-index.json").write_text(json.dumps(idx, indent=1) + "\n")
        rc, j, err = hook("check", str(w), "--no-append")
        idx2 = json.loads((w / "host-index.json").read_text())
        ok(rc == 0 and idx2["capabilities"]["cap.example.outline.v1"]["domain"].replace("\\", "/") == "packs/demo/1.0.0/domain",
           "unique remap: dangling path rewritten to the only catalog hit", "exit %s domain %s %s" % (rc, idx2["capabilities"]["cap.example.outline.v1"]["domain"], err))

        print("[hub: create, dedup, acceptance gate, close, escalation]")
        w = td / "hub1"; materialize("unregistered_pack", w)
        rc, j, err = hook("check", str(w))
        hs = hub_tickets(w)
        ok(rc == 4 and len(hs) == 1 and hs[0]["zone"] == "hub" and hs[0]["drift"]["acceptance"] and hs[0]["drift"]["attempts"] == 0 and hs[0]["responsible"].get("zone"),
           "route opens one hub ticket with evidence, responsible, acceptance", "exit %s n=%s %s %s" % (rc, len(hs), hs[:1], err))
        hid, key = hs[0]["id"], hs[0]["drift"]["key"]
        hook("check", str(w))
        ok(len(hub_tickets(w)) == 1 and hub_tickets(w)[0]["id"] == hid and len(hub_tickets(w)[0]["log"]) == len(hs[0]["log"]),
           "rerun dedups: same ticket, no extra log row")
        # close without fixing must fail
        rc, _, err = hook("append", str(w), hid, "--by", "hook:route", "--status", "done", "--note", "premature")
        ok(rc == 2 and json.loads((w / "hub" / (hid + ".json")).read_text())["status"] == "open",
           "acceptance gates close: refused while the drift key is present", err)
        # claim then fix then close
        rc, _, err = hook("append", str(w), hid, "--by", "hook:route", "--note", "claim", "--handoff-to", "agent-a")
        ok(rc == 0, "skill claims the hub ticket via handoff", err)
        shutil.rmtree(w / "packs" / "spare")  # fix: remove the unregistered pack
        rc, _, err = hook("append", str(w), hid, "--by", "agent-a", "--status", "done", "--note", "removed spare")
        ok(rc == 0 and json.loads((w / "hub" / (hid + ".json")).read_text())["status"] == "done",
           "close succeeds after the key is absent", err)
        # reappear once
        shutil.copytree(EX / "cases" / "unregistered_pack" / "files" / "packs" / "spare", w / "packs" / "spare")
        rc, _, _ = hook("check", str(w))
        t = hub_tickets(w)[0]
        ok(rc == 4 and t["id"] == hid and t["status"] == "open" and t["zone"] == "hub" and t["drift"]["attempts"] == 1,
           "reappearance after 1 close: reopened on hub, attempts=1", "zone=%s attempts=%s" % (t.get("zone"), t.get("drift", {}).get("attempts")))
        shutil.rmtree(w / "packs" / "spare")
        hook("append", str(w), hid, "--by", "hook:route", "--status", "done", "--note", "fixed again")
        # reappear second time after 2 closes → escalate
        shutil.copytree(EX / "cases" / "unregistered_pack" / "files" / "packs" / "spare", w / "packs" / "spare")
        rc, _, _ = hook("check", str(w))
        t = hub_tickets(w)[0]
        ok(rc == 4 and t["zone"] == "owner" and t["drift"]["attempts"] == 2,
           "after 2 closed attempts, zone becomes owner (not re-dispatched)", "zone=%s attempts=%s" % (t.get("zone"), t.get("drift", {}).get("attempts")))

        print("[ticket CLI: single writer, handoff, close]")
        w = td / "cli"; materialize(None, w)
        A = lambda *a: hook("append", str(w), "t-0001", *a)[0]
        ok(A("--by", "agent-b", "--note", "x") == 2, "non-writer append is refused")
        ok(A("--by", "agent-a", "--note", "handing over", "--handoff-to", "agent-b") == 0, "handoff: log row first, then agent changes")
        ok(A("--by", "agent-a", "--note", "late write") == 2, "previous writer is refused after handoff")
        ok(A("--by", "agent-b", "--note", "mine now") == 0 and hook("check", str(w), "--no-append")[0] == 0, "new writer appends; hook stays clean")
        ok(A("--by", "agent-b", "--status", "done", "--note", "closing") == 0, "clean close allowed")
        s = td / "stale"; materialize("stale_ref", s)
        ok(hook("append", str(s), "t-0001", "--by", "agent-a", "--status", "done", "--note", "c")[0] == 2 and json.loads((s / "tickets/t-0001.json").read_text())["status"] == "in_progress",
           "close with block-level drift is refused, status unchanged")

        print("[append-only hook rows, dedup, one-shot]")
        before = json.loads((s / "tickets/t-0001.json").read_text())
        rc, _, _ = hook("check", str(s)); after = json.loads((s / "tickets/t-0001.json").read_text())
        ok(rc == 2 and len(after["log"]) == len(before["log"]) + 1 and after["log"][:len(before["log"])] == before["log"] and after["log"][-1]["by"] == "hook:drift",
           "hook appends one row; earlier rows byte-identical")
        hook("check", str(s)); ok(len(json.loads((s / "tickets/t-0001.json").read_text())["log"]) == len(after["log"]), "same drift is not appended twice")
        c = td / "ro"; materialize("stale_ref", c); t1 = tree(c); hook("check", str(c), "--no-append"); ok(tree(c) == t1, "--no-append leaves the workspace byte-identical")
        ps = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
        ok("drift_hook" not in ps and "-m harness" not in ps, "no lingering processes (one-shot)")

        print("[platform: encodings, backslash, CRLF, long path, case collision]")
        e = td / "enc"; materialize("stale_ref", e)
        f = e / "packs/demo/1.0.0/domain/capabilities.json"
        f.write_text(f.read_text("utf-8").replace("references/gone.md", "references/缺.md"), "utf-8")
        for enc in ("utf-8", "cp1252", "ascii", "cp950"):
            rc, j, err = hook("check", str(e), "--no-append", env={"PYTHONIOENCODING": enc})
            ok(rc == 2 and j and "stale_or_dead_ref" in {d["type"] for d in j["drift"]}, "non-ASCII path, hook stdio=%s" % enc, err)
        sp = td / "dir with space 目錄"; materialize(None, sp)
        ok(hook("check", str(sp), "--no-append")[0] == 0, "workspace path with spaces and CJK")
        # backslash refs in host-index
        bx = td / "backslash"; materialize(None, bx)
        idx = json.loads((bx / "host-index.json").read_text())
        idx["capabilities"]["cap.example.outline.v1"]["domain"] = "packs\\demo\\1.0.0\\domain"
        (bx / "host-index.json").write_text(json.dumps(idx, indent=1) + "\n")
        rc, j, err = hook("check", str(bx), "--no-append")
        ok(rc == 0 and j and j["drift"] == [], "backslash domain path is normalized and resolves", "exit %s %s %s" % (rc, j and j["drift"], err))
        # CRLF
        cr = td / "crlf"; materialize(None, cr)
        p = cr / "host-index.json"; p.write_bytes(p.read_text("utf-8").replace("\n", "\r\n").encode("utf-8"))
        ok(hook("check", str(cr), "--no-append")[0] == 0, "CRLF JSON is accepted")
        # long path (>260, Windows MAX_PATH)
        long_root = td / ("L" * 80) / ("M" * 80) / ("N" * 80)
        long_root.mkdir(parents=True)
        materialize(None, long_root / "ws")
        rc, j, err = hook("check", str(long_root / "ws"), "--no-append")
        ok(rc == 0, "workspace under a >260-char path", "exit %s %s pathlen=%s" % (rc, err, len(str(long_root / "ws"))))
        # case-sensitive: Demo vs demo are distinct (LCD); wrong-case ref is dangling, not silently merged
        cs = td / "case"; materialize(None, cs)
        shutil.copytree(cs / "packs/demo", cs / "packs/Demo")
        (cs / "packs/Demo/1.0.0/pack.json").write_text(json.dumps({"packId": "Demo", "version": "1.0.0", "minimumCoreVersion": "0.3.5", "files": []}, indent=1) + "\n")
        rc, j, err = hook("check", str(cs), "--no-append")
        types = {d["type"] for d in (j or {"drift": []})["drift"]}
        ok(rc == 4 and "unregistered_pack" in types, "case-distinct packs are not merged (Demo vs demo)", "exit %s %s" % (rc, types))

        print("[lcd: cwd elsewhere, no bytecode, no writes outside the workspace]")
        lcd_home = td / "lcd-home"; lcd_home.mkdir(); canary = lcd_home / "canary"; canary.write_text("untouched")
        elsewhere = td / "elsewhere"; elsewhere.mkdir()
        ws = td / "lcd-ws"; materialize("stale_ref", ws)
        before_prod = {p: p.stat().st_mtime_ns for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        rc, j, err = hook("check", str(ws), "--no-append", env={"PYTHONDONTWRITEBYTECODE": "1", "HOME": str(lcd_home)}, cwd=str(elsewhere))
        ok(rc == 2, "lcd: hook works with cwd outside the workspace", err)
        ok(canary.read_text() == "untouched" and list(lcd_home.rglob("*")) == [canary], "lcd: no writes under HOME")
        # no new files under the product tree (except maybe nothing)
        new_prod = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p not in before_prod]
        pyc = [str(p.relative_to(ROOT)) for p in ROOT.rglob("__pycache__") if "hook" in p.parts or "tests" in p.parts]
        # hook sets dont_write_bytecode; still flag unexpected new product files
        ok(not new_prod, "lcd: no new files under the product dir", str(new_prod))

        print("[core in-process vs subprocess fallback]")
        w = td / "via"; materialize("stale_ref", w)
        r1, j1, _ = hook("check", str(w), "--no-append")
        r2, j2, err = hook("check", str(w), "--no-append", "--subprocess")
        t1 = {d["type"] for d in (j1 or {"drift": []})["drift"]}
        t2 = {d["type"] for d in (j2 or {"drift": []})["drift"]}
        ok(r1 == r2 == 2 and t1 == t2, "in-process and subprocess agree on stale_ref", "in=%s %s sub=%s %s %s" % (r1, t1, r2, t2, err))

        print("[policy override]")
        w = td / "pol"; materialize("unregistered_pack", w)
        (w / "policy.json").write_text(json.dumps({"tiers": {"unregistered_pack": {"tier": "route", "responsible": {"zone": "owner", "skill": "overridden"}}}}) + "\n")
        hook("check", str(w))
        hs = hub_tickets(w)
        ok(hs and hs[0]["responsible"].get("skill") == "overridden" and hs[0]["responsible"].get("zone") == "owner",
           "in-zone policy.json overrides responsible", str(hs[0]["responsible"] if hs else None))


        print("[usability: a first-time agent using only the CLI, from an empty folder]")
        fw = td / "fresh"; elsewhere2 = td / "somewhere-else"; elsewhere2.mkdir()
        step = lambda *a, **k: hook(*a, cwd=str(elsewhere2), **k)
        ok(step("init", str(fw), "--owner", "owner-a", "--agent", "agent-a")[0] == 0 and (fw / "host-index.json").exists() and (fw / "hub").is_dir(), "init: creates an empty workspace in one command")
        ok(step("init", str(fw))[0] == 0, "init: running it again is harmless")
        rc, j, err = step("install", str(fw), str(EX / "ok/packs/demo/1.0.0"))
        ok(rc == 0 and j["kind"] == "core" and "cap.example.outline.v1" in j["registered"], "install: copies the pack and registers every Core capability", err)
        rc, j, err = step("install", str(fw), str(EX / "ok/packs/demo/1.0.0"))
        ok(rc == 3 and "Fix:" in err, "install twice: refused with a fix hint", err)
        rc, j, err = step("open", str(fw), "--capability", "cap.example.outline.v1")
        ok(rc == 0 and j["id"] == "t-0001" and j["agent"] == "agent-a", "open: one command, ids and identities come from host-index.json", err)
        rc, j, err = step("open", str(fw), "--capability", "cap.nope.v1")
        ok(rc == 3 and "Fix:" in err and "install" in err, "open an unregistered capability: refused, names the fix", err)
        rc, j, err = step("check", str(fw))
        ok(rc == 0 and "PASS" in err, "check: exit 0 with a human-readable PASS line on stderr and JSON on stdout", err)
        shutil.copytree(EX / "cases/unregistered_pack/files/packs/spare", fw / "packs/spare")
        rc, j, err = step("check", str(fw))
        ok(rc == 4 and "ROUTED" in err and "hub ticket hub-" in err and "fix:" in err, "check with drift: exit 4, human summary names the hub ticket and the fix", err)
        hid = j["hub"][0]["id"]
        rc, j, err = step("status", str(fw))
        ok(rc == 0 and j and j["ok"] is True and hid in err and "claim:" in err and "to do:" in err and any(t["id"] == hid for t in j["hub"]),
           "status: JSON on stdout; stderr lists the open hub ticket with responsible, what to do, and the exact claim command", err)
        ok(step("close", str(fw), hid, "--by", "agent-a")[0] == 2, "close a hub ticket before fixing: refused (acceptance)")
        ok(step("claim", str(fw), hid, "--by", "agent-a")[0] == 0 and json.loads((fw / "hub" / (hid + ".json")).read_text())["agent"] == "agent-a", "claim: one command takes over a hub ticket")
        rc, j, err = step("close", str(fw), hid)
        ok(rc == 2 and "Fix:" in err and "still present" in err, "close refused: message says why and how to fix", err)
        shutil.rmtree(fw / "packs/spare")
        rc, j, err = step("close", str(fw), hid)
        ok(rc == 0, "close: succeeds after the drift key is gone", err)
        ok(step("close", str(fw), "t-0001")[0] == 0 and step("check", str(fw))[0] == 0, "close the worker ticket; check is clean")
        rc, j, err = step("append", str(fw), "nope", "--by", "x")
        ok(rc == 3 and "Known:" in err and "Fix:" in err, "unknown ticket: message lists the known ids", err)
        rc, j, err = step("append", str(fw), "t-0001", "--by", "stranger", "--note", "x")
        ok(rc == 2 and "claim" in err and "Fix:" in err, "non-writer: message names the claim command", err)
        # Core missing: one clear block, no noise
        cm = td / "nocore"; materialize(None, cm)
        rc, j, err = hook("check", str(cm), "--no-append", env={"CORE_PATH": "", "PYTHONPATH": ""})
        types = [d["type"] for d in (j or {"drift": []})["drift"]]
        ok(rc == 2 and types == ["core_missing"] and "CORE_PATH" in err, "Core not found: one block (core_missing) naming CORE_PATH/--core, nothing else", "%s %s %s" % (rc, types, err))
        rc, j, err = hook("check", str(cm), "--no-append", "--core", str(Path(harness.__file__).parent.parent), env={"CORE_PATH": ""})
        ok(rc == 0, "--core PATH works without the env var", err)
        rc, j, err = hook("check", str(td / "does-not-exist"))
        ok(rc == 3 and "init" in err, "check on a non-workspace: exit 3, says to run init", err)

        print("[method-only pack end-to-end (CLI)]")
        mw = td / "method"; hook("init", str(mw))
        mp = td / "note-src"; shutil.copytree(td / "method_pack_ok" / "packs/note/1.0.0", mp)
        rc, j, err = hook("install", str(mw), str(mp))
        ok(rc == 0 and j["kind"] == "method" and j["registered"] == ["note"], "install: a pack without a Core domain registers as kind=method", err)
        rc, j, err = hook("open", str(mw), "--capability", "note")
        ok(rc == 0, "open a ticket on a method pack", err)
        ok(hook("check", str(mw))[0] == 0, "check: method pack and its ticket are clean")
        ok(hook("close", str(mw), "t-0001")[0] == 0, "close the method-pack ticket")
        shutil.copytree(mp, td / "note-v2"); pj = json.loads((td / "note-v2/pack.json").read_text()); pj["version"] = "1.1.0"; (td / "note-v2/pack.json").write_text(json.dumps(pj))
        rc, j, err = hook("install", str(mw), str(td / "note-v2"))
        idxm = json.loads((mw / "host-index.json").read_text())
        ok(rc == 0 and set(idxm["capabilities"]) == {"note", "note@1.1.0"} and hook("check", str(mw))[0] == 0, "a second version installs alongside the first; no duplicate drift", err)

        print("[waiver and escalated-claim]")
        wv = td / "waive"; materialize("graph_gap_input", wv)
        (wv / "policy.json").write_text(json.dumps({"waive": ["graph_gap|packs/demo/1.0.0"]}))
        rc, j, err = hook("check", str(wv), "--no-append")
        ok(rc == 0 and j["waived"] == ["graph_gap|packs/demo/1.0.0"], "waive: an intended gap is listed as waived and passes", "%s %s" % (rc, j))
        es = td / "hub1"
        t = hub_tickets(es)[0] if hub_tickets(es) else None
        ok(t is not None and t["zone"] == "owner" and hook("claim", str(es), t["id"], "--by", "agent-a")[0] == 2, "escalated ticket cannot be claimed by an agent harness")

        optional = os.environ.get("PROFILES_DIR")
        if optional:
            print("[optional packs from PROFILES_DIR]")
            rw = td / "real"; hook("init", str(rw))
            packs = sorted(p for p in Path(optional).iterdir() if p.is_dir() and (p / "pack.json").is_file())
            ok(bool(packs), "PROFILES_DIR has at least one pack folder (pack.json)")
            for src in packs:
                files = [f for f in sorted(src.rglob("*")) if f.is_file()]
                before = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()
                rc, j, err = hook("install", str(rw), str(src))
                after = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()
                ok(rc == 0 and before == after, "optional pack %s installs; source unchanged" % src.name, err)
            rc, j, err = hook("check", str(rw))
            blocks = [d for d in (j or {"drift": []})["drift"] if d["severity"] == "block"]
            ok(rc in (0, 4) and not blocks, "optional packs: each installed; check has no block-level drift", "%s %s" % (rc, err))


        print("[scenarios: upgrade, hub auto-close, hook-held ticket, out-of-range Core]")
        # (c) two versions coexist; an open ticket stays on the old version; a drop-domain upgrade routes topology_changed
        up = td / "upgrade"; hook("init", str(up), "--owner", "owner-a", "--agent", "agent-a")
        hook("install", str(up), str(EX / "ok/packs/demo/1.0.0"))
        hook("open", str(up), "--capability", "cap.example.outline.v1", "--version", "1.0.0")
        v11 = td / "demo-1.1.0"; shutil.copytree(EX / "ok/packs/demo/1.0.0", v11)
        pj = json.loads((v11 / "pack.json").read_text()); pj["version"] = "1.1.0"; (v11 / "pack.json").write_text(json.dumps(pj))
        hook("install", str(up), str(v11))
        rc, j, err = hook("check", str(up))
        oldv = json.loads((up / "tickets/t-0001.json").read_text())["contract"]["version"]
        rc2, j2, _ = hook("open", str(up), "--capability", "cap.example.outline.v1", "--id", "t-0002")
        newv = (j2 or {}).get("contract", {}).get("version")
        ok(rc == 0 and oldv == "1.0.0" and newv == "1.1.0", "upgrade: old ticket stays on 1.0.0, open picks 1.1.0, check is clean", "%s %s %s" % (rc, oldv, newv))
        v12 = td / "demo-1.2.0"; v12.mkdir(); (v12 / "pack.json").write_text(json.dumps({"packId": "demo", "version": "1.2.0", "minimumCoreVersion": "0.3.5", "files": ["SKILL.md"]}))
        (v12 / "SKILL.md").write_text("# 1.2.0 dropped the domain\n")
        hook("install", str(up), str(v12))
        rc, j, err = hook("check", str(up))
        ok(rc == 4 and "topology_changed" in {d["type"] for d in (j or {"drift": []})["drift"]}, "upgrade that drops domain nodes routes topology_changed", err)

        # leftover hub tickets auto-close once the key is gone
        cyc = td / "cycle-close"; hook("init", str(cyc), "--owner", "owner-a", "--agent", "agent-a")
        hook("install", str(cyc), str(EX / "ok/packs/demo/1.0.0"))
        sp = td / "spare-src"; sp.mkdir(); (sp / "pack.json").write_text(json.dumps({"packId": "spare", "version": "1.0.0", "minimumCoreVersion": "0.3.5", "files": ["SKILL.md"]}))
        (sp / "SKILL.md").write_text("# spare\n"); hook("install", str(cyc), str(sp))
        (cyc / "packs/demo/1.0.0/SKILL.md").write_text("# demo\nuses packs/spare\n")
        (cyc / "packs/spare/1.0.0/SKILL.md").write_text("# spare\nuses packs/demo\n")
        rc, j, err = hook("check", str(cyc))
        n_hub = len(j.get("hub") or [])
        # close without claiming a hook-held ticket: message points at claim, not "have hook:route append"
        hid0 = (j.get("hub") or [{"id": "?"}])[0]["id"]
        rc_w, _, err_w = hook("close", str(cyc), hid0, "--by", "agent-a")
        fix = err_w.split("Fix:")[-1] if "Fix:" in err_w else ""
        ok(rc_w == 2 and "claim" in err_w and "Fix:" in err_w and "have 'hook:route'" not in err_w and "have hook:route" not in fix,
           "close a hook-held hub ticket: refused, Fix: is the claim command (not 'have hook:route append')", err_w)
        # fix all cross-refs, check auto-closes every sibling ticket
        (cyc / "packs/demo/1.0.0/SKILL.md").write_text("# demo\n")
        (cyc / "packs/spare/1.0.0/SKILL.md").write_text("# spare\n")
        rc, j, err = hook("check", str(cyc))
        left = [t for t in hub_tickets(cyc) if t.get("status") in ("open", "in_progress")]
        ok(rc == 0 and n_hub >= 2 and len(j.get("closed") or []) == n_hub and not left,
           "after the cycle is fixed, check auto-closes every related hub ticket", "n=%s closed=%s left=%s %s" % (n_hub, j.get("closed"), left, err))
        # --no-append does not auto-close
        (cyc / "packs/demo/1.0.0/SKILL.md").write_text("# demo\nuses packs/spare\n")
        hook("check", str(cyc))  # reopen
        (cyc / "packs/demo/1.0.0/SKILL.md").write_text("# demo\n")
        hook("check", str(cyc), "--no-append")
        still = [t for t in hub_tickets(cyc) if t.get("status") in ("open", "in_progress")]
        ok(still, "--no-append does not auto-close hub tickets", [t["id"] for t in still])

        # (f) Core out of range: a copied harness with a bumped _version
        fake = td / "core-040"; shutil.copytree(Path(harness.__file__).parent.parent, fake, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        vf = fake / "harness" / "_version.py"
        vf.write_text(vf.read_text().replace(_v.__version__, "0.4.0", 1) if _v.__version__ in vf.read_text() else vf.read_text() + '\n__version__ = "0.4.0"\n')
        ov = td / "oor"; hook("init", str(ov))
        rc_i, _, err_i = hook("install", str(ov), str(EX / "ok/packs/demo/1.0.0"), env={"CORE_PATH": str(fake), "PYTHONPATH": str(fake)})
        ok(rc_i == 0 and ("0.4.0" in err_i and "outside" in err_i), "install with out-of-range Core warns on stderr", err_i)
        rc, j, err = hook("check", str(ov), env={"CORE_PATH": str(fake), "PYTHONPATH": str(fake)})
        types = [d["type"] for d in (j or {"drift": []})["drift"]]
        ok(rc == 4 and types == ["core_out_of_range"], "check with Core 0.4.0 routes core_out_of_range only", "%s %s %s" % (rc, types, err))

        # install a core pack with Core missing: Fix names CORE_PATH / --core
        miss = td / "nocore-install"; hook("init", str(miss))
        rc, j, err = hook("install", str(miss), str(EX / "ok/packs/demo/1.0.0"), env={"CORE_PATH": "", "PYTHONPATH": ""})
        ok(rc == 3 and "CORE_PATH" in err and "--core" in err and "hook check after" not in err,
           "install a core pack without Core: exit 3, Fix names CORE_PATH/--core", err)


        print("[close respects check blocks; optional acceptance evidence]")
        # external-tester case 1: same pack, same change; unmarked ticket closes, required ticket does not without evidence
        accw = td / "accept"; hook("init", str(accw), "--owner", "owner-a", "--agent", "agent-a")
        hook("install", str(accw), str(EX / "ok/packs/demo/1.0.0"))
        hook("open", str(accw), "--capability", "cap.example.outline.v1", "--id", "t-plain")
        hook("open", str(accw), "--capability", "cap.example.outline.v1", "--id", "t-acc", "--acceptance")
        hook("open", str(accw), "--capability", "cap.example.outline.v1", "--id", "t-decl", "--acceptance", "--evidence", "artifacts/out.md")
        rc, j, err = hook("close", str(accw), "t-plain", "--by", "agent-a")
        ok(rc == 0 and (j or {}).get("status") == "done", "unmarked ticket closes as done (flow close only)", err)
        rc, j, err = hook("close", str(accw), "t-acc", "--by", "agent-a")
        ok(rc == 2 and "Fix:" in err and json.loads((accw / "tickets/t-acc.json").read_text())["status"] != "done",
           "acceptance-required ticket without evidence: close refused, status unchanged", err)
        rc, j, err = hook("close", str(accw), "t-acc", "--by", "agent-a", "--evidence", "artifacts/missing.md")
        ok(rc == 2, " --evidence of a path that does not exist is refused", err)
        (accw / "artifacts").mkdir(); (accw / "artifacts/out.md").write_text("ok\n")
        rc, j, err = hook("close", str(accw), "t-acc", "--by", "agent-a", "--evidence", "artifacts/out.md")
        row = json.loads((accw / "tickets/t-acc.json").read_text())["log"][-1]
        ok(rc == 0 and j.get("evidence") == ["artifacts/out.md"] and row.get("evidence") == ["artifacts/out.md"],
           "acceptance-required ticket closes once an existing --evidence path is recorded", err)
        rc, j, err = hook("close", str(accw), "t-decl", "--by", "agent-a")
        ok(rc == 0 and "artifacts/out.md" in (j.get("evidence") or []),
           "declared evidence path that exists is enough (no extra --evidence needed)", err)
        hook("open", str(accw), "--capability", "cap.example.outline.v1", "--id", "t-can", "--acceptance")
        rc, j, err = hook("append", str(accw), "t-can", "--by", "agent-a", "--status", "cancelled", "--note", "abandon")
        ok(rc == 0 and j["status"] == "cancelled", "cancelled does not require acceptance evidence", err)

        # external-tester case 2: no Core — check blocks, close to done must also refuse
        nc = td / "nocore-close"; hook("init", str(nc), "--agent", "agent-a")
        hook("install", str(nc), str(EX / "ok/packs/demo/1.0.0"))
        hook("open", str(nc), "--capability", "cap.example.outline.v1")
        env_none = {"CORE_PATH": "", "PYTHONPATH": ""}
        rc, j, err = hook("check", str(nc), "--no-append", env=env_none)
        types = [d["type"] for d in (j or {"drift": []})["drift"]]
        ok(rc == 2 and "core_missing" in types, "no Core: check blocks", err)
        rc, j, err = hook("close", str(nc), "t-0001", "--by", "agent-a", env=env_none)
        st = json.loads((nc / "tickets/t-0001.json").read_text())["status"]
        ok(rc == 2 and "core_missing" in err and "Fix:" in err and st != "done",
           "no Core: close to done is refused and the ticket stays open", "%s %s %s" % (rc, st, err))
        rc, j, err = hook("append", str(nc), "t-0001", "--by", "agent-a", "--status", "cancelled", "--note", "stop", env=env_none)
        ok(rc == 0 and j["status"] == "cancelled", "no Core: cancelled is still allowed (not claiming the work is done)", err)

        # route-tier must not stop a worker close
        rt = td / "route-close"; hook("init", str(rt), "--agent", "agent-a")
        hook("install", str(rt), str(EX / "ok/packs/demo/1.0.0"))
        hook("open", str(rt), "--capability", "cap.example.outline.v1")
        shutil.copytree(EX / "cases/unregistered_pack/files/packs/spare", rt / "packs/spare")
        rc, j, err = hook("check", str(rt))
        ok(rc == 4, "leftover unregistered pack routes", err)
        rc, j, err = hook("close", str(rt), "t-0001", "--by", "agent-a")
        ok(rc == 0, "route-tier drift does not stop closing a worker ticket", err)

        print("[0.8.3: first-time-reader findings]")
        env_none = {"CORE_PATH": "", "PYTHONPATH": ""}
        rd = lambda w, t: json.loads((w / ("tickets" if not t.startswith("hub-") else "hub") / (t + ".json")).read_text("utf-8"))
        # F1 method-only workspace needs no Core
        mo = td / "f1"; hook("init", str(mo), "--agent", "agent-a")
        hook("install", str(mo), str(td / "note-src"), env=env_none)
        hook("open", str(mo), "--capability", "note", "--id", "t-m", env=env_none)
        hook("open", str(mo), "--capability", "note", "--id", "t-ma", "--acceptance", env=env_none)
        rc, j, err = hook("check", str(mo), env=env_none)
        ok(rc == 0 and not any(d["type"] == "core_missing" for d in j["drift"]), "F1 method-only workspace: check passes with no Core installed", err)
        rc, j, err = hook("close", str(mo), "t-m", env=env_none)
        ok(rc == 0 and j["status"] == "done", "F1 method-only workspace: close works with no Core", err)
        rc, j, err = hook("close", str(mo), "t-ma", env=env_none)
        ok(rc == 2 and "evidence" in err and "core_missing" not in err, "F1 method-only: acceptance still enforced without Core", err)
        (mo / "out").mkdir(); (mo / "out/r.md").write_text("x\n")
        rc, j, err = hook("close", str(mo), "t-ma", "--evidence", "out/r.md", env=env_none)
        ok(rc == 0 and rd(mo, "t-ma")["log"][-1]["evidence"] == ["out/r.md"], "F1 method-only: close with evidence works without Core", err)
        hook("install", str(mo), str(EX / "ok/packs/demo/1.0.0"), "--core", str(Path(harness.__file__).parent.parent))
        rc, j, err = hook("check", str(mo), "--no-append", env=env_none)
        ok(rc == 2 and any(d["type"] == "core_missing" for d in j["drift"]), "F1 a Core pack added to the same workspace brings back the Core requirement", err)

        # F2 every refusal reason together
        mr = td / "f2"; hook("init", str(mr), "--agent", "agent-a")
        hook("install", str(mr), str(EX / "ok/packs/demo/1.0.0"), "--core", str(Path(harness.__file__).parent.parent))
        hook("open", str(mr), "--capability", "cap.example.outline.v1", "--acceptance", "--evidence", "out/result.md")
        rc, j, err = hook("close", str(mr), "t-0001", env=env_none)
        rs = (j or {}).get("reasons") or []
        ok(rc == 2 and len(rs) >= 2 and all(r.get("fix") for r in rs), "F2 close lists block drift AND missing evidence together, each with a fix", "%s %s" % (rc, j))
        ok("core_missing" in err and "out/result.md" in err and err.count("Fix:") >= 2, "F2 stderr names both reasons and has a Fix per reason", err)
        ok(rd(mr, "t-0001")["status"] != "done", "F2 refused close leaves the ticket not done")

        # F3 claim = explicit takeover
        tk = td / "f3"; hook("init", str(tk), "--owner", "owner-a", "--agent", "agent-a")
        hook("install", str(tk), str(td / "note-src"), env=env_none)
        hook("open", str(tk), "--capability", "note", env=env_none)
        rc, j, err = hook("append", str(tk), "t-0001", "--by", "agent-b", "--note", "x", env=env_none)
        i1, i2 = err.find("hand"), err.find("claim")
        ok(rc == 2 and 0 <= i1 < i2 and "agent-a" in err, "F3 wrong writer: Fix lists handoff by the current writer first, claim second", err)
        rc, j, err = hook("claim", str(tk), "t-0001", "--by", "agent-b", env=env_none)
        last = rd(tk, "t-0001")["log"][-1]
        ok(rc == 0 and rd(tk, "t-0001")["agent"] == "agent-b" and "takeover from agent-a" in last["note"], "F3 claim takes over and logs 'takeover from agent-a'", err)
        ok(hook("append", str(tk), "t-0001", "--by", "agent-a", "--note", "late", env=env_none)[0] == 2, "F3 the previous writer is refused after a takeover")
        ok(hook("check", str(tk), env=env_none)[0] == 0, "F3 check is clean after a takeover")
        ok(hook("claim", str(tk), "t-0001", "--by", "owner-a", env=env_none)[0] == 0 and rd(tk, "t-0001")["agent"] == "owner-a", "F3 owner can claim any ticket")
        es3 = td / "hub1"
        et = hub_tickets(es3)[0]
        ok(hook("claim", str(es3), et["id"], "--by", "agent-a")[0] == 2, "F3 zone=owner ticket: non-owner claim refused")
        rc, j, err = hook("claim", str(es3), et["id"], "--by", json.loads((es3 / "host-index.json").read_text())["owner"])
        ok(rc == 0, "F3 zone=owner ticket: the owner can claim", err)

        # F4 tamper detection
        def fresh(name):
            w = td / name; hook("init", str(w), "--agent", "agent-a"); hook("install", str(w), str(td / "note-src"), env=env_none)
            hook("open", str(w), "--capability", "note", env=env_none)
            hook("append", str(w), "t-0001", "--by", "agent-a", "--status", "in_progress", "--note", "a", env=env_none)
            hook("append", str(w), "t-0001", "--by", "agent-a", "--note", "b", env=env_none)
            return w
        def types_of(w):
            rc, j, err = hook("check", str(w), "--no-append", env=env_none)
            return rc, [d["type"] for d in j["drift"]]
        w = fresh("f4a"); ok(types_of(w) == (0, []), "F4 legit CLI sequence: no tamper drift")
        f = w / "tickets/t-0001.json"; t = json.loads(f.read_text()); t["status"] = "done"; f.write_text(json.dumps(t))
        rc, ty = types_of(w); ok(rc == 2 and "log_tampered" in ty, "F4a top-level status edited to done: log_tampered", "%s %s" % (rc, ty))
        w = fresh("f4b"); f = w / "tickets/t-0001.json"; t = json.loads(f.read_text()); t["log"].pop(); t["status"] = t["log"][-1]["status"]; f.write_text(json.dumps(t))
        rc, ty = types_of(w); ok(rc == 2 and "log_tampered" in ty, "F4b last log row deleted (chain still valid): caught by the head hash", "%s %s" % (rc, ty))
        w = fresh("f4c"); f = w / "tickets/t-0001.json"; t = json.loads(f.read_text()); t["agent"] = "agent-z"; f.write_text(json.dumps(t))
        rc, ty = types_of(w); ok(rc == 2, "F4c top-level agent edited: blocked", "%s %s" % (rc, ty))
        w = fresh("f4d"); f = w / "tickets/t-0001.json"; t = json.loads(f.read_text()); t.pop("head"); f.write_text(json.dumps(t))
        ok(types_of(w) == (0, []), "F4d legacy ticket without head still passes")
        rc, j, err = hook("append", str(w), "t-0001", "--by", "agent-a", "--note", "c", env=env_none)
        ok(rc == 0 and "head" in rd(w, "t-0001"), "F4d the next append adds the head", err)

        # F5 consistent errors
        bad = td / "f5"; hook("init", str(bad), "--agent", "agent-a")
        (td / "emptydir").mkdir(); (td / "afile").write_text("x"); (td / "badjson").mkdir(); (td / "badjson/pack.json").write_text("{nope")
        cases = {
            "unknown ticket": (["append", str(bad), "zzz", "--by", "x"], 3),
            "nonexistent pack path": (["install", str(bad), str(td / "nope-dir")], 3),
            "pack path is a file": (["install", str(bad), str(td / "afile")], 3),
            "dir without pack.json": (["install", str(bad), str(td / "emptydir")], 3),
            "invalid pack.json": (["install", str(bad), str(td / "badjson")], 3),
            "unregistered capability": (["open", str(bad), "--capability", "cap.zzz"], 3),
            "unknown command": (["frobnicate", str(bad)], 3),
            "close --status": (["close", str(bad), "t-0001", "--status", "cancelled"], 3),
            "unknown flag": (["check", str(bad), "--wat"], 3),
            "missing positional": (["close"], 3),
            "non-workspace": (["check", str(td / "no-ws")], 3),
        }
        msgs = {}
        for name, (a, want) in cases.items():
            rc, j, err = hook(*a, env=env_none)
            msgs[name] = (j or {}).get("error")
            ok(rc == want and j and j.get("ok") is False and j.get("rc") == want and j.get("error") and j.get("fix") and "Fix:" in err,
               "F5 error JSON on stdout + Fix: on stderr: " + name, "%s %s %s" % (rc, j, err))
        ok(len({msgs[k] for k in ("nonexistent pack path", "pack path is a file", "dir without pack.json", "invalid pack.json")}) == 4, "F5 nonexistent path, file, dir without pack.json, invalid JSON all get distinct messages")
        ok("append" in (hook("close", str(bad), "t-0001", "--status", "cancelled")[1] or {}).get("fix", "") and "cancelled" in (hook("close", str(bad), "t-0001", "--status", "cancelled")[1] or {}).get("fix", ""), "F5 close --status points to append --status cancelled")
        ok("JSON" in (msgs["invalid pack.json"] or ""), "F5 invalid pack.json error says it is not valid JSON")
        rc, j, err = hook("check", str(bad)); ok(j and j.get("ok") is True and "rc" in j, "F5 success outputs carry ok:true and rc")
        # Fix commands use the invoked hook path
        e = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for a in (["append", str(tk), "t-0001", "--by", "agent-c"], ["append", str(bad), "zzz"], ["open", str(bad), "--capability", "cap.zzz"]):
            p = subprocess.run([sys.executable, ROOT.name + "/hook", *a], capture_output=True, text=True, encoding="utf-8", env=e, cwd=str(ROOT.parent))
            ok("python hook " not in p.stderr + p.stdout and ROOT.name + "/hook" in p.stderr, "F5 Fix command shows the path actually invoked (not a bare 'python hook')", p.stderr)

        # F6 docs agree with the code
        readme = (ROOT / "README.md").read_text("utf-8"); skill = (ROOT / "SKILL.md").read_text("utf-8"); proto = (ROOT / "PROTOCOL.md").read_text("utf-8")
        ok("append W T --status cancelled" in readme and "--status cancelled" in skill and "--status cancelled" in proto, "F6 README/SKILL/PROTOCOL all say cancel = append --status cancelled")
        ok(all(z in readme and z in skill and z in proto for z in ("worker", "hub", "owner")), "F6 zone values documented in all three")
        ok("writer_id" in readme and "--by" in readme and "writer_id" in proto and "writer_id" in skill, "F6 writer_id vs agent and the --by default are documented")
        ok(all("takeover" in x for x in (readme, skill, proto)), "F6 claim = takeover documented in all three")
        ok("declare" in readme.lower() and "declare" in skill.lower() and "宣告" in proto, "F6 evidence: declare at open, pass at close only if undeclared (all three)")
        ok((ROOT / "PACKS.md").exists() and "nodes.json" in (ROOT / "PACKS.md").read_text("utf-8") and "method_ref" in (ROOT / "PACKS.md").read_text("utf-8"), "F6 PACKS.md shows domain layout, nodes.json and method_ref")
        ok("not detected" in readme and "不是防惡意" in proto, "F6 tamper scope stated honestly")

        # F7 slim distribution
        dist = td / "dist"
        p = subprocess.run([sys.executable, str(ROOT / "tools/build_dist.py"), "--out", str(dist)], capture_output=True, text=True, encoding="utf-8", env=e)
        info = json.loads(p.stdout) if p.returncode == 0 else {}
        import zipfile
        if info:
            sl = zipfile.ZipFile(info["slim"]); names = sl.namelist(); fu = zipfile.ZipFile(info["full"])
            nm = PRODUCT["NAME"]
            ok(len(names) < 100 and info["slim_files"] == len(names), "F7 slim zip has fewer than 100 files (%d)" % len(names))
            ok(Path(info["slim"]).name == "%s-slim-%s.zip" % (nm, PRODUCT["version"]) and Path(info["full"]).name == "%s-%s.zip" % (nm, PRODUCT["version"]), "F7 zip names come from product.json")
            ok(any(n.endswith("/SKILL.md") and n.count("/") == 1 for n in names) and not any("/tests/" in n for n in names) and len(fu.namelist()) > len(names), "F7 slim has SKILL.md and no tests; full zip is larger")
            sx = td / "slimx"; sl.extractall(sx); root = next(sx.iterdir())
            sw = td / "slimws"
            steps = [(["init", str(sw), "--agent", "agent-a"], 0), (["install", str(sw), str(root / "examples/ok/packs/demo/1.0.0")], 0),
                     (["open", str(sw), "--capability", "cap.example.outline.v1"], 0), (["check", str(sw)], 0), (["close", str(sw), "t-0001"], 0)]
            res = [hook(*a, root=root)[0] for a, _ in steps]
            ok(res == [w_ for _, w_ in steps], "F7 the slim zip runs the 5-command flow on its own example", str(res))
        else:
            ok(False, "F7 build_dist.py runs", p.stderr)

        print("[0.9: stages, evidence shapes, soft roles, show]")
        env9 = {"CORE_PATH": "", "PYTHONPATH": "", "LOOM_AGENT": ""}
        def H9(*a, agent=None):
            return hook(*a, env={**env9, "LOOM_AGENT": agent or ""})
        sp = td / "staged-src"; sp.mkdir()
        (sp / "pack.json").write_text(json.dumps({"packId": "staged", "version": "1.0.0", "minimumCoreVersion": "0.3.5", "files": ["SKILL.md", "pack.json"],
            "roles": {"doer": "does the work", "reviewer": "checks it independently"},
            "stages": [{"stage_id": "gather", "role": "doer", "evidence": ["out/a.txt"]},
                       {"stage_id": "polish", "role": "doer", "optional": True},
                       {"stage_id": "write", "role": "doer", "evidence": [{"path": "out/c.md", "shape": {"headings": ["Numbers", "Caveats"], "min_lines": 4}}]},
                       {"stage_id": "review", "role": "reviewer", "evidence": [{"path": "out/r.md", "shape": {"verdict": {"words": ["AGREE", "DISAGREE"], "min": 3}, "headings": ["Conclusion"]}}]}]}))
        (sp / "SKILL.md").write_text("# staged\n\n## gather\nCollect raw data into out/a.txt.\n\n## write\nWrite out/c.md.\n\n## review\nRecheck every number; one AGREE/DISAGREE line each.\n")
        s9 = td / "s9"; H9("init", str(s9), "--owner", "boss", "--agent", "alice"); H9("install", str(s9), str(sp))
        rc, j, err = H9("open", str(s9), "--capability", "staged", "--by", "alice", "--acceptance", "--evidence", "out/r.md")
        t9 = lambda: json.loads((s9 / "tickets/t-0001.json").read_text("utf-8"))
        ok(rc == 0 and j.get("stage") == "gather" and t9()["log"][0]["by"] == "alice" and t9()["log"][0].get("stage") == "gather", "0.9 open --by: row 1 is by the opener (not the owner) and starts at the first stage", err)
        ok("show" in err and "--stage write" not in err and "--stage polish" in err and "check" not in err.split("acceptance")[-1] and "--stage review --handoff-to" in err, "0.9 open hint: show + next stage + reviewer handoff, no 'check && close' for acceptance tickets", err)
        rc, j, err = H9("open", str(s9), "--capability", "staged", "--id", "t-x", agent="carol")
        tx = json.loads((s9 / "tickets/t-x.json").read_text("utf-8"))
        ok(rc == 0 and tx["log"][0]["by"] == "carol" and tx["agent"] == "carol", "0.9 open uses LOOM_AGENT as the opener and holder", err)
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "write", agent="alice")
        ok(rc == 2 and "out/a.txt" in err and len(j["reasons"]) == 1, "0.9 gate: leaving gather needs its evidence (optional polish may be skipped)", err)
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "review", agent="alice")
        ok(rc == 2 and any("stage order" in r["error"] for r in j["reasons"]), "0.9 order: skipping a non-optional stage is refused", err)
        (s9 / "out").mkdir(); (s9 / "out/a.txt").write_text("data\n")
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "write", "--note", "gathered", agent="alice")
        ok(rc == 0 and j["stage"] == "write" and t9()["status"] == "in_progress", "0.9 advance: gate passes, optional stage skipped, status in_progress", err)
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "gather", "--note", "rework", agent="alice")
        ok(rc == 0 and j["stage"] == "gather", "0.9 going back to an earlier stage (rework) is allowed", err)
        H9("append", str(s9), "t-0001", "--stage", "write", agent="alice")
        (s9 / "out/c.md").write_text("draft\n")
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "review", "--handoff-to", "bob", agent="alice")
        ok(rc == 2 and "shape" in err and "Numbers" in err, "0.9 shape: a hollow c.md fails the write gate (headings, min_lines)", err)
        (s9 / "out/c.md").write_text("# Numbers\n1\n2\n# Caveats\nnone checked\n")
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "review", agent="alice")
        ok(rc == 2 and "role" in err, "0.9 role: a doer cannot enter the reviewer stage without handing off", err)
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "review", "--handoff-to", "alice", agent="alice")
        ok(rc == 2 and "cannot be the reviewer" in err, "0.9 role: handing the review to a doer is refused", err)
        rc, j, err = H9("append", str(s9), "t-0001", "--stage", "review", "--handoff-to", "bobb", "--note", "check every number in out/c.md", agent="alice")
        ok(rc == 0 and not j.get("warnings") and t9()["agent"] == "bobb" and "bobb" in json.loads((s9 / "host-index.json").read_text())["agents"] and t9()["log"][-1].get("agent_registered") == "bobb", "0.9.1 handoff to a new name: no false warning, agent registered in host-index and on the log row", err)
        rc, j, err = H9("claim", str(s9), "t-0001", agent="bob")
        ok(rc == 0 and t9()["agent"] == "bob", "0.9 typo recovered by an explicit takeover", err)
        rc, j, err = H9("show", str(s9), "t-0001", agent="bob")
        ev = {e["path"]: e for e in j["evidence"]}
        ok(rc == 0 and j["stage"] == "review" and j["handoff"]["note"] == "check every number in out/c.md" and "Recheck every number" in (j["method"]["stage_section"] or "")
           and ev["out/r.md"]["ok"] is False and ev["out/c.md"]["ok"] is True and j["doers"] == ["alice"], "0.9 show: stage, handoff instructions, evidence status and the stage's method section, without reading JSON", err)
        ok("handoff instructions" in err and "---- method for stage review" in err and "[--] out/r.md" in err, "0.9 show: human text has the same content", err)
        rc, j, err = H9("status", str(s9))
        st9 = {x["id"]: x for x in j["tickets"]}
        ok(st9["t-0001"]["latest_note"] == "check every number in out/c.md" and st9["t-0001"]["stage"] == "review" and "latest note:" in err, "0.9 status shows stage and latest note", err)
        (s9 / "out/r.md").write_text("AGREE\n")
        rc, j, err = H9("close", str(s9), "t-0001", agent="bob")
        ok(rc == 2 and "verdict" in err and "Conclusion" in err and t9()["status"] != "done", "0.9 hollow review (one word) is refused when a shape is declared", err)
        rc, j, err = H9("close", str(s9), "t-0001")
        ok(rc == 2 and "explicit identity" in err, "0.9 reviewer stage: an assumed identity (no --by, no LOOM_AGENT) is refused", err)
        rc, j, err = H9("claim", str(s9), "t-0001", agent="alice")
        (s9 / "out/r.md").write_text("# Review\nn1 AGREE\nn2 AGREE\nn3 DISAGREE 5 vs 6\n# Conclusion\nok\n")
        rc, j, err = H9("close", str(s9), "t-0001", agent="alice")
        ok(rc == 2 and "role" in err and t9()["status"] != "done", "0.9 reviewer == doer: a doer who takes the ticket over still cannot close the review", err)
        H9("claim", str(s9), "t-0001", agent="bob")
        rc, j, err = H9("close", str(s9), "t-0001", agent="bob")
        ok(rc == 0 and t9()["status"] == "done" and t9()["log"][-1]["evidence"] == ["out/r.md"], "0.9 a real review closes; evidence recorded", err)
        ok(H9("check", str(s9))[0] == 0, "0.9 check clean after the staged flow")
        try:
            jsonschema.validate(t9(), json.loads((ROOT / "schemas/ticket.schema.json").read_text("utf-8"))); ok(True, "0.9 staged ticket validates against the ticket schema")
        except jsonschema.ValidationError as x: ok(False, "0.9 staged ticket validates against the ticket schema", str(x))
        # --by default = ticket agent (marked), and LOOM_AGENT
        rc, j, err = H9("append", str(s9), "t-x", "--note", "no identity given")
        ok(rc == 0 and json.loads((s9 / "tickets/t-x.json").read_text())["log"][-1].get("by_default") is True and "LOOM_AGENT" in err, "0.9 no --by/LOOM_AGENT: written as the ticket's agent, marked by_default, with a note", err)
        rc, j, err = H9("append", str(s9), "t-x", "--note", "x", agent="mallory")
        ok(rc == 2, "0.9 LOOM_AGENT identity is checked against the writer", err)
        rc, j, err = H9("init", str(s9), "--agent", "dave")
        ok(rc == 0 and "dave" in json.loads((s9 / "host-index.json").read_text())["agents"], "0.9 init --agent on an existing workspace adds to the agents list", err)
        rc, j, err = H9("append", str(s9), "t-x", "--handoff-to", "dave", agent="carol")
        ok(rc == 0 and not j.get("warnings"), "0.9 handoff to a listed agent: no warning", err)
        # tampered logs: stage skip / reviewer==doer written by hand
        import hashlib as _hl
        def rechain(t):
            prev = None
            for e in t["log"]:
                e["prev"] = prev; e.pop("hash", None); e["hash"] = _hl.sha256(json.dumps({k: v for k, v in e.items() if k != "hash"}, sort_keys=True).encode()).hexdigest(); prev = e["hash"]
            t["head"] = {"hash": prev, "n": len(t["log"])}; return t
        for name, edit in (("skip", lambda t: [e.update(stage="review") for e in t["log"] if e.get("stage") == "write"]),
                           ("doer-review", lambda t: t["log"][-1].update(by="alice"))):
            w9 = td / ("s9-" + name); shutil.copytree(s9, w9)
            f9 = w9 / "tickets/t-0001.json"; t = json.loads(f9.read_text()); edit(t)
            if name == "doer-review": t["agent"] = "alice"; t["log"][-2]["handoff_to"] = "alice" if t["log"][-2].get("handoff_to") else t["log"][-2].get("handoff_to")
            f9.write_text(json.dumps(rechain(t)))
            rc, j, err = H9("check", str(w9), "--no-append")
            ok(rc == 2 and "stage_violation" in [d["type"] for d in j["drift"]], "0.9 check: hand-written stage log (%s) is a stage_violation block" % name, err)
        # bad declarations and --stage without stages
        bp = td / "badstages"; shutil.copytree(sp, bp); m = json.loads((bp / "pack.json").read_text()); m["packId"] = "badstages"
        m["stages"].append({"stage_id": "gather", "evidence": [{"path": "x", "shape": {"wordcount": 3}}]}); (bp / "pack.json").write_text(json.dumps(m))
        bw = td / "s9-bad"; H9("init", str(bw), "--agent", "alice"); H9("install", str(bw), str(bp))
        rc, j, err = H9("check", str(bw), "--no-append")
        ok(rc == 4 and {"pack_stages_invalid"} <= {d["type"] for d in j["drift"]} and "duplicate" in err and "wordcount" in err, "0.9 bad stages declaration routes pack_stages_invalid (duplicate id, unknown shape key)", err)
        rc, j, err = H9("append", str(mo), "t-m2" if False else "t-m", "--stage", "x", "--by", "agent-a")
        ok(rc in (2, 3) and j and j["ok"] is False, "0.9 --stage on a ticket whose pack has no stages: error JSON", err)

        docs9 = {n: (ROOT / n).read_text("utf-8") for n in ("README.md", "SKILL.md", "PROTOCOL.md", "PACKS.md")}
        ok(all("LOOM_AGENT" in docs9[n] for n in ("README.md", "SKILL.md", "PROTOCOL.md")) and all("show" in docs9[n] for n in docs9), "0.9 docs: LOOM_AGENT identity and show documented")
        ok("Single-source rule" in docs9["README.md"] and "Single source" in docs9["SKILL.md"] and "單一正本" in docs9["PROTOCOL.md"], "0.9 docs: ticket = single source, chat only points to it")
        ok("Source system (Core + host)" in docs9["README.md"] and "來源系統（Core＋host）" in docs9["PROTOCOL.md"], "0.9 docs: working-mode matrix vs the source system")
        ok(all(k in docs9["PACKS.md"] for k in ("stage_id", "optional", "min_lines", "headings", "patterns", "verdict")), "0.9 PACKS.md documents stages and every shape key")
        ok((EX / "staged_pack/pack.json").exists() and hook("check", str(s9))[0] == 0, "0.9 staged example pack ships")
        print("[0.9.1: generic packs (kinds), folder shape, review spec, agent registry, verdict keys]")
        sys.path.insert(0, str(ROOT / "hook")); import stages as ST
        RB = EX / "research_brief"
        def sha(d): return hashlib.sha256(b"".join(f.read_bytes() for f in sorted(Path(d).rglob("*")) if f.is_file())).hexdigest()
        # folder shape semantics (documented): exists, is a folder, >= min_files files (default 1), dot-files do not count
        fx = td / "fx"; (fx / "d").mkdir(parents=True); (fx / "f.txt").write_text("x"); ex_ = lambda w, x: (w / x).exists()
        ev = lambda path, sh: ST.evidence_status(fx, path, sh, ex_)
        ok(ev("d", {"folder": True})[0] is False and "0 file" in ev("d", {"folder": {}})[1], "0.9.1 folder shape: an empty folder fails")
        (fx / "d/.gitkeep").write_text(""); ok(ev("d", {"folder": {"min_files": 1}})[0] is False, "0.9.1 folder shape: a dot-file does not count")
        (fx / "d/a.csv").write_text("1"); ok(ev("d", {"folder": True})[0] is True and ev("d", {"folder": {"min_files": 2}})[0] is False, "0.9.1 folder shape: default min_files 1; min_files 2 needs two")
        (fx / "d/sub").mkdir(); (fx / "d/sub/b.csv").write_text("2"); ok(ev("d", {"folder": {"min_files": 2}})[0] is True, "0.9.1 folder shape: files are counted recursively")
        ok(ev("f.txt", {"folder": True})[0] is False and "folder" in ev("f.txt", {"folder": True})[1], "0.9.1 folder shape on a file: refused")
        ok(ev("d", {"min_lines": 1})[0] is False and "is a folder" in ev("d", {"min_lines": 1})[1], "0.9.1 a file shape on a folder is refused (no dummy min_lines trick)")
        ok(ev("d", None)[0] is True and ev("nope", {"folder": True})[1] == "missing", "0.9.1 no shape: a folder just has to exist")
        # verdict keys: 'key: AGREE|DISAGREE'
        (fx / "m.json").write_text(json.dumps({"mean": 1, "n": 2}))
        vs = {"verdict": {"words": ["AGREE", "DISAGREE"], "min": 2, "keys_from": "m.json"}}
        good = "# Review\nmean: AGREE mine=1\n- n: DISAGREE mine=3\n## Conclusion\nAGREE overall except n\n"
        ok(ST.check_shape(good, vs, fx) == [], "0.9.1 verdict keys_from metrics file: every top-level key covered; prose lines with the word are ignored")
        ok(any("key(s) ['n']" in f for f in ST.check_shape("mean: AGREE\nAGREE everything\nAGREE really\n", vs, fx)), "0.9.1 verdict keys: a missing key is named")
        ok(any("not declared keys" in f and "bogus" in f for f in ST.check_shape(good + "bogus: AGREE\n", vs, fx)), "0.9.1 verdict keys: a line for an undeclared key is refused")
        ok(ST.check_shape("`mean`: **AGREE**\n1. n: AGREE\n", {"verdict": {"min": 2, "keys": ["mean", "n"]}}, fx) == [], "0.9.1 verdict keys: declared list, markdown decoration and numbering tolerated")
        ok(any("keys_from" in f for f in ST.check_shape(good, {"verdict": {"keys_from": "nope.json"}}, fx)), "0.9.1 verdict keys_from: a missing file is a shape failure, not a crash")
        # generic pack: the example ships, installs unchanged, two different tasks bind their own paths
        ok((RB / "pack.json").exists() and (RB / "SKILL.md").exists(), "0.9.1 research-brief ships as a generic example pack")
        g = td / "g1"; H9("init", str(g), "--owner", "boss", "--agent", "alice"); rc, j, err = H9("install", str(g), str(RB))
        before_pack = sha(g / "packs/research-brief/1.0.0")
        ok(rc == 0 and before_pack == sha(RB), "0.9.1 generic pack installs byte-identical", err)
        rc, j, err = H9("open", str(g), "--capability", "research-brief", "--by", "alice", "--acceptance", "--bind", "data=out/raw-coffee", "--bind", "brief=out/report-coffee.md")
        gt = lambda tid="t-0001": json.loads((g / ("tickets/%s.json" % tid)).read_text("utf-8"))
        ok(rc == 0 and gt()["log"][0].get("bind") == {"data": "out/raw-coffee", "brief": "out/report-coffee.md"} and "evidence kinds" in err and "out/raw-coffee" in err, "0.9.1 open --bind: task paths recorded on the first log row and listed", err)
        ok("&& python" not in err and "check &&" not in err and "the reviewer closes it" in err, "0.9.1 open --acceptance on a staged pack: the next hint no longer says check && close", err)
        nw0 = td / "acc-nostage"; H9("init", str(nw0), "--agent", "alice"); H9("install", str(nw0), str(td / "note-src"))
        rc, j, err = H9("open", str(nw0), "--capability", "note", "--by", "alice", "--acceptance", "--evidence", "out/r.md")
        ok(rc == 0 and "check &&" not in err and "&& python" not in err and "hand it to the reviewer" in err and "next: do the work" not in err, "0.9.1 open --acceptance on an unstaged pack: no 'check && close' hint, says to hand it to the reviewer", err)
        rc, j, err = H9("open", str(g), "--capability", "research-brief", "--by", "alice", "--id", "t-0002")
        ok(rc == 0 and "out/data (default)" in err and gt("t-0002")["log"][0].get("bind") is None, "0.9.1 open without --bind: pack defaults, no pack edit", err)
        rc, j, err = H9("open", str(g), "--capability", "research-brief", "--bind", "nope=x", "--id", "t-0003")
        ok(rc == 3 and j and j["ok"] is False and "nope" in err and "Fix:" in err and not (g / "tickets/t-0003.json").exists(), "0.9.1 open --bind with an undeclared kind: refused with the kind list", err)
        rc, j, err = H9("open", str(g), "--capability", "research-brief", "--bind", "data=../x", "--id", "t-0003")
        ok(rc == 3 and "relative" in err, "0.9.1 --bind refuses a path that leaves the workspace", err)
        rc, j, err = H9("append", str(g), "t-0001", "--stage", "compute", "--by", "alice")
        ok(rc == 2 and "out/raw-coffee" in err, "0.9.1 stage gate checks the ticket's bound path, not the pack default", err)
        (g / "out/raw-coffee").mkdir(parents=True); (g / "out/raw-coffee/.keep").write_text("")
        rc, j, err = H9("append", str(g), "t-0001", "--stage", "compute", "--by", "alice")
        ok(rc == 2 and "0 file" in err, "0.9.1 stage gate: a folder with only a dot-file is not data", err)
        (g / "out/raw-coffee/px.csv").write_text("d,p\n1,3\n2,4\n")
        rc, j, err = H9("append", str(g), "t-0001", "--stage", "compute", "--by", "alice", "--note", "pulled")
        ok(rc == 0, "0.9.1 stage gate passes with a non-empty bound folder", err)
        (g / "out/compute.py").write_text("print(1)\n"); (g / "out/metrics.json").write_text(json.dumps({"mean_p": 3.5, "n": 2}))
        rc, j, err = H9("append", str(g), "t-0001", "--stage", "interpret", "--by", "alice", "--note", "computed")
        ok(rc == 0, "0.9.1 compute gate (script + metrics defaults)", err)
        brief = "# Numbers\n" + "".join("- line %d\n" % i for i in range(6)) + "# Reading\nflat\n# Limits\nsmall\n"
        rc, j, err = H9("append", str(g), "t-0001", "--stage", "review", "--handoff-to", "bob", "--by", "alice")
        ok(rc == 2 and "out/report-coffee.md" in err, "0.9.1 interpret gate wants the bound brief path", err)
        (g / "out/report-coffee.md").write_text(brief)
        # handoff into review without a review spec: a hint, not a block
        rc, j, err = H9("append", str(g), "t-0001", "--stage", "review", "--handoff-to", "bob", "--by", "alice", "--note", "please check")
        ok(rc == 0 and j.get("hints") and "review spec incomplete" in j["hints"][0] and all(k in j["hints"][0] for k in ST.REVIEW_KEYS) and gt()["agent"] == "bob", "0.9.1 handoff into review without a spec: hint listing all keys, not a block", err)
        ok(gt()["log"][-1].get("agent_registered") == "bob" and "bob" in json.loads((g / "host-index.json").read_text())["agents"], "0.9.1 first handoff registers the agent (host-index agents + log row)")
        rc, j, err = H9("show", str(g), "t-0001", agent="bob")
        ok(rc == 0 and "REVIEW SPEC" in err and "NOT GIVEN" in err and j["review_spec_missing"] == list(ST.REVIEW_KEYS), "0.9.1 show: the review spec block is prominent and says what is missing", err)
        # the reviewer hands it back (rework); the doer hands over again, this time with a spec
        rc, j, err = H9("append", str(g), "t-0001", "--by", "bob", "--stage", "interpret", "--handoff-to", "alice", "--note", "spec missing; hand over again with --spec")
        ok(rc == 0 and gt()["agent"] == "alice", "0.9.1 rework: the reviewer can hand it back to the doer", err)
        rc, j, err = H9("append", str(g), "t-0001", "--by", "alice", "--stage", "review", "--handoff-to", "bob", "--note", "x", "--spec", '{"bogus": 1}')
        ok(rc == 3 and "unknown review spec key" in err and "Fix:" in err, "0.9.1 --spec with an unknown key: error with the key list", err)
        rc, j, err = H9("append", str(g), "t-0001", "--by", "alice", "--stage", "review", "--handoff-to", "bob", "--note", "x", "--spec", '{"extra_files": [{"path": "../x"}]}')
        ok(rc == 3 and "relative" in err, "0.9.1 --spec extra_files path must stay inside the workspace", err)
        spec_file = td / "spec.json"; spec_file.write_text(json.dumps({"out_dir": "out/review-data", "sample": "", "defs": ["units: price in NTD", "rounding: sum the rounded rows"], "extra_files": [{"path": "out/review-notes.md", "what": "friction notes"}]}))
        rc, j, err = H9("append", str(g), "t-0001", "--by", "alice", "--stage", "review", "--handoff-to", "bob", "--note", "spec attached", "--spec", str(spec_file))
        ok(rc == 0 and j.get("hints") and "missing or empty: sample)" in j["hints"][0], "0.9.1 --spec FILE: an empty key (sample) is named in the hint; filled keys are not", err)
        ok(gt()["log"][-1]["spec"]["out_dir"] == "out/review-data", "0.9.1 the spec is stored on the (hashed) handoff row")
        rc, j, err = H9("show", str(g), "t-0001", agent="bob")
        ok(rc == 0 and "units: price in NTD" in err and "out/review-data" in err and "out/review-notes.md" in err and "friction notes" in err and "(review spec)" in err, "0.9.1 show prints the spec values and lists the extra file as evidence", err)
        ok(j["review_spec"]["out_dir"] == "out/review-data" and j["review_spec_missing"] == ["sample"], "0.9.1 show JSON carries review_spec and review_spec_missing")
        rc, j, err = H9("append", str(g), "t-0001", "--by", "bob", "--stage", "review", "--note", "x")
        ok(rc == 0, "0.9.1 the reviewer keeps writing at the review stage (the spec is still the latest)", err)
        # the reviewer: keys come from metrics.json
        (g / "out/review.md").write_text("# Review\n" + "".join("note %d\n" % i for i in range(8)) + "mean_p: AGREE mine=3.5\n## Conclusion\nok\n" + "x\n" * 5)
        rc, j, err = H9("close", str(g), "t-0001", "--by", "bob")
        ok(rc == 2 and "n" in err and "verdict line" in err, "0.9.1 close refused: review lacks a 'key: AGREE' line for key n (and a verdict line count)", err)
        with open(g / "out/review.md", "a") as fh: fh.write("n: AGREE mine=2\nmean_p: AGREE again\nn: AGREE again\nn: AGREE third\n")
        rc, j, err = H9("close", str(g), "t-0001", "--by", "bob")
        ok(rc == 2 and "out/review-notes.md" in err and "review spec" in err, "0.9.1 close refused until the reviewer's extra file from the spec exists", err)
        (g / "out/review-notes.md").write_text("friction\n")
        rc, j, err = H9("close", str(g), "t-0001", "--by", "bob")
        ok(rc == 0 and gt()["status"] == "done", "0.9.1 generic-pack flow on a fresh task closes with no pack edit", err)
        ok(sha(g / "packs/research-brief/1.0.0") == before_pack, "0.9.1 the installed pack is unchanged after the whole task")
        # a second task on the same installed pack binds different names and does not see the first task's files
        rc, j, err = H9("append", str(g), "t-0002", "--stage", "compute", "--by", "alice", "--bind", "data=out/raw-other")
        ok(rc == 2 and "out/raw-other" in err and "out/raw-coffee" not in err, "0.9.1 bindings are per ticket", err)
        rc, j, err = H9("check", str(g), "--no-append")
        ok(rc == 0, "0.9.1 check passes on the finished workspace", err)
        # typo vs new name
        w = td / "g2"; H9("init", str(w), "--owner", "boss", "--agent", "alice"); H9("init", str(w), "--agent", "reviewer-main"); H9("install", str(w), str(sp))
        H9("open", str(w), "--capability", "staged", "--by", "alice")
        rc, j, err = H9("append", str(w), "t-0001", "--by", "alice", "--handoff-to", "reviewer-man", "--note", "x")
        ok(rc == 0 and j.get("warnings") and "reviewer-main" in j["warnings"][0] and "reviewer-man" in json.loads((w / "host-index.json").read_text())["agents"], "0.9.1 a name one edit from a known agent warns (likely typo) and still registers", err)
        H9("claim", str(w), "t-0001", agent="alice")
        rc, j, err = H9("append", str(w), "t-0001", "--by", "alice", "--handoff-to", "carol", "--note", "x")
        ok(rc == 0 and not j.get("warnings") and j.get("agent_registered") == "carol", "0.9.1 a clearly new name does not warn", err)
        H9("claim", str(w), "t-0001", agent="alice")
        rc, j, err = H9("append", str(w), "t-0001", "--by", "alice", "--handoff-to", "carol", "--note", "again")
        ok(rc == 0 and not j.get("warnings") and "agent_registered" not in j, "0.9.1 a second handoff to a registered agent is silent", err)
        # tamper: bind/spec live on hashed log rows
        tf = g / "tickets/t-0001.json"; tt = json.loads(tf.read_text()); tt["log"][0]["bind"]["data"] = "out/else"; tf.write_text(json.dumps(tt))
        rc, j, err = H9("check", str(g), "--no-append")
        ok(rc == 2 and "log_tampered" in [d["type"] for d in j["drift"]], "0.9.1 editing a recorded --bind is log_tampered")
        # declaration checks
        bk = td / "badkinds"; shutil.copytree(RB, bk); m = json.loads((bk / "pack.json").read_text()); m["packId"] = "badkinds"
        m["stages"][0]["evidence"][0]["shape"] = {"folder": {"min_files": "x"}}
        m["stages"][3]["evidence"][0]["shape"]["verdict"]["bogus"] = 1
        m["stages"][1]["evidence"].append({"kind": "data"}); (bk / "pack.json").write_text(json.dumps(m))
        bw = td / "g3"; H9("init", str(bw), "--agent", "alice"); H9("install", str(bw), str(bk))
        rc, j, err = H9("check", str(bw), "--no-append")
        ok(rc == 4 and "folder" in err and "bogus" in err and "duplicate evidence kind" in err, "0.9.1 bad kind/folder/verdict declarations route pack_stages_invalid", err)
        # unbound kind (no default path)
        nb = td / "nobind"; (nb / "").mkdir(); (nb / "pack.json").write_text(json.dumps({"packId": "nobind", "version": "1.0.0", "stages": [{"stage_id": "a", "role": "doer", "evidence": [{"kind": "out"}]}, {"stage_id": "b", "role": "doer"}]})); (nb / "SKILL.md").write_text("# nobind\n")
        nw = td / "g4"; H9("init", str(nw), "--agent", "alice"); H9("install", str(nw), str(nb)); H9("open", str(nw), "--capability", "nobind")
        rc, j, err = H9("append", str(nw), "t-0001", "--stage", "b", "--by", "alice")
        ok(rc == 2 and "not bound" in err and "--bind out=" in err, "0.9.1 an unbound kind blocks the gate and says how to bind it", err)
        (nw / "res.txt").write_text("x")
        rc, j, err = H9("append", str(nw), "t-0001", "--stage", "b", "--by", "alice", "--bind", "out=res.txt")
        ok(rc == 0 and json.loads((nw / "tickets/t-0001.json").read_text())["log"][-1]["bind"] == {"out": "res.txt"}, "0.9.1 --bind on the stage move itself satisfies the gate of the stage being left", err)
        docs91 = {n: (ROOT / n).read_text("utf-8") for n in ("README.md", "SKILL.md", "PROTOCOL.md", "PACKS.md")}
        ok(all(k in docs91["PACKS.md"] for k in ("kind", "--bind", "folder", "min_files", "keys_from", "review spec", "out_dir", "extra_files", "agent_registered")), "0.9.1 PACKS.md documents kinds, folder shape, verdict keys, review spec, agent registry")
        ok(all("--spec" in docs91[n] and "--bind" in docs91[n] for n in ("README.md", "SKILL.md", "PROTOCOL.md")), "0.9.1 README/SKILL/PROTOCOL mention --bind and --spec")
        ok("form, not truth" in docs91["PACKS.md"], "0.9.1 PACKS.md says verdict keys are form, not truth")
        print("[naming]")
        name = PRODUCT["NAME"]
        leaks = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*")
                 if p.is_file() and p.name != "product.json" and "__pycache__" not in p.parts and ".git" not in p.relative_to(ROOT).parts
                 and (name in p.name or name in p.read_text("utf-8", "replace"))]
        ok(not leaks, "product name appears only in product.json", str(leaks))
        r2 = td / "renamed"
        shutil.copytree(ROOT, r2, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        pj = json.loads((r2 / "product.json").read_text()); pj["NAME"] = "renamed-x"; (r2 / "product.json").write_text(json.dumps(pj))
        rc, j, err = hook("check", str(td / "ok"), "--no-append", root=r2)
        ok(rc == 0 and j["product"] == "renamed-x", "rename = edit one field; hook follows it")

        print("[schemas: formal jsonschema validation]")
        schemas = {s.stem.replace(".schema", ""): json.loads(s.read_text("utf-8")) for s in sorted((ROOT / "schemas").glob("*.json"))}
        for n, sch in schemas.items():
            jsonschema.Draft202012Validator.check_schema(sch)
            ok(True, "schema is itself valid: " + n)
        # ok instances
        for inst, sch in (("host-index.json", "host-index"), ("packs/demo/1.0.0/pack.json", "pack"), ("tickets/t-0001.json", "ticket")):
            jsonschema.validate(json.loads((EX / "ok" / inst).read_text()), schemas[sch])
            ok(True, "ok/%s validates against %s" % (inst, sch))
        # every case file that is a complete instance of a known kind, expected-valid ones pass; broken ones fail
        broken = {"pack_schema": ("pack", "packs/demo/1.0.0/pack.json"),
                  "registry_schema": ("host-index", "host-index.json"),
                  "ticket_schema": ("ticket", "tickets/t-0001.json"),
                  "unreadable_json": None}
        for case in sorted(p.name for p in (EX / "cases").iterdir()):
            files = EX / "cases" / case / "files"
            for rel, sch in (("host-index.json", "host-index"), ("packs/demo/1.0.0/pack.json", "pack"), ("tickets/t-0001.json", "ticket")):
                fp = files / rel
                if not fp.exists(): continue
                try:
                    data = json.loads(fp.read_text("utf-8-sig"))
                except ValueError:
                    ok(case == "unreadable_json", "unreadable example is actually unreadable" if case == "unreadable_json" else "%s: %s is not JSON" % (case, rel))
                    continue
                err = None
                try: jsonschema.validate(data, schemas[sch])
                except jsonschema.ValidationError as x: err = x
                expect_fail = broken.get(case) and broken[case][0] == sch
                if expect_fail:
                    ok(err is not None, "%s: %s correctly fails %s schema" % (case, rel, sch))
                else:
                    ok(err is None, "%s: %s validates against %s" % (case, rel, sch), str(err))
        for ex_pack in (EX / "research_brief" / "pack.json", EX / "staged_pack" / "pack.json"):
            try: jsonschema.validate(json.loads(ex_pack.read_text("utf-8")), schemas["pack"]); ok(True, "%s validates against the pack schema" % ex_pack.parent.name)
            except jsonschema.ValidationError as x: ok(False, "%s validates against the pack schema" % ex_pack.parent.name, str(x)[:200])
        # a generated hub ticket must validate
        hs = hub_tickets(td / "hub1")
        if hs:
            try:
                jsonschema.validate(hs[0], schemas["ticket"]); ok(True, "generated hub ticket validates against ticket schema")
            except jsonschema.ValidationError as x:
                ok(False, "generated hub ticket validates against ticket schema", str(x))
        else:
            ok(False, "generated hub ticket validates against ticket schema", "none found")

    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    for f in FAILS: print("  FAILED:", f)
    return 1 if FAILS else 0

if __name__ == "__main__":
    sys.exit(main())
