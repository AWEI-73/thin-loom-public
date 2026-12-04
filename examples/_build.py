#!/usr/bin/env python3
"""Regenerate examples/ok (clean workspace) and examples/cases/* (overlays: only files that differ from ok).
usage: python examples/_build.py CORE_EXAMPLE_DOMAIN_DIR     (any Core-valid domain directory; it becomes the demo pack's domain/)"""
import json, shutil, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "hook")); import drift_hook as H

def wjson(p, o): p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(o, indent=1) + "\n", "utf-8")
def rjson(p): return json.loads(p.read_text("utf-8"))
def ticket(agent="agent-a", contract=None, rows=None, status="in_progress", artifacts=None):
    t = {"id": "t-0001", "status": "open", "zone": "worker", "owner": "owner-a", "agent": agent, "log": [],
         "contract": contract or {"packId": "demo", "version": "1.0.0", "capability_id": "cap.example.outline.v1"}, "artifacts": artifacts or []}
    for by, st, note, extra in rows or [("owner-a", "open", "open the ticket", {}), ("agent-a", "in_progress", "started", {})]:
        t["status"] = st; H.add_row(t, by, note, **extra)
    t["status"] = status; return t
def pack(root, pid, ver, skill, meta=None):
    p = root / "packs" / pid / ver; p.mkdir(parents=True, exist_ok=True); (p / "SKILL.md").write_text(skill, "utf-8")
    wjson(p / "pack.json", {"packId": pid, "version": ver, "minimumCoreVersion": "0.3.5", "files": ["SKILL.md", "pack.json"], **(meta or {})}); return p
def index(root, extra=None):
    caps = {"cap.example.outline.v1": {"domain": "packs/demo/1.0.0/domain", "capability_id": "cap.example.outline.v1"}, **(extra or {})}
    wjson(root / "host-index.json", {"owner": "owner-a", "writer_id": "agent-a", "state_root": "tasks", "capabilities": caps})
def ok_tree(root, dom):
    p = pack(root, "demo", "1.0.0", "# demo skill\nOutline a subject from a brief. Free-form inside this zone.\n"); shutil.copytree(dom, p / "domain", ignore=shutil.ignore_patterns("__pycache__"))
    index(root); wjson(root / "tickets" / "t-0001.json", ticket())
def edit(path, fn): d = rjson(path); fn(d); wjson(path, d)  # mutate in place; return value ignored
D = "packs/demo/1.0.0/"
def stale(r): edit(r / D / "domain/capabilities.json", lambda x: x[1].update({"method_ref": "references/gone.md"}))
def spare(r, n): pack(r, n, "1.0.0", "# method-only pack\n")
def rewrite_ticket(r, **kw): wjson(r / "tickets/t-0001.json", ticket(**kw))
def tamper(r): edit(r / "tickets/t-0001.json", lambda t: t["log"][0].update({"note": "EDITED"}))
def bom(p): p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
def hand(r):
    t = rjson(r / "tickets/t-0001.json"); t["log"].append({"by": "agent-b", "status": "in_progress", "note": "sneaked in", "prev": t["log"][-1]["hash"]}); t["log"][-1]["hash"] = H.h(t["log"][-1]); t["head"] = {"hash": t["log"][-1]["hash"], "n": len(t["log"])}; wjson(r / "tickets/t-0001.json", t)
def topo(r): pack(r, "demo", "1.1.0", "# v1.1 without domain nodes\n")
def edge(r):
    (r / D / "SKILL.md").write_text("# demo\nuses packs/spare\n"); spare(r, "spare"); (r / "packs/spare/1.0.0/SKILL.md").write_text("# spare\nuses packs/demo\n")
def junction(r):
    (r / D / "SKILL.md").write_text("# demo\nuses packs/s1 packs/s2 packs/s3\n"); [spare(r, n) for n in ("s1", "s2", "s3")]
def unreg(r): shutil.copytree(r / D, r / "packs/spare/1.0.0"); wjson(r / "packs/spare/1.0.0/pack.json", {"packId": "spare", "version": "1.0.0", "minimumCoreVersion": "0.3.5", "files": []})
def dup(r): index(r, {"second-key": {"domain": D + "domain", "capability_id": "cap.example.outline.v1"}})
def pk(r, **kw): edit(r / D / "pack.json", lambda m: m.update(kw))
def pkdel(r, k): edit(r / D / "pack.json", lambda m: m.pop(k))

def method_pack(r, pid="note", ver="1.0.0"):
    p = r / "packs" / pid / ver; (p / "domain").mkdir(parents=True, exist_ok=True)
    wjson(p / "pack.json", {"packId": pid, "version": ver, "minimumCoreVersion": "0.3.5", "capability": "capability.json", "methods": ["profile.md"],
                            "files": ["pack.json", "capability.json", "profile.md", "domain/METHOD.md"]})
    wjson(p / "capability.json", {"id": pid, "description": "method-only demo pack (no Core domain)"})
    (p / "profile.md").write_text("# %s\nMethod-only pack: instructions only, no Core domain.\n" % pid, "utf-8"); (p / "domain" / "METHOD.md").write_text("# method\n", "utf-8")
def reg_method(r, pid="note", ver="1.0.0", cid=None, key=None):
    edit(r / "host-index.json", lambda x: x["capabilities"].update({key or cid or pid: {"domain": "packs/%s/%s" % (pid, ver), "capability_id": cid or pid, "kind": "method"}}))
def method_ok(r):
    method_pack(r); reg_method(r)
    t = ticket(contract={"packId": "note", "version": "1.0.0", "capability_id": "note"}); t["id"] = "t-0002"; wjson(r / "tickets/t-0002.json", t)
def method_two_versions(r): method_ok(r); method_pack(r, ver="1.1.0"); reg_method(r, ver="1.1.0", cid="note", key="note@1.1.0")
def method_unreg(r): method_pack(r)
def method_mismatch(r): method_pack(r); reg_method(r, cid="wrong")
def core_mismatch(r): wjson(r / D / "capability.json", {"id": "demo", "entry": "cap.example.nope.v1"})
def gap_input(r): edit(r / D / "domain/nodes.json", lambda o: [n.update({"outputs": [x for x in n["outputs"] if x["role"] != "work_plan"]}) for n in o])
def gap_entry(r):
    edit(r / D / "domain/nodes.json", lambda o: o[0].update({"required_inputs": ["need_map"]}))
    edit(r / D / "domain/capabilities.json", lambda cs: [c.update({"inputs": []}) for c in cs])
B, R, I, A = "block", "route", "info", "autofix"
CASES = {  # name: (mutation, expected exit, {type: severity}, extra args)
 "domain_invalid": (lambda r: edit(r / D / "domain/nodes.json", lambda x: x[0].pop("node_id")), 2, {"domain_invalid": B}, []),
 "stale_ref": (stale, 2, {"stale_or_dead_ref": B}, []),
 "dead_node": (lambda r: edit(r / D / "domain/capabilities.json", lambda x: x[1].update({"nodes": ["ghost"]})), 2, {"domain_invalid": B}, []),
 "dangling_edge": (lambda r: edit(r / D / "domain/nodes.json", lambda x: x[0].update({"return_to": ["ghost"]})), 2, {"dangling_edge": B}, []),
 "pack_schema": (lambda r: pkdel(r, "version"), 2, {"pack_schema": B}, []),
 "registry_schema": (lambda r: edit(r / "host-index.json", lambda x: x.pop("owner")), 2, {"registry_schema": B}, []),
 "unreadable_json": (lambda r: (r / "tickets/t-0001.json").write_text("{x"), 2, {"unreadable_json": B}, []),
 "bom_domain_json": (lambda r: bom(r / D / "domain/manifest.json"), 2, {"bom_domain_json": A, "domain_invalid": B}, ["--no-fix"]),
 "ticket_schema": (lambda r: rewrite_ticket(r, status="finished"), 2, {"ticket_schema": B}, []),
 "ticket_unknown_contract": (lambda r: rewrite_ticket(r, contract={"packId": "demo", "version": "9.9.9", "capability_id": "cap.example.outline.v1"}), 2, {"ticket_unknown_contract": B}, []),
 "misrouted_path": (lambda r: rewrite_ticket(r, contract={"packId": "demo", "version": "1.0.0", "capability_id": "cap.example.coverage.v1"}), 2, {"misrouted_path": B}, []),
 "log_tampered": (tamper, 2, {"log_tampered": B}, []),
 "single_writer": (hand, 2, {"single_writer_violation": B}, []),
 "close_with_drift": (stale, 2, {"stale_or_dead_ref": B, "close_with_open_drift": B}, ["--close", "t-0001"]),
 "unregistered_pack": (unreg, 4, {"unregistered_pack": R}, []),
 "duplicate_registration": (dup, 0, {"duplicate_registration": A}, ["--no-fix"]),
 "id_not_in_catalog": (lambda r: index(r, {"ghost": {"domain": D + "domain", "capability_id": "cap.example.nope.v1"}}), 4, {"registered_id_not_in_catalog": R}, []),
 "dangling_registration": (lambda r: index(r, {"gone": {"domain": "packs/missing/1.0.0/domain", "capability_id": "cap.example.gone.v1"}}), 4, {"dangling_registration": R}, []),
 "bom_json": (lambda r: bom(r / "host-index.json"), 0, {"bom_json": A}, ["--no-fix"]),
 "direct_edge_and_cycle": (edge, 4, {"module_direct_edge": R, "cycle": R}, []),
 "high_junction": (junction, 4, {"high_junction": R, "module_direct_edge": R}, []),
 "topology_changed": (topo, 4, {"topology_changed": R}, []),
 "graph_gap_input": (gap_input, 4, {"graph_gap": R}, []),
 "graph_gap_entry": (gap_entry, 4, {"graph_gap": R}, []),
 "capability_mismatch_core": (core_mismatch, 4, {"capability_mismatch": R}, []),
 "capability_mismatch_method": (method_mismatch, 4, {"capability_mismatch": R}, []),
 "pack_file_missing": (lambda r: pk(r, files=["SKILL.md", "pack.json", "gone.md"]), 4, {"pack_file_missing": R}, []),
 "method_pack_unregistered": (method_unreg, 4, {"unregistered_pack": R}, []),
 "method_pack_ok": (method_ok, 0, {}, [], True),
 "method_two_versions_ok": (method_two_versions, 0, {}, [], True),
 "core_too_old": (lambda r: pk(r, minimumCoreVersion="9.0.0"), 0, {"core_too_old": I}, []),
 "pack_recommended": (lambda r: pkdel(r, "files"), 0, {"pack_recommended": I}, []),
}
def files(root): return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
def main(dom):
    ok = HERE / "ok"; shutil.rmtree(ok, ignore_errors=True); shutil.rmtree(HERE / "cases", ignore_errors=True)
    ok_tree(ok, Path(dom)); base = files(ok)
    for name, (mut, code, types, args, *clean) in CASES.items():
        with tempfile.TemporaryDirectory() as td:
            w = Path(td) / "w"; shutil.copytree(ok, w); mut(w); now = files(w); out = HERE / "cases" / name
            for f, b in now.items():
                if base.get(f) != b: (out / "files" / f).parent.mkdir(parents=True, exist_ok=True); (out / "files" / f).write_bytes(b)
            wjson(out / "case.json", {"expect_exit": code, "expect_types": types, "expect_clean": bool(clean), "args": args, "delete": sorted(set(base) - set(now))})
    print("built", len(CASES), "cases")
if __name__ == "__main__": main(sys.argv[1])
