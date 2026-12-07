# Troubleshooting the pipeline runs

## A stage fails in `submit_chain.sh`
Each stage starts only if the previous one succeeded (`--dependency=afterok`). If a stage fails, the later jobs stay
`PENDING` with reason `DependencyNeverSatisfied` and never start. To recover:
1. Read the stage log in `<run>/logs/` and the program logs (`ics/2lpt.log`, `ics/convert.log`, `ics/readcheck.log`, `nyx/nyx.log`).
2. Cancel the stuck jobs: `scancel <jobids>` (IDs are in `<run>/logs/submitted.txt`).
3. Fix the cause and resubmit from the failed stage: `bash <run>/submit_chain.sh regular <first_stage>` (1 = ICs, 2 = Nyx, 3 = post-processing).
   If the outputs of a stage are complete but only its final check failed, finish the check by hand (see below) and start from the next stage.

## Known issues (fixed)
| Date | Symptom | Cause | Fix |
|---|---|---|---|
| 2026-12-07 | 1024³ `1_ics` jobs exit with code 141 at "[1_ics] check", after 2LPT and the conversion completed | `first=$(ls -v ... \| head -1)` under `set -o pipefail`: with 1024 files `ls` is still writing when `head` exits, gets SIGPIPE (141), and pipefail makes that fatal. With 4 files (64³) `ls` finishes first, so the tests never showed it. | `sed -n 1p` instead of `head -1` (commit 87ea0a1). Runs set up before this commit: regenerate `1_ics.sh` or edit that line. |

Finishing the stage-1 check by hand (runs only the check part of `1_ics.sh`, from the `ics/` folder; seconds on a login node):
```
RUN=<run folder>; cd $RUN/ics
bash -c "set -euo pipefail; RUN=$RUN; $(sed -n '/^echo "\[1_ics\] check/,$p' $RUN/1_ics.sh)"
```
It must end with `[1_ics] OK: ...` and write `nyx/binarymetafile.txt`.
