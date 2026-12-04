---
name: pack-ticket-hook
description: Install a skill pack, open and continue a ticket, run the drift hook, and pick up hub tickets. Use in a workspace with host-index.json, packs/, tickets/, hub/. The framework never dispatches workers; the agent's own harness does.
---
# Skill: packs, tickets, hook

`P` = the product folder (has `product.json`). `W` = workspace folder. Core (`harness`) must be importable, or set `CORE_PATH` / pass `--core PATH`. All commands: `python P/hook <command> W ...`. stdout = JSON, stderr = human summary. Errors print `Fix:`; do what it says.

This framework does not run workers, sandbox or schedule. A hub ticket only names who is responsible; **your harness** does the work.

## Five-command flow
1. `init W` (once; `--owner`, `--agent` set your identity; default agent = `agent`)
2. `install W PACK` (PACK has `pack.json` with `packId`, `version`). Packs with `domain/` register every Core capability. Packs without `domain/` register as `kind: method` under their packId. A second version registers as `<id>@<version>`.
3. `open W --capability ID` -> prints ticket id (`t-0001`).
4. `check W` -> read the exit code.
5. `close W t-0001` when finished. Close to `done` is refused while `check` would exit 2 (any block-tier drift, including Core not found). Route-tier (exit 4) does not stop a worker close. To abandon work, `append W T --status cancelled` (allowed even when check would block). There is no force-close flag.

Continue a ticket by appending only: `append W T --by <you> --status in_progress --note "<what>"`. Only `ticket.agent` may append. Hand off: `append W T --by <you> --note "..." --handoff-to <other>`.

## Acceptance (optional)
`done` is a flow close. It does not mean the work was verified, unless you marked the ticket: `open W --capability ID --acceptance` (optionally `--evidence artifacts/out.md` to name the required paths). Then `close W T --evidence PATH` is required, and PATH (or every declared path) must exist in the workspace. The paths are written on the close log row. Unmarked tickets close exactly as before.

## Exit codes of check
- 0 pass (clean, info, or autofix applied). 2 block: stop, fix, rerun. 3 usage/tool error. 4 routed: hub tickets exist.
- Autofix (BOM strip, duplicate registrations, unique path remap) writes `hub/_autofix.json`; no ticket. `--no-fix` turns it off; `--no-append` is a dry run.

## Hub tickets (exit 4)
1. `status W` lists open hub tickets: drift type, evidence, hint, and the claim command.
2. `claim W <hub-id> --by <you>`.
3. Fix the cause (pack files, registration, domain graph).
4. Rerun `check W`. Tickets whose drift key is gone are closed automatically. You can also `close W <hub-id> --by <you>` (refused while the key is still present).
5. `zone: owner` means the same key came back after two closes: leave it for a person (agents cannot claim it).
An intended gap can be waived: put the drift key (`type|target`, shown in the ticket) in `W/policy.json` -> `"waive": [...]`.

## What routes (vs blocks)
- route: unregistered pack, dangling registration, registered id missing in catalog, module-to-module edge, cycle, high junction, topology change, Core `maintain` finding, Core version out of range, graph gap (Core validates but no entry node / an input nobody produces or lists in capability `inputs`), root `capability.json` disagreeing with the Core catalog, pack file listed but missing.
- block: invalid domain, stale refs, bad schema, tampered log, wrong writer, Core not found (`core_missing`).
- info: recommended pack fields missing, pack needs newer Core.

## Rules
- Repair is yours, except the listed autofixes. Never edit an installed pack version; install a new one.
- Inside a pack everything is free-form; only zone-boundary fields are checked.
- JSON files: UTF-8 (BOM is stripped automatically). Override tiers/hints/waive with `W/policy.json`.
