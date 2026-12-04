# Integration tests

Core `harness` 0.3.8, product v0.9.1, 2026-12-05 (Asia/Taipei). Third-party packs used in optional runs come from an external profile set and are not shipped in this repository. Tests that need them run only when `PROFILES_DIR` points at a folder of packs (`pack.json` in each subfolder); they hash the source tree before and after install and assert it is unchanged.

## Run 7 (v0.9.1): generic pack, review spec, from the all-in-one zip

The example pack `examples/research_brief/` was installed unchanged and a task it had never seen was run on it (collect > compute > interpret > review). The task's paths were bound at open (`--bind data=out/raw-fx --bind brief=out/fx-report.md`); the pack folder was byte-identical afterwards. Hand-over into review carried a review spec (`--spec`: `out_dir`, `sample`, `defs`, `extra_files`); the reviewer's `show` printed it, listed the extra file as missing evidence, and `close` was refused until it existed. The review file was gated by `key: AGREE|DISAGREE` lines for every top-level key of the metrics file. Two identities were played by one operator and the data was a tiny synthetic smoke file; this shows the gates work, not that a reviewer finds real errors. Earlier real runs (a two-agent research task, reviewed from the ticket alone) drove the changes: pack-specific evidence names, a folder-evidence trick, guesswork about the reviewer's output folder, sample, rounding and population, and a false unknown-agent warning.

## Run 6 (v0.9.0): stages, shapes, roles, show, on a real two-agent task

A real research brief (market data from a public API) had been done once on 0.8.3 by one agent and reviewed by a second agent (74 of 74 numbers agreed). Friction from both sides: the instructions lived only in the ticket JSON, `status` did not show them, chat repeated them in a different form, evidence was only checked for existence, the reviewer had to type `--by` on every call, and the pack's method was never shown.

0.9.0 replayed the same task on a copy with a staged pack (collect > compute > interpret > review; roles doer/reviewer; shapes on the brief and the review). One operator played both identities through `LOOM_AGENT`:

| Step | Result |
|---|---|
| leave collect before the CSVs exist | refused, 3 reasons (one per missing file) |
| collect -> interpret (skip compute) | refused: stage order |
| hollow brief (`# brief`) at the interpret gate | refused: min_lines, three missing headings |
| doer enters review without handing off / hands review to itself | refused: role |
| handoff to a misspelled reviewer name | written with a warning; repaired by an explicit, logged takeover |
| reviewer runs `show` | contract, stages, handoff instructions, evidence status with shapes, and the review section of the method; no JSON reading |
| one-word `review.md` | close refused: shape (lines, verdict lines, conclusion heading) |
| doer takes the ticket over and closes | refused: role (reviewer != doer) |
| reviewer closes with the earlier real review | done; `check` PASS |

The review file in the replay is the second agent's earlier review, reused; the replay proves the gates, not a new independent review.

## Run 5 (v0.8.3): fixes from a first-time reader

An independent reader (an AI agent given only README, SKILL and PROTOCOL, with no Core installed) ran six scenarios and reported what blocked or confused it. Each finding became a regression test (section "0.8.3" of `tests/run_examples.py`):

| Finding | Fix | Test |
|---|---|---|
| Method-only workspace demanded Core | Core is required only when an installed pack has `domain/`; check, close and acceptance work without Core for method-only packs | F1 (5 checks) |
| Missing acceptance evidence was hidden behind a block | `close` lists every refusal reason together, each with a Fix | F2 |
| `claim` semantics unclear; wrong-writer Fix pushed `claim` | claim = explicit takeover, always logged as `takeover from X`; owner-zone tickets claimable only by the owner; Fix lists handoff first, claim second | F3 |
| Hand-editing `status` or deleting the last log row went unnoticed | top-level `head` (hash, count) and status/agent are checked against the log; scope stated as accidental edits only | F4a-d |
| Inconsistent errors and Fix commands | every command prints `{ok:false, rc, error, fix}` on error; distinct messages for missing path, file, dir without `pack.json`, invalid JSON; Fix commands use the invoked path; `close --status` points to `append --status cancelled` | F5 |
| Docs gaps | zone values, `writer_id` vs agent, `--by` default, evidence rule, takeover and tamper scope; new `PACKS.md` with domain layout, `nodes.json`, `method_ref` | F6 |
| Too many files for skill upload | `tools/build_dist.py` writes a full zip and a slim zip (under 100 files); the slim zip runs the five-command flow | F7 |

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

`CORE_PATH=<dir with harness> python tests/run_examples.py` (optional `PROFILES_DIR`). Needs the test-only package `jsonschema`. **301 checks** with `PROFILES_DIR`, **287** without; 0 failed.
