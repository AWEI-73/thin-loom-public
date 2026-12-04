# research-brief

A generic route: pull data with a script, compute, interpret, have someone else recompute and review.
The pack names *roles* of evidence (kinds); each task binds them to its own paths when the ticket is opened
(or later, on any stage move). No pack edit per task.

| kind | default path | stage | shape |
|---|---|---|---|
| data | out/data | collect | a folder with at least 1 file |
| script | out/compute.py | compute | exists |
| metrics | out/metrics.json | compute | exists; its top-level keys are the items the reviewer must cover |
| brief | out/brief.md | interpret | >= 10 lines; headings Numbers / Reading / Limits (or 數字 / 解讀 / 限制) |
| review | out/review.md | review | >= 15 lines; a Conclusion heading; one `key: AGREE|DISAGREE` line for every key of the metrics file |

```
python hook open W --capability research-brief --bind data=out/raw-2026-12 --bind brief=out/report.md
python hook append W t-0001 --stage compute --note "pulled X from Y on <date>"
```

## collect
Fetch raw data from a named source with a script. Record dataset, parameters, date range and pull time next to the data (a SOURCES.txt in the folder is enough). Save raw files unchanged. Never type numbers by hand. Secrets (tokens) go in environment variables, never in files.

## compute
Write the script that turns the raw data into the metrics file, and run it. Keep `metrics.json` flat enough that its top-level keys name the numbers a reviewer has to check (one key per number or per table); nested detail may sit under a key.

## interpret
Write the brief: the numbers (from the metrics file only), what they say, and the limits (scope, data source, units, approximations). Observation, not advice. State every deviation from the plan.

## review
You did not do the work. Recompute every key with your own code and your own pulls (do not rerun the author's script). Write the review file: one line per metrics key in the form `key: AGREE ...` or `key: DISAGREE ...` with your number next to theirs, then a Conclusion heading with the overall verdict and every DISAGREE with its cause. Follow the review spec on the ticket (`show` prints it) for the output folder, the sample, definitions, tolerances and extra files. This gate checks form, not truth.
