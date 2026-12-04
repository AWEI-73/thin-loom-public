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

If `check` exits 4 it opened hub tickets: `python P/hook status W` shows what each needs and the exact `claim` command. Fix the cause and rerun `check`; tickets whose drift key is gone are closed automatically (or `python P/hook close W <hub-id>`).

Every command prints one JSON object on stdout and a short human summary on stderr. Errors print `{"ok": false, "rc": N, "error": "...", "fix": "..."}` on stdout and the same text with a `Fix:` line on stderr; the fix commands use the path you invoked.
Exit codes: 0 pass | 2 block or refused | 3 usage/tool error | 4 routed to hub/.

## What the words mean

- **done** is a flow close. It means the ticket was closed while `check` had no block-tier drift. It does **not** mean the work was verified, unless the ticket is acceptance-marked (below).
- **close** (to done) is refused (exit 2) whenever `check` would exit 2, including Core not found when a `domain/` pack is installed. All reasons are listed together, each with a `Fix:`. Route-tier drift (exit 4) does not stop a worker ticket from closing; a hub ticket still closes only when its drift key is gone. There is no force flag.
- **cancel** is `python P/hook append W T --status cancelled --note "why"`. It is allowed even when check blocks, and needs no evidence. (`close` takes no `--status`.)
- **acceptance**: `open W --capability ID --acceptance [--evidence PATH ...]` marks the ticket. Evidence is declared at open: every declared path must exist in the workspace at close, and `close` then needs no `--evidence`. If nothing was declared, pass `close W T --evidence PATH` (an existing file inside the workspace; repeatable, and every path you pass must exist). The paths are written on the close log row. Unmarked tickets are unchanged.
- **identity**: `host-index.json` has `owner` (the person) and `writer_id` (this workspace's default agent name; `init --agent NAME` sets it). `--by` defaults to `writer_id`. `ticket.agent` is who currently holds that ticket (it starts as `writer_id`, or `open --agent NAME`). Only `ticket.agent` (and `owner`) may append.
- **handoff vs takeover**: the holder hands off with `append W T --by <holder> --handoff-to <other>`. If the holder is unavailable, anyone can take over with `claim W T --by <you>`; the log gets a row `takeover from <holder>`. On a `zone: owner` ticket only the owner may claim.
- **zone** (on a ticket): `worker` = opened by `open`; `hub` = routed by the hook for your harness to dispatch; `owner` = the same drift key came back after two closes, so a person must take it.
- **tamper checks**: tickets keep a hash-chained log plus a `head` (hash and row count) and the top-level `status`/`agent` must match what the log implies. `check` flags edited or removed rows, a removed last row, a hand-edited `status`, and writes by the wrong agent. Scope: this catches accidental edits and drift. Someone who edits the log, `head` and `status` consistently is not detected.

## Commands

```
init    W [--owner N] [--agent N]          install W PACK                 status W
open    W --capability ID [--pack ID] [--version V] [--agent N] [--id T] [--acceptance [--evidence PATH ...]]
check   W [--no-fix] [--no-append] [--close T]
claim   W T [--by N]                       close W T [--by N] [--note TEXT] [--evidence PATH ...]
append  W T [--by X] [--status S] [--note TEXT] [--handoff-to Y] [--evidence PATH ...]
options anywhere: --core PATH, --subprocess
```

Unknown options are rejected with a `Fix:`.

## Layout

```
PROTOCOL.md    the protocol (v0.8.3)       SKILL.md   agent-facing usage
PACKS.md       pack and domain/ layout     policy.json  default autofix/route/block/info map + hints
schemas/       pack / host-index / ticket  hook/      the hook + CLI (stdlib)
examples/      ok/ + cases/ (32 overlays)  tests/     run_examples.py
tools/         build_dist.py               INTEGRATION-TEST.md   what was run
```

## Distributions

`python tools/build_dist.py --out DIR` writes `<NAME>-<version>.zip` (everything) and `<NAME>-slim-<version>.zip` (runtime, schemas, policy, docs and two example packs; under 100 files for tools that cap a skill folder). The slim zip has no `tests/`.

## Test / rebuild

- `CORE_PATH=/dir/containing/harness python tests/run_examples.py` (needs test-only `jsonschema`; set `PROFILES_DIR=<folder of pack folders>` to also install your own packs).
- `python examples/_build.py /path/to/a/Core/domain/dir` regenerates `examples/`.
- Optional adapters (Drive file copy, schedules) live outside this package; see PROTOCOL.md section 0.

## Status (v0.8.3)

Works as a one-shot stdlib CLI on Python 3.10+ against Core `harness` `>=0.3.5,<0.4.0`.

Limits (verified): the framework does not dispatch workers or sandbox; that stays with each agent's harness. Windows is covered by path/encoding emulation in tests, not a native run. Pack-root `capability.json` is compared only on `cap.*` references and the method-pack id. Tamper checks are not tamper-proof (see above). The example domain under `examples/` is a neutral toy; real Core integration was exercised only against Core 0.3.8. Core itself is not bundled.
