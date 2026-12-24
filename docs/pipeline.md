# Pipeline

The pipeline is a set of numbered scripts in `bushchorus/scripts/`. `run_all.py` runs them in
order for each detector, and each one can also be run alone.

## Contents

- [Run the whole pipeline](#run-the-whole-pipeline)
- [Stages](#stages): what each step does.
- [Before the first step](#before-the-first-step): the checks `run_all.py` makes.
- [What step 3 keeps](#what-step-3-keeps)
- [Re-running part of the pipeline](#re-running-part-of-the-pipeline)
- [When a run stops or a step fails](#when-a-run-stops-or-a-step-fails)

A first run needs none of this: its two commands are in the getting-started guide's
[4. Run the pipeline](getting-started.md#4-run-the-pipeline) step.

Some terms used throughout:

- A **deployment** is one location's folder of recordings, `<site>/<location>`, listed in the
  local settings file, `bushchorus/local/deployments.local.toml` (see the data organisation
  guide's section on [the local settings file](data-organization.md#the-local-settings-file)).
- A **detector profile** is one of the four detectors and its settings: `birds` (BirdNET 2.4),
  `frogs` (VicFrogNET), `birdnet3` (BirdNET 3.0) or `perch` (Perch 2.0). The `--profile` and
  `--profiles` options below take these names. The models are described in the [detectors guide](detectors.md).
  A **site profile** is the file `local/profiles/<site>.toml`.
- The **detection store** is the database of a detector profile's detections,
  `local/results/<profile>/detections.sqlite`.
- The **review app** plays each detection for a person to accept or reject (see the
  [review app user guide](review-app-user.md)).

## Run the whole pipeline

Work from the `bushchorus/` folder, inside the repository's top folder, with the environment
active:

```bash
conda activate bushchorus_env
cd bushchorus
```

The two commands of a first run, `step01_inventory.py` and then
`run_all.py --profiles birds frogs`, are in the getting-started guide's [4. Run the pipeline](getting-started.md#4-run-the-pipeline)
step. `run_all.py` does not run step 1. It runs steps 2 to 11 over every deployment not marked
`skip = true`. Name the detector profiles you want: a run with no `--profiles` includes all
four. Until Perch's packages are installed, its steps fail and the run ends with a non-zero
status. Every option of every script is in the [scripts reference](scripts-reference.md).

## Stages

For each detector profile, `run_all.py` runs steps 2, 3 and 5, then steps 7, 6, 8 and 10 in
that order. Step 11 runs once, after the last detector profile. There is no step 4 or 9.

Each row is one step: its script and what it does.

| Step | Script | What it does |
|------|--------|--------------|
| 1 | `step01_inventory.py` | Lists every WAV of every deployment in `local/reports/inventory.csv`, with its start time, size, sample rate, gain and position. The reports read it for recorded hours, and the review app for its effort chart. Not run by `run_all.py`. |
| 2 | `step02_run_birdnet.py` | Runs the detector, whichever of the four it is, over each deployment's recordings and writes one results CSV per WAV under `local/results/<profile>/raw/<site>/<location>/`. A WAV that already has a results CSV is skipped. |
| 3 | `step03_aggregate.py` | Rebuilds the detection store and `detections.csv` from every raw results CSV of the detector profile. Works out each detection's time and attaches the deployment's position. See [What step 3 keeps](#what-step-3-keeps). |
| 5 | `step05_report.py` | Writes the summary tables and charts in `local/reports/<profile>/` from the detection store. |
| 7 | `step07_vicfrognet_reference_clips.py` | `frogs` only, and only when the optional VicFrogNET training data is in `models/vicfrognet/training_data/` (see the [getting-started guide](getting-started.md#2-get-the-frog-model-vicfrognet)): installs training clips as the reference calls for the frogs detected. |
| 6 | `step06_reference_calls.py` | Fetches reference recordings from online recording libraries for each detected species that has none. |
| 8 | `step08_species_photos.py` | Fetches one openly licensed photo for each detected species that has none. |
| 10 | `step10_conservation_status.py` | Looks up each detected species' conservation listing in the Atlas of Living Australia. It does nothing unless the environment variable `BUSHCHORUS_COUNTRY_CODE` is `AU` or `BUSHCHORUS_ALA_REGION` is set (see the environment guide's [Settings](environment.md#settings) section). |
| 11 | `step11_reconcile_reviews.py` | Reports the review app's verdicts, and the reference-call folders, that the rebuilt detection stores have no detection for. It changes nothing. |

Steps 6, 8 and 10 fetch from the internet. `run_all.py --no-resources` skips steps 6, 7, 8 and
10. How the sources are chosen is in the [reference calls guide](reference-calls.md).

Step 2 differs by detector profile: `birds` and `birdnet3` use a range filter, and `perch` is
held to a species list. See the detectors guide's [Birds](detectors.md#birds-birdnet-24) and [BirdNET 3.0](detectors.md#birdnet-30-birds-frogs-mammals-and-insects) sections.

```text
recordings ─► step 1 ─► local/reports/inventory.csv
recordings ─► step 2 ─► raw results ─► step 3 ─► detection store ─┬─► step 5 ─► tables, charts
                                                                  ├─► steps 7, 6, 8 ─► local/clips/
                                                                  ├─► step 10 ─► status list
                                                                  └─► step 11 (report only)
```

Every file and column is listed in the [outputs guide](outputs.md).

## Before the first step

`run_all.py` makes three checks before it analyses anything. Only the first can stop the run.

- **Every deployment in the run has a position.** For a deployment with none, the run asks for
  one at the terminal, and a run with no terminal to ask at stops (details in the AudioMoth
  position setting guide's [When a position is missing](audiomoth-position-setting.md#when-a-position-is-missing) section).
- **Recordings that could be removed from this computer.** This lists the signed-off
  deployments outside this run whose recordings are still on this computer. It applies only
  when the review app is running and a second copy of the recordings exists, and
  otherwise prints a note. `run_all.py --skip-free-disk` turns it off.
- **Reports older than their detections.** Any detector profile, in this run or not, whose
  `local/reports/<profile>/species_summary.csv` is missing or older than its detection store
  gets a warning that names the command to rebuild it.

## What step 3 keeps

- **Times.** A detection's time is its file's start time, read from the file name, plus its
  offset within the file, in the deployment's own time zone. How the zone is chosen is under
  [timezones](data-organization.md#timezones) in the data organisation guide.
- **Confidence floors.** Step 2 saves only detections at or above the detector profile's raw
  floor. Step 3 then applies the detector profile's store floor, where it has a stricter one.
  The values are under [What Bush Chorus does](confidence-thresholds.md#what-bush-chorus-does) in the confidence thresholds guide.
- **Excluded species.** Step 3 leaves out the species listed under `[exclude]` in the site
  profile (see the data organisation guide's section on [excluding species at a site](data-organization.md#excluding-species-at-a-site)).

The raw results keep what step 3 leaves out, so a changed store floor or exclusion list takes
effect the next time step 3 runs, with no new analysis.

## Re-running part of the pipeline

Steps 2, 3, 5, 6, 8 and 10 take `--profile` with one detector profile, and work on `birds`
without it.

**Rebuild the results and reports without analysing again**, after changing an exclusion list
or a store floor. This rebuilds the detection store for one detector profile:

```bash
python scripts/step03_aggregate.py --profile frogs
```

This rewrites that detector profile's tables and charts from the store:

```bash
python scripts/step05_report.py --profile frogs
```

When no detection is left to store, step 3 says so and keeps the previous store.

**Analyse new recordings in one deployment.** `--dep` names the deployments. The other ways to
choose them are in the scripts reference's [`step02_run_birdnet.py`](scripts-reference.md#step02_run_birdnetpy) entry.

```bash
python scripts/step02_run_birdnet.py --dep my-site/dam --profile frogs
```

Follow it with steps 3 and 5 as above.

**Do the same through `run_all.py`.** `--deps` narrows step 2 to the deployments named. The
detection store and reports are still rebuilt from the raw results of every deployment.

```bash
python scripts/run_all.py --profiles frogs --deps my-site/dam
```

**Run another detector on the same recordings.** `--files-of` analyses only the recordings that
another detector profile has results for, so the two can be compared. It does not work with
`perch`.

```bash
python scripts/run_all.py --profiles birdnet3 --files-of birds
```

**Analyse recordings again.** Step 2 skips a WAV that has a results CSV. Delete the file's CSV,
or the deployment's whole folder `local/results/<profile>/raw/<site>/<location>/`, then run
step 2. Deleting that folder and running step 3 is also how a deployment is taken out of the
results.

**Change a floor for one run.** See [what you can change](confidence-thresholds.md#what-you-can-change) in the confidence thresholds guide.

**Leave a deployment out of the frog runs.** Add `frog_skip = true` to its entry in the local
settings file (the data organisation guide's [The local settings file](data-organization.md#the-local-settings-file) section).
`run_all.py` reads it, and step 2 run alone does not.

Steps 6 and 8 skip a species that already has its reference calls or photo. Step 7 reinstalls
the training clips of each detected frog on every run. Step 10 fetches a listing only for the
species it has no row for, unless `run_all.py --refresh` is given.

## When a run stops or a step fails

- **The run stops before step 2** with `ABORT:` and exit status 2 when a deployment has no
  position and there is no terminal to ask at. Give the deployment a position and run again.
- **A step fails.** `run_all.py` prints `WARNING: <script> exited <status>` and goes on to the
  next step, so later steps may work from incomplete results. Everything the run prints is also
  in `logs/run_all_<date and time>.log`, and step 2 keeps its own log there. Fix the cause and
  give the same `run_all.py` command again: step 2 resumes after the files already analysed.
- **Exit status.** `run_all.py` ends with a non-zero status when any of steps 2 to 10 failed.
  Step 11's status is not counted. Step 11 stops with a message when it finds no review
  store, the review app's database of verdicts.
- **A detector profile is skipped.** `frogs` is skipped with a message when the VicFrogNET
  model has not been downloaded. This does not change the exit status.
