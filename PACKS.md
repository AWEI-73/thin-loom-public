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
