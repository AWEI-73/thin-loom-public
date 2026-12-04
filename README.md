# README

Small protocol + hook for skill packs and tickets, on top of Core (`harness`, `>=0.3.5,<0.4.0`; external, not bundled).
The product name lives only in `product.json` -> `NAME`. Rename it there; nothing else changes.

The protocol steers direction: where work goes, where it is handed off, what is blocked. How work is done is left to each agent's own harness. This package does not dispatch workers, does not sandbox, runs no daemon, cron or notifications.

Needs: Python 3.10+ standard library, files in one local folder, exit codes + JSON. Core must be installed, or set `CORE_PATH` (folder that contains `harness`) or pass `--core PATH`.

## Quickstart (5 commands)

`P` = this folder, `W` = a workspace folder (will be created), `PACK` = a pack folder with `pack.json`.

```
python P/hook init    W                     # 1. empty workspace
python P/hook install W PACK                # 2. copy + register the pack (Core pack or method-only pack)
python P/hook open    W --capability ID     # 3. open a ticket (prints its id, e.g. t-0001)
python P/hook check   W                     # 4. run the hook
python P/hook close   W t-0001              # 5. close the ticket (refused if check would block)
```

If `check` exits 4 it opened hub tickets: `python P/hook status W` shows what each needs and the exact `claim` command. Fix the cause and rerun `check` — tickets whose drift key is gone are closed automatically (or `python P/hook close W <hub-id>`).

Every command prints JSON on stdout and a short human summary on stderr. Errors say `Fix:` with the command to run.
Exit codes: 0 pass | 2 block or refused | 3 usage/tool error | 4 routed to hub/.

`close` to `done` is refused (exit 2) whenever `check` would exit 2 (block-tier drift, including Core not found). Route-tier drift (exit 4) does not stop a worker ticket from closing; a hub ticket still only closes when its drift key is gone. There is no override flag: to abandon work, use `--status cancelled`, which is allowed even when check would block.

`done` means the flow closed the ticket. It does **not** mean the work was verified, unless the ticket was opened with `--acceptance`. Then `done` is refused until evidence exists: an `--evidence PATH` that is a file in the workspace, and/or a path listed in `contract.acceptance.evidence` or `artifacts[].path`. The paths are recorded on the close log row. Tickets opened without `--acceptance` behave as before.


## Commands

```
init    W [--owner N] [--agent N]       install  W PACK                  status W [--json]
open    W --capability ID [--pack ID] [--version V] [--agent N] [--id T]
check   W [--no-fix] [--no-append] [--close T]      claim W T [--by N]
open    … [--acceptance] [--evidence PATH]          close W T [--by N] [--note TEXT] [--evidence PATH]
append  W T [--by X] [--status S] [--note TEXT] [--handoff-to Y]
options anywhere: --core PATH, --subprocess
```

## Layout

```
PROTOCOL.md    the protocol (v0.8)         SKILL.md   agent-facing usage
policy.json    default autofix/route/block/info map + hints (override per workspace, plus `waive`)
schemas/       pack / host-index / ticket  hook/      the hook + CLI (stdlib)
examples/      ok/ + cases/ (32 overlays)  tests/     run_examples.py
INTEGRATION-TEST.md   what was run against real profiles
```

## Test / rebuild

- `CORE_PATH=/dir/containing/harness python tests/run_examples.py` (needs test-only `jsonschema`; set `PROFILES_DIR=<dir of real profiles>` to also install real packs).
- `python examples/_build.py /path/to/a/Core/domain/dir` regenerates `examples/`.
- Optional adapters (Drive file copy, schedules) live outside this package; see PROTOCOL.md section 0.

## Status (v0.8.2)

Works as a one-shot stdlib CLI on Python 3.10+ against Core `harness` `>=0.3.5,<0.4.0`. Walked end-to-end: install a Core pack and a method-only pack, open/handoff/close tickets, upgrade a pack beside an older version, route a broken module graph through the hub (including escalation after two closes), and fail clearly when Core is missing or out of range. `close` to `done` now follows the same block-tier result as `check`. Optional `--acceptance` on a ticket means `done` requires existing evidence paths.

Limits (verified): the framework does not dispatch workers or sandbox; that stays with each agent's harness. Windows is covered by path/encoding emulation in tests, not a native run. Pack-root `capability.json` is compared only on `cap.*` references and the method-pack id. Real third-party profiles are an optional test (`PROFILES_DIR`) and are not shipped here. Core itself is not bundled — install `harness` or set `CORE_PATH`.
