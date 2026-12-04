# Pack layout

A pack is a folder you install with `python hook install W PACK`. It is copied to `W/packs/<packId>/<version>/` and registered in `W/host-index.json`. Never edit an installed version; install a new version beside it.

## Two kinds

| Kind | Folder | Needs Core |
|---|---|---|
| Method-only pack | `pack.json` + a method file (`SKILL.md` or `profile.md`), optional `capability.json`, `references/`, `scripts/` | No. File-level checks only. |
| Core pack | the same, plus `domain/` (a Core domain) | Yes, for `check` (Core validates the domain). |

A "Core domain" is a `domain/` folder holding `manifest.json`, `nodes.json` or `capabilities.json` (a `domain/` with other files, such as a note, does not count). `check` only asks for Core when some installed pack has a Core domain. A workspace of method-only packs runs, closes tickets and verifies acceptance evidence with no Core installed.

## pack.json

```json
{ "packId": "note", "version": "1.0.0", "minimumCoreVersion": "0.3.5", "files": ["SKILL.md", "pack.json"] }
```

`packId` and `version` are required. `minimumCoreVersion` and `files` are recommended (missing = info). Files listed in `files` (or `methods`) must exist, otherwise `pack_file_missing` routes to the hub. Any other field is yours.

## capability.json (optional, at the pack root)

Method-only pack: `{"id": "<registered capability id>"}`. The id must equal the registered `capability_id`, otherwise `capability_mismatch` routes. For a Core pack, any `cap.*` ids mentioned must exist in the Core catalog.

## domain/ (Core pack)

```
domain/
  manifest.json          domain name, vocabulary (artifact roles, next actions)
  nodes.json             the graph: one record per node
  capabilities.json      the capabilities this pack offers (what gets registered)
  node-placements.json   pitfalls.json   gates.py   (as the Core domain needs them)
```

The formats belong to Core. The working reference is `examples/ok/packs/demo/1.0.0/domain/`; copy it as a starting point. Excerpts:

`nodes.json` (a list of nodes; `return_to` must name nodes in the same file):

```json
{ "node_id": "intake", "owner": "owner", "required_inputs": [],
  "outputs": [ { "role": "subject_brief", "must": [ { "claim_id": "names_a_topic", "gate": "gate.brief_present" } ] } ],
  "gates": ["gate.brief_present"], "next_actions": ["gather_needs"], "forbidden_writes": ["deliverable"], "return_to": [] }
```

`capabilities.json` (a list; `inputs` that no node produces are treated as supplied from outside the workspace):

```json
{ "capability_id": "cap.example.outline.v1", "nodes": ["design"], "inputs": ["subject_brief"], "outputs": ["work_plan"],
  "when": "a subject brief exists and no work plan has been written yet", "stop_if": "the brief names an outcome the plan cannot express",
  "execution_class": "hybrid", "maturity": "experimental", "role": "operation",
  "method_ref": "references/outline.md" }
```

`method_ref` (optional) is a path relative to the `domain/` folder. If the file is missing, `check` blocks with `stale_or_dead_ref`. A value containing `:` is treated as a non-file reference and not checked.

## Stages, roles and evidence shapes (optional, in pack.json)

```json
{
 "roles": { "doer": "collects, computes, writes the brief", "reviewer": "did not do the work; recomputes and writes one AGREE/DISAGREE line per number" },
 "stages": [
  { "stage_id": "collect",   "role": "doer", "evidence": ["out/data.csv"] },
  { "stage_id": "compute",   "role": "doer", "evidence": ["out/compute.py"] },
  { "stage_id": "polish",    "role": "doer", "optional": true },
  { "stage_id": "interpret", "role": "doer", "evidence": [ { "path": "out/brief.md", "shape": { "headings": ["Numbers", "Reading", "Caveats"], "min_lines": 10 } } ] },
  { "stage_id": "review",    "role": "reviewer", "evidence": [ { "path": "out/review.md", "shape": { "verdict": { "words": ["AGREE", "DISAGREE"], "min": 5 }, "headings": ["Conclusion"] } } ] }
 ]
}
```

- `stage_id` names a stage; the order of the list is the route. `optional: true` lets the ticket skip it.
- `evidence`: workspace paths (relative to the workspace folder). A plain string only needs to exist; an object may add a `shape`.
- `shape` keys: `min_lines` (non-empty lines), `headings` (text each Markdown heading must contain), `patterns` (regexes that must match), `folder`, `verdict`. Nothing else is accepted (`pack_stages_invalid` routes).
- `folder`: `true` or `{"min_files": N}`. The path must be an existing folder with at least N files (default 1), counted recursively; dot-files do not count. It cannot be combined with file shapes; a file shape on a folder, or `folder` on a file, fails.
- `verdict`: `words` (default AGREE/DISAGREE), `min` lines containing one, `items` (each needs a verdict line), and the optional key rule: `keys` (list) and/or `keys_from` (an evidence kind, or a JSON file path; its top-level keys are added). With a key rule, only lines of the form `key: AGREE ...` (list markers, backticks and `**` tolerated) count; every key needs one, and a line `other: AGREE` for an undeclared key fails. Lines that merely contain the word (a conclusion paragraph) are ignored. This is still form, not truth: it shows each item was addressed, not that the number was recomputed.
- `role`: free names; `doer` and `reviewer` have one enforced rule: nobody who wrote a `doer` stage may write or close a `reviewer` stage. Other roles are hints.
- Method sections: `show` prints the section of `SKILL.md` (or `profile.md`, or the first file in `methods`) whose heading contains the stage id, e.g. `## review`.
- Method sections: as above. Worked examples: `examples/staged_pack/` (fixed paths) and `examples/research_brief/` (generic, kinds).

## Evidence kinds (generic packs)

An evidence entry may name a `kind` instead of (or with) a path: `{ "kind": "brief", "path": "out/brief.md", "shape": {...} }`. `path` is then the default. A kind names one path across the whole pack (no duplicates). The ticket binds kinds to the task's paths: `open W --capability ID --bind brief=out/report.md`, later `append W T --bind kind=path` (accepted on any append, including a `--stage` move, where it applies to the stage being left). The latest binding wins. Bindings are recorded on hashed log rows (field `bind`); `show` lists kind -> path; a kind with neither binding nor default is `not bound` and blocks its stage gate until bound. `verdict.keys_from` may name a kind (e.g. `"metrics"`) and follows its binding. Paths must be relative to the workspace and contain no `..`. A pack that only uses kinds needs no edit per task.

## Review spec (on the ticket, not in the pack)

When a pack declares a `reviewer` stage, the handoff into it may carry a review spec: `append W T --stage review --handoff-to X --spec FILE|JSON`. Keys (a handful, all optional but hinted when missing or empty; write `"none"` when not applicable): `out_dir` (the reviewer's own output folder), `sample` (the spot-check sample or the rule for choosing it), `defs` (definitions and tolerances: units, rounding order, population), `extra_files` (list of paths or `{"path", "what"}` the reviewer must also write; they must exist at close). Stored on the handoff log row (`spec`; the latest one counts) and printed by `show`. A handoff into review without a complete spec prints a hint (never a block).

## Agent registry

The first `--handoff-to NAME` for a name not in `host-index.json` `agents` (or owner/writer_id) adds it and records `agent_registered` on that log row. A name within a small edit distance of a known agent (1, or 2 for names of 8+ characters) also prints a typo warning; it is still registered.
