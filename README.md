# README

Small protocol + hook for skill packs and tickets, on top of Core (`harness`, `>=0.3.5,<0.4.0`; external, not bundled).
The product name lives only in `product.json` -> `NAME`. Rename it there; nothing else changes.

The protocol steers direction: where work goes, where it is handed off, what is blocked. How work is done is left to each agent's own harness. This package does not dispatch workers, does not sandbox, runs no daemon, cron or notifications.

Needs: Python 3.10+ standard library, files in one local folder, exit codes + JSON. Core is needed only for packs that have a Core domain (a `domain/` folder with `manifest.json`, `nodes.json` or `capabilities.json`): install it, or set `CORE_PATH` (folder that contains `harness`), or pass `--core PATH`. Method-only packs need no Core.

## Quickstart (5 commands)

`P` = this folder, `W` = a workspace folder (will be created), `PACK` = a pack folder with `pack.json` (see PACKS.md).

```
python P/hook init    W                     # 1. empty workspace
python P/hook install W PACK                # 2. copy + register the pack (Core pack or method-only pack)
python P/hook open    W --capability ID     # 3. open a ticket (prints its id, e.g. t-0001)
python P/hook check   W                     # 4. run the hook
python P/hook close   W t-0001              # 5. close the ticket to done (refused if check would block)
```

For work that passes between agents, the holder runs `python P/hook show W T`: it prints the contract, the current stage, the handoff instructions, which evidence is still missing and the pack's method section for that stage.

**Single-source rule.** For cross-agent work the ticket is the only source of instructions and state. Put what the next agent must do in the handoff note (`append ... --handoff-to X --note "..."`); chat messages only point to the ticket (`W`, `T`, "run show"). Do not restate instructions in chat: two copies drift.

If `check` exits 4 it opened hub tickets: `python P/hook status W` shows what each needs and the exact `claim` command. Fix the cause and rerun `check`; tickets whose drift key is gone are closed automatically (or `python P/hook close W <hub-id>`).

Every command prints one JSON object on stdout and a short human summary on stderr. Errors print `{"ok": false, "rc": N, "error": "...", "fix": "..."}` on stdout and the same text with a `Fix:` line on stderr; the fix commands use the path you invoked.
Exit codes: 0 pass | 2 block or refused | 3 usage/tool error | 4 routed to hub/.

## What the words mean

- **done** is a flow close. It means the ticket was closed while `check` had no block-tier drift. It does **not** mean the work was verified, unless the ticket is acceptance-marked (below).
- **close** (to done) is refused (exit 2) whenever `check` would exit 2, including Core not found when a `domain/` pack is installed. All reasons are listed together, each with a `Fix:`. Route-tier drift (exit 4) does not stop a worker ticket from closing; a hub ticket still closes only when its drift key is gone. There is no force flag.
- **cancel** is `python P/hook append W T --status cancelled --note "why"`. It is allowed even when check blocks, and needs no evidence. (`close` takes no `--status`.)
- **acceptance**: `open W --capability ID --acceptance [--evidence PATH ...]` marks the ticket. Evidence is declared at open: every declared path must exist in the workspace at close, and `close` then needs no `--evidence`. If nothing was declared, pass `close W T --evidence PATH` (an existing file inside the workspace; repeatable, and every path you pass must exist). The paths are written on the close log row. Unmarked tickets are unchanged.
- **identity**: who is writing comes from `--by NAME`, else the environment variable `LOOM_AGENT` (set it once per agent session), else a default: the ticket's current agent for `append`/`close`, the workspace `writer_id` for `open`/`claim`. A row written under the default is marked `by_default: true`, and the reviewer stage refuses a default identity. `host-index.json` has `owner` (the person), `writer_id` (the workspace default agent; `init --agent NAME` sets it) and optional `agents` (known names; `init W --agent NAME` on an existing workspace adds one). The first `--handoff-to` to a new name registers it in `agents` (the handoff log row carries `agent_registered`); it warns only when the name is within a small edit distance of a known agent (likely typo). `ticket.agent` is who currently holds that ticket (it starts as `writer_id`, or `open --agent NAME`). Only `ticket.agent` (and `owner`) may append.
- **handoff vs takeover**: the holder hands off with `append W T --by <holder> --handoff-to <other>`. If the holder is unavailable, anyone can take over with `claim W T --by <you>`; the log gets a row `takeover from <holder>`. On a `zone: owner` ticket only the owner may claim.
- **stages** (optional, declared by the pack): an ordered list such as collect > compute > interpret > review. `append W T --stage NEXT` moves the ticket on. Enforced: no skipping a stage unless the pack marks it `optional`, and the stage being left must have its declared evidence (and its shape, if declared). Going back to an earlier stage (rework) is always allowed. Close needs the last stage (or only optional ones left) and all passed stages' evidence. How each stage is done is the pack's method, shown by `show`.
- **evidence shape** (optional, per evidence file): `min_lines`, `headings`, `patterns` (regex), `folder` (`true` or `{"min_files": N}`: the path must be a folder holding at least N files, default 1, counted recursively, dot-files ignored), `verdict` (`words` such as AGREE/DISAGREE, `min` lines, optional `items`, and optional `keys` / `keys_from`: every declared key needs a `key: AGREE|DISAGREE` line, and a line for an undeclared key is refused; `keys_from` is an evidence kind or a JSON file whose top-level keys are the items). Mechanical only: form, not truth. A one-word review fails a declared shape.
- **evidence kinds** (generic packs): the pack names evidence by *kind* (`data`, `script`, `metrics`, `brief`, `review`...) with a default path and a shape; the ticket binds kinds to the task's own paths: `open W --capability ID --bind data=out/raw-x --bind brief=out/report.md`, or later `append W T --bind kind=path` (also together with a `--stage` move; it applies to the stage being left). The pack is never edited per task. Bindings are written on log rows (hashed). `examples/research_brief/` is a generic worked pack.
- **review spec** (optional, on the handoff into a reviewer stage): `append W T --stage review --handoff-to X --spec FILE|JSON` with keys `out_dir` (where the reviewer writes their own work), `sample` (the spot-check sample or the rule for choosing it), `defs` (definitions and tolerances: units, rounding order, population), `extra_files` (files the reviewer must also write, with paths; required at close). Write `"none"` for a key that does not apply. It is stored on the handoff row and `show` prints it prominently. A handoff into review with a missing or empty key prints a hint, never a block.
- **roles** (optional, soft): the pack may name roles, e.g. `doer` and `reviewer`, and give each stage a role. Enforced: nobody who wrote a row in a `doer` stage may write or close a `reviewer` stage, even after a takeover; the doer enters review only by handing off (`append W T --stage review --handoff-to <reviewer>`). Role descriptions are hints shown by `show`.
- **zone** (on a ticket): `worker` = opened by `open`; `hub` = routed by the hook for your harness to dispatch; `owner` = the same drift key came back after two closes, so a person must take it.
- **tamper checks**: tickets keep a hash-chained log plus a `head` (hash and row count) and the top-level `status`/`agent` must match what the log implies. `check` flags edited or removed rows, a removed last row, a hand-edited `status`, and writes by the wrong agent. Scope: this catches accidental edits and drift. Someone who edits the log, `head` and `status` consistently is not detected.

## Commands

```
init    W [--owner N] [--agent N]          install W PACK                 status W
open    W --capability ID [--pack ID] [--version V] [--by N] [--agent N] [--id T] [--bind KIND=PATH ...] [--acceptance [--evidence PATH ...]]
check   W [--no-fix] [--no-append] [--close T]
claim   W T [--by N]                       close W T [--by N] [--note TEXT] [--evidence PATH ...]
append  W T [--by X] [--status S] [--stage ID] [--note TEXT] [--handoff-to Y] [--bind KIND=PATH ...] [--spec FILE|JSON] [--evidence PATH ...]
show    W T                                (contract, stage, handoff note, evidence status, method section)
options anywhere: --core PATH, --subprocess
```

Unknown options are rejected with a `Fix:`.

## Layout

```
PROTOCOL.md    the protocol (v0.9.1)       SKILL.md   agent-facing usage
PACKS.md       pack and domain/ layout     policy.json  default autofix/route/block/info map + hints
schemas/       pack / host-index / ticket  hook/      the hook + CLI (stdlib)
examples/      ok/, cases/ (32), staged_pack/  tests/     run_examples.py
tools/         build_dist.py               INTEGRATION-TEST.md   what was run
```

## Distributions

`python tools/build_dist.py --out DIR` writes `<NAME>-<version>.zip` (everything) and `<NAME>-slim-<version>.zip` (runtime, schemas, policy, docs and four example packs; under 100 files for tools that cap a skill folder). The slim zip has no `tests/`.

## Test / rebuild

- `CORE_PATH=/dir/containing/harness python tests/run_examples.py` (needs test-only `jsonschema`; set `PROFILES_DIR=<folder of pack folders>` to also install your own packs).
- `python examples/_build.py /path/to/a/Core/domain/dir` regenerates `examples/`.
- Optional adapters (Drive file copy, schedules) live outside this package; see PROTOCOL.md section 0.

## Working modes compared with the source system

This package was extracted from a larger Core + host system. It keeps the same working modes, lighter: the machine checks only what must not drift, the pack's skill carries the rest.

| Mode | Source system (Core + host) | This package | Enforced here | Left to the skill / reviewer |
|---|---|---|---|---|
| Staged route | node graph (`nodes.json`: owner, required inputs, outputs, `next_actions`, `return_to`); host select / work / resume / submit; phased handoff packets | pack `stages` list; `append --stage`; going back = rework | stage order, no skipping non-optional stages | how each stage is done |
| Per-stage gate | pure gate predicates (PASS / FAIL / UNKNOWN, fail-closed, no gate = UNKNOWN) bound to output claims | the leaving stage's evidence must exist and match its shape; same at close | existence + shape | whether the content is right |
| Evidence | typed refs hash-bound to a fixed artifact world; typed limitations (scope, unknown, waiver with approver); basis rechecked at submit | workspace paths, recorded on the close row; ticket log is hash-chained | path exists inside the workspace; shape | no content hashing of evidence files |
| Roles | node owner and declared output owner; `writer_id` on writes; author vs independent reviewer in handoffs (identity strings not authenticated) | single writer `ticket.agent`; pack roles `doer` / `reviewer` | reviewer is not anyone who wrote a doer stage; holder-only writes | role descriptions (hints in `show`) |
| Handoff | packets passed phase to phase with expected hashes | handoff row in the ticket log + `show`; takeover via `claim` (logged) | only the holder writes; takeover is visible | what the note says |
| Authority | recommendation < selection < path-local gate < canonical gate (monotonic) | policy tiers info / route / block / autofix; hints never block | block tier stops close | — |
| Escalation to a person | owner decisions (ASK) | `zone: owner` after a drift key returns twice | owner-only claim | — |
| Admission history / receipts | opt-in receipt history with commit markers and supersedes | none; the append-only ticket log is the record | — | — |
| Identity | host-supplied writer, not authenticated | `--by` / `LOOM_AGENT` / default, not authenticated | defaults marked; reviewer stage needs an explicit name | real identity is the harness's job |

## Status (v0.9.1)

Works as a one-shot stdlib CLI on Python 3.10+ against Core `harness` `>=0.3.5,<0.4.0`.

Limits (verified): the framework does not dispatch workers or sandbox; that stays with each agent's harness. Windows is covered by path/encoding emulation in tests, not a native run. Pack-root `capability.json` is compared only on `cap.*` references and the method-pack id. Tamper checks are not tamper-proof (see above). Identities are names, not authentication: reviewer != doer stops honest mistakes, not an agent that lies about its name. Shapes check form, not truth. The example domain under `examples/` is a neutral toy; real Core integration was exercised only against Core 0.3.8. Core itself is not bundled.
