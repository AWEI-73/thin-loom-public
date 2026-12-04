"""Predicates for the toy domain.

Domains ship their predicates next to their records; the CLI wires them
automatically. Keeping them here rather than in the demo is the point: a gate
is part of the domain, not part of the script that happens to run it.
"""

from __future__ import annotations

from typing import Any

PASS = "PASS"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"


def brief_present(artifacts: dict[str, Any]):
    brief = artifacts.get("subject_brief")
    if not isinstance(brief, dict):
        return (UNKNOWN, "no brief yet", [])
    if not brief.get("topic"):
        return (FAIL, "a brief without a topic cannot be planned against", ["subject_brief.topic"])
    return (PASS, "brief names a topic", ["subject_brief.topic"])


def plan_has_steps(artifacts: dict[str, Any]):
    plan = artifacts.get("work_plan")
    if not isinstance(plan, dict):
        return (UNKNOWN, "no plan yet", [])
    steps = plan.get("steps") or []
    if not steps:
        return (FAIL, "plan has no steps", ["work_plan.steps"])
    return (PASS, f"plan has {len(steps)} step(s)", ["work_plan.steps"])


def coverage_ready(artifacts: dict[str, Any]):
    report = artifacts.get("coverage_report")
    if not isinstance(report, dict):
        return (UNKNOWN, "coverage not computed", [])
    if report.get("blocking"):
        return (FAIL, f"{len(report['blocking'])} unmet and unwaived", ["coverage_report.blocking"])
    return (PASS, "every need is met or waived", ["coverage_report"])


def deliverable_has_body(artifacts: dict[str, Any]):
    payload = artifacts.get("deliverable") or {}
    body = payload.get("body")
    if body is None:
        return (UNKNOWN, "no body field present", [])
    if not str(body).strip():
        return (FAIL, "deliverable body is empty", ["deliverable.body"])
    return (PASS, "deliverable has a body", ["deliverable.body"])


def needs_identified(artifacts: dict[str, Any]):
    need_map = artifacts.get("need_map")
    if not isinstance(need_map, dict):
        return (UNKNOWN, "needs not mapped yet", [])
    needs = need_map.get("needs") or []
    if not needs:
        return (FAIL, "a need map with no needs cannot produce a coverage delta", ["need_map.needs"])
    return (PASS, f"{len(needs)} need(s) identified", ["need_map.needs"])


def report_has_verdict(artifacts: dict[str, Any]):
    report = artifacts.get("verify_report")
    if not isinstance(report, dict):
        return (UNKNOWN, "nothing verified yet", [])
    if report.get("verdict") not in {"pass", "fail"}:
        return (FAIL, "a report without a verdict cannot be acted on", ["verify_report.verdict"])
    return (PASS, f"verdict is {report['verdict']}", ["verify_report.verdict"])


GATES = {
    "gate.brief_present": (brief_present, "path_local_gate"),
    "gate.plan_has_steps": (plan_has_steps, "path_local_gate"),
    "gate.needs_identified": (needs_identified, "path_local_gate"),
    "gate.coverage_ready": (coverage_ready, "path_local_gate"),
    "gate.report_has_verdict": (report_has_verdict, "path_local_gate"),
    "gate.deliverable_has_body": (deliverable_has_body, "canonical_gate"),
}


def register(harness) -> None:
    for gate_id, (fn, tier) in GATES.items():
        harness.register_gate(gate_id, fn, tier)
