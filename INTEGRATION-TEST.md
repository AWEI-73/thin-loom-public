# Integration tests

Core `harness` 0.3.8, product v0.8.2, 2026-12-05 (Asia/Taipei). Third-party packs used in optional runs come from an external profile set and are not shipped in this repository. Tests that need them run only when `PROFILES_DIR` points at a folder of packs (`pack.json` in each subfolder); they hash the source tree before and after install and assert it is unchanged.

## Run 4 (v0.8.2): close follows check blocks; optional acceptance

Same demo pack, two tickets: one unmarked, one opened with `--acceptance`. The unmarked ticket closes as `done`. The marked ticket is refused until an existing `--evidence` path is recorded on the close log row. A declared evidence path that already exists is enough.

A workspace with a ticket, then Core removed: `check` exits 2 (`core_missing`); `close` to `done` now also exits 2 and leaves the ticket open. `cancelled` is still allowed. Route-tier drift (an unregistered leftover pack) does not stop a worker close. Hub tickets still refuse close while their drift key is present.

## Run 3 (v0.8.1): six usage cases on the CLI

Ran from a directory unrelated to the product, using only the commands in README.md.

| Case | Result |
|---|---|
| (a) Solo agent, a Core pack from an external profile set: init, install, open, append, check, close | all exit 0 |
| (b) Handoff `agent-a` → `agent-b` with a wrong-writer attempt, then close | wrong writer refused (rc 2, Fix: names `claim`); new writer closed |
| (c) Install demo 1.1.0 beside 1.0.0 while a ticket still points at 1.0.0 | check exit 0; `open` without `--version` picks 1.1.0; old contract unchanged. A 1.2.0 that drops the domain routes `topology_changed` (exit 4) |
| (d) Introduce a pack cycle, then the hub loop twice, then a third reappearance | related hub tickets open; after 2 closes the first key escalates to `zone=owner`. From 0.8.1, `check` auto-closes every hub ticket whose drift key is gone |
| (e) A Core pack and a method-only pack from an external profile set, two open tickets | check exit 0 (info only if recommended pack fields are missing); both tickets closed. Synthetic demo+note combo also exit 0 |
| (f) No Core / Core 0.4.0 | `init` works without Core; installing a Core pack fails rc 3 naming `CORE_PATH`/`--core`; a method pack installs; `check` is one `core_missing` block. With a copied Core whose `_version` is 0.4.0, install warns and `check` routes `core_out_of_range` only |

## Run 2 (v0.8): CLI from an empty folder

`init`, `install` of a Core pack and a method-only pack (from an external profile set when available, otherwise the bundled demo/note examples), `open`, `check`, `close`. Method packs register as `kind: method`. Root `capability.json` is compared only on `cap.*` references and the method-pack id.

## Test suite

`CORE_PATH=<dir with harness> python tests/run_examples.py` (optional `PROFILES_DIR`). Needs the test-only package `jsonschema`. **163 checks** with `PROFILES_DIR`, **149** without; 0 failed.
