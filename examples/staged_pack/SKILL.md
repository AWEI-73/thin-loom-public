# brief (method, staged example)

A short, reproducible observation brief that a second agent checks independently.

## collect
Pull the raw data with a script and save it unchanged as out/data.csv. Note the source, parameters and pull time.

## compute
Compute every number from out/data.csv with out/compute.py. No number in the brief may come from anywhere else.

## interpret
Write out/brief.md with sections Numbers, Reading (what the numbers show, neutral wording) and Caveats (gaps, units, window choice, what was not checked). Then hand over: `append W T --stage review --handoff-to <reviewer> --note "<what to check>"`.

## review
You did not do the work. Recompute the key numbers with your own code from the source, write out/review.md with one AGREE/DISAGREE line per number (both values) and a Conclusion section, then close.
