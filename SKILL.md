---
name: pack-ticket-hook
description: Install a skill pack, open and continue a ticket, run the drift hook, and pick up hub tickets. Use in a workspace with host-index.json, packs/, tickets/, hub/. The framework never dispatches workers; the agent's own harness does.
---
# Skill: packs, tickets, hook

`P` = the product folder (has `product.json`). `W` = workspace folder. All commands: `python P/hook <command> W ...`. stdout = one JSON object, stderr = human summary. Errors print `{"ok": false, "error", "fix"}` and a `Fix:` line using the path you invoked; do what it says. Core (`harness`) is needed only for packs with a Core domain (`domain/` holding `manifest.json`, `nodes.json` or `capabilities.json`): install it, or set `CORE_PATH` / pass `--core PATH`. Method-only packs need no Core. Pack layout: PACKS.md.

This framework does not run workers, sandbox or schedule. A hub ticket only names who is responsible; **your harness** does the work.

## Single source
For work that passes between agents, the ticket is the only source of instructions. Write what the next agent must do in the handoff note; in chat, only point to the ticket. When a ticket reaches you, run `show W T` first: contract, current stage, handoff instructions, missing evidence, and the method section for your stage.

## Identity
Set `LOOM_AGENT=<your name>` once per session (or pass `--by`). Without either, `append`/`close` write as the ticket's current agent and the row is marked `by_default`; reviewer stages refuse that. `init W --agent NAME` on an existing workspace adds NAME to the known agents; a `--handoff-to` name never seen before gets a warning (fix a typo with `claim`).

## Five-command flow
1. `init W` (once; `--owner`, `--agent` set the person and your default agent name `writer_id`)
2. `install W PACK` (PACK has `pack.json` with `packId`, `version`). Packs with `domain/` register every Core capability. Packs without `domain/` register as `kind: method` under their packId. A second version registers as `<id>@<version>`.
3. `open W --capability ID` -> prints ticket id (`t-0001`).
4. `check W` -> read the exit code.
5. `close W t-0001` when finished (to `done`).

## What done means
- `done` = flow closed. It is refused (exit 2) while `check` would exit 2 (any block-tier drift, including Core not found when a `domain/` pack is installed). All reasons are listed at once, each with a `Fix:`. Route-tier (exit 4) does not stop a worker close. No force flag.
- `done` does not mean verified, unless the ticket was opened with `--acceptance`.
- To abandon: `append W T --status cancelled --note "why"` (allowed even when check blocks; `close` has no `--status`).

## Acceptance (optional)
`open W --capability ID --acceptance [--evidence out/result.md ...]`. Declare the evidence paths at open: at close every declared path must exist in the workspace and you pass nothing. If you declared none, pass `close W T --evidence PATH` (existing file inside the workspace, repeatable). Every path you pass must exist. The paths are recorded on the close log row. Unmarked tickets close as usual.

## Stages, shapes, roles (when the pack declares them)
- `open` starts at the first stage. Move on with `append W T --stage NEXT --note "<what you did>"`. The stage you leave must have its evidence (and shape); stages cannot be skipped unless marked optional; going back for rework is allowed.
- Evidence shapes are mechanical (`min_lines`, `headings`, `patterns`, `verdict` lines such as AGREE/DISAGREE). A hollow file fails; whether it is right is the reviewer's call.
- Generic packs name evidence by kind; bind each kind to this task's path at open (`--bind data=out/raw-x`) or on any `append` (`--bind kind=path`). `show` lists kinds and paths.
- Folder evidence: shape `{"folder": {"min_files": N}}` = a folder with at least N files (default 1, recursive, dot-files ignored).
- Verdict keys: with `verdict.keys` / `keys_from` every key needs a `key: AGREE|DISAGREE` line (form, not truth).
- Review spec: when handing into review add `--spec FILE|JSON` (`out_dir`, `sample`, `defs`, `extra_files`; "none" if not applicable). The reviewer reads it in `show`; missing keys only print a hint.
- Handing to a new name registers it in `agents`; a near-miss of a known name warns (typo).
- Roles: whoever wrote a `doer` stage cannot write or close a `reviewer` stage. The doer hands over into review: `append W T --stage review --handoff-to <reviewer> --note "<what to check>"`.

## Who may write a ticket
- Identity: `--by`, else `LOOM_AGENT`, else the ticket's agent (marked `by_default`). Only `ticket.agent` (and the `owner`) may append.
- Hand off: `append W T --by <holder> --handoff-to <other> --note "..."`. After that only `<other>` may write.
- Holder unavailable: `claim W T --by <you>` takes the ticket over. It is logged as `takeover from <holder>`, so it is visible, not silent. On a `zone: owner` ticket only the owner may claim.
- `zone`: `worker` (opened by `open`), `hub` (routed by the hook, waiting for harness dispatch), `owner` (same drift key returned after two closes; a person takes it).
- Continue by appending only: `append W T --by <you> --status in_progress --note "<what>"`.
- Tickets are tamper-checked (hash chain, head row count, top-level status vs log). This catches accidental edits and drift, not someone who rewrites everything consistently.

## Exit codes of check
- 0 pass (clean, info, or autofix applied). 2 block: stop, fix, rerun. 3 usage/tool error. 4 routed: hub tickets exist.
- Autofix (BOM strip, duplicate registrations, unique path remap) writes `hub/_autofix.json`; no ticket. `--no-fix` turns it off; `--no-append` is a dry run.

## Hub tickets (exit 4)
1. `status W` lists open hub tickets: drift type, evidence, hint, and the claim command.
2. `claim W <hub-id> --by <you>` (a takeover from `hook:route`).
3. Fix the cause (pack files, registration, domain graph).
4. Rerun `check W`. Tickets whose drift key is gone are closed automatically. You can also `close W <hub-id> --by <you>` (refused while the key is still present).
5. `zone: owner` means the same key came back after two closes: leave it for the person (only the owner can claim it).
An intended gap can be waived: put the drift key (`type|target`, shown in the ticket) in `W/policy.json` -> `"waive": [...]`.

## What routes (vs blocks)
- route: unregistered pack, dangling registration, registered id missing in catalog, module-to-module edge, cycle, high junction, topology change, Core `maintain` finding, Core version out of range, graph gap, root `capability.json` disagreeing with the Core catalog, pack file listed but missing, invalid stages/roles declaration (`pack_stages_invalid`).
- block: invalid domain, stale refs, bad schema, tampered ticket, wrong writer, stage log out of order or reviewer = doer (`stage_violation`), Core not found (`core_missing`, only when a `domain/` pack is installed).
- info: recommended pack fields missing, pack needs newer Core.

## Rules
- Repair is yours, except the listed autofixes. Never edit an installed pack version; install a new one.
- Inside a pack everything is free-form; only zone-boundary fields are checked.
- JSON files: UTF-8 (BOM is stripped automatically). Override tiers/hints/waive with `W/policy.json`.
