# Scripts reference

This guide covers every pipeline script: what it is for, its options and an example command.
The review app's modules are in the [review app maintainers' guide](review-app-maintainers.md#the-modules).

## Contents

- [Terms](#terms): the words and value forms the entries use.
- [Before the first run](#before-the-first-run): the inventory and, for Perch, the species list.
- [The run](#the-run): `run_all.py`.
- [After a run](#after-a-run): the class file the review app's tabs read.
- [The steps `run_all.py` runs](#the-steps-run_allpy-runs-in-its-order): one entry each, in its
  order.
- [Running several Perch analyses at once](#running-several-perch-analyses-at-once): the batch
  launcher.
- [Occasional](#occasional): the repertoire survey.
- [For maintainers: shared modules](#for-maintainers-shared-modules): what each module does and
  what imports it.
- [For maintainers: recording sources](#for-maintainers-recording-sources): how the code reads a
  deployment's `source`.

The scripts are in `bushchorus/scripts/`. Run them from the `bushchorus/` folder of the clone
with the environment active:

```bash
conda activate bushchorus_env
cd bushchorus
```

## Terms

The words and value forms the entries use:

- A **detector profile** is `birds` (BirdNET 2.4), `frogs` (VicFrogNET), `birdnet3` (BirdNET
  3.0) or `perch` (Perch 2.0). `--profile NAME` takes one detector profile and defaults to
  `birds`. `run_all.py` takes several with `--profiles`, and `step11_reconcile_reviews.py`
  takes `--profile` once per detector profile and defaults to all of them.
- A **site profile** is the file `local/profiles/<site>.toml`. `perch_build_allowlist.py` and
  `build_species_class.py` take one with `--site-profile SITE`.
- An `ID` is a deployment id, `<site>/<location>`. Several ids are separated by spaces.
- The **local settings file** is `bushchorus/local/deployments.local.toml`. A deployment
  **marked `skip`** has `skip = true` there; see the data organisation guide's section on
  [the local settings file](data-organization.md#the-local-settings-file).
- A **detection store** is `local/results/<profile>/detections.sqlite`.
- A species' **reference-clip folder** holds its reference calls, its photo and their credit
  files (the reference calls guide's [File layouts](reference-calls.md#file-layouts) section).
- Files under `models/perch/` ship with the code. A script writes the files it builds under
  `local/models/perch/`.
- A scientific name is given with its space, in quotes: `--species "Litoria ewingii"`.
- In the example commands, a value in angle brackets is a placeholder. The shell refuses a
  command with one left in place.

The step numbers have gaps: there is no step 4 or step 9, and `run_all.py` runs step 7 before
step 6.

## Before the first run

### `step01_inventory.py`

Lists every WAV in every deployment in `local/reports/inventory.csv`, one row per file, and
prints a summary per deployment; a deployment whose folder is missing gets no row and is
printed as `MISSING`. The reports (`step05_report.py`) and the review app's effort
chart read it. Run it before the first run and whenever recordings are added. A deployment
marked `skip` is still listed.

It takes no options:

```bash
python scripts/step01_inventory.py
```

### `perch_build_allowlist.py`

Builds the species list that limits Perch, from records of the species found near a position,
and writes it to `local/models/perch/allowlist.txt`, with the source names that match no Perch
class in `unmatched_names.txt` beside it. The position, radii and sources come from a site
profile. What the sources and settings mean is in the data organisation guide's section
[The species list for Perch](data-organization.md#the-species-list-for-perch). Without the list, a `perch` run keeps every one of Perch's species
and the results are very noisy. Perch's settings and confidence floors are in the environment
guide's [Perch 2.0](environment.md#perch-20) section.

This builds the list from a site profile:

```bash
python scripts/perch_build_allowlist.py --site-profile <site>
```

An option marked with a key overrides that key of the site profile, and the default shown
applies when the site profile gives none.

- `--site-profile SITE` — read the site profile `local/profiles/<SITE>.toml` (default
  `example-site`).
- `--lat LAT --lng LNG` — use this position and read no site profile.
- `--from-deployments` — use the position of every deployment not marked `skip`. The radius,
  sources and settings still come from `--site-profile`.
- `--radius KM` — key `radius_km` (default 25).
- `--sources LIST` — key `enabled`, separated by commas: `ala`, `inat`, `birdnet`,
  `vicfrognet`, `curated` (default with `--lat` and `--lng`: `inat,birdnet`;
  otherwise all but `inat`).
- `--inat-min-count N` — key `inat_min_count`, the records a species needs at the `ala` and
  `inat` sources (default 2).
- `--sf_thresh F` — key `sf_thresh`, the occurrence threshold of BirdNET's range list
  (default 0.01).
- `--iconic-taxa LIST` — key `iconic_taxa`, the taxon groups asked of the `ala` and `inat`
  sources, separated by commas (default `Aves,Amphibia,Mammalia,Reptilia`).
- `--curated PATH` — key `curated` (default `models/perch/au_feral_canids.txt`).
- `--out-dir DIR` — where the two files are written (default `local/models/perch`).
- `--dry-run` — query the sources and print counts; write nothing. It reads Perch's class
  names from `models/perch/perch_classes.txt`, which a previous full run cached, instead of
  loading the model.
- `--print-sources` — print the resolved position, sources and settings, then exit.

## The run

### `run_all.py`

Runs the pipeline's steps for each detector profile over the deployments, in the order the
pipeline guide's [Stages](pipeline.md#stages) section gives. It does not run
`step01_inventory.py`. Everything the run prints is also written to
`logs/run_all_<timestamp>.log`.

This runs the bird detector for one deployment and rebuilds the results and reports, skipping
the per-species steps:

```bash
python scripts/run_all.py --profiles birds --deps <site>/<location> --no-resources
```

- `--profiles NAME …` — the detector profiles to run, separated by spaces (default: all four).
- `--files-of NAME` — analyse only the recordings that this detector profile has results for.
  Name the detectors to run with `--profiles` as well, because `perch` does not take it.
- `--deps ID …` — the deployments to analyse (default: every deployment not marked `skip`).
- `--threads N` — analyser threads, passed to `step02_run_birdnet.py` (default 8).
- `--no-resources` — skip the per-species steps: `step07_vicfrognet_reference_clips.py`,
  `step06_reference_calls.py`, `step08_species_photos.py` and
  `step10_conservation_status.py`.
- `--refresh` — fetch every species' conservation status again
  (`step10_conservation_status.py --refresh`).
- `--review-url URL` — the review app asked which deployments are signed off (default
  `BUSHCHORUS_REVIEW_URL`, else `http://localhost:8000`).
- `--skip-free-disk` — skip the signed-off check.

`--deps` limits which deployments are analysed; the results and reports are still rebuilt from
every deployment's raw results (the pipeline guide's [Re-running part of the pipeline](pipeline.md#re-running-part-of-the-pipeline) section).

Before it analyses anything, `run_all.py` checks that every deployment in the run has a
position (what it asks is in the AudioMoth position setting guide's [When a position is missing](audiomoth-position-setting.md#when-a-position-is-missing)
section), lists the deployments signed off in the review app whose recordings are still on
local disk, and warns about reports older than their detection store (both in the pipeline
guide's [Before the first step](pipeline.md#before-the-first-step) section).

What happens when a step fails or a detector profile is skipped is in the pipeline guide's
[When a run stops or a step fails](pipeline.md#when-a-run-stops-or-a-step-fails) section. Each step runs at its own confidence
floor; `run_all.py` has no option for it.

## After a run

### `build_species_class.py`

Writes `local/models/perch/species_class.csv`, the class (`bird`, `frog`, `mammal` or `other`)
of every species in the four detection stores. The review app sorts species into its class tabs
from this file and shows a species the file lacks under `other`, and
`step06_reference_calls.py` reads it for `--audition` and `--skip-covered`. `run_all.py` does
not run it: run it after a run, so the tabs hold every species. A species listed in
`models/perch/class_overrides.csv` takes the class given there.

Frogs come from the VicFrogNET labels and the `frogs` detection store, birds from the BirdNET
labels and the `birds` detection store, and mammals from `models/perch/au_feral_canids.txt` and
Atlas of Living Australia records around a position. A species in none of these takes the class
BirdNET 3.0's label list gives it, once BirdNET 3.0 has been run. Every run prints the count in
each class and the species that fell to `other`.

This builds the file around a site profile's position:

```bash
python scripts/build_species_class.py --site-profile <site>
```

- `--site-profile SITE`, `--lat LAT --lng LNG` or `--from-deployments` — the position to search
  around, as for `perch_build_allowlist.py` (default `--site-profile example-site`).
- `--out PATH` — the file to write (default `local/models/perch/species_class.csv`).
- `--dry-run` — print the counts and write nothing.

## The steps `run_all.py` runs, in its order

### `step02_run_birdnet.py`

Runs one detector over deployment folders and writes one results CSV per WAV to
`local/results/<profile>/raw/<site>/<location>/`. Each run logs to a new file in `logs/` and
appends one timing row per deployment to `logs/perf.csv`.

This analyses one deployment with the bird detector:

```bash
python scripts/step02_run_birdnet.py --dep <site>/<location> --profile birds
```

- `--pilot`, `--all` or `--dep ID …` — which deployments to analyse; one of the three is
  required. `--pilot` takes the first deployment in the local settings file, and `--all` every
  deployment not marked `skip`. A deployment marked `skip` that `--dep` names is left out.
- `--profile NAME`
- `--min_conf F` — the confidence floor the results are written at (default: 0.5 for `birds`
  and `frogs`, 0.25 for `birdnet3`, 0.99 for `perch`).
- `--threads N` — BirdNET analyser threads (default 8). The `perch` detector profile does not
  use it.
- `--files-of NAME` — analyse only the recordings that this detector profile has results for.
  The `perch` detector profile does not take it.

Re-running: a WAV that already has a results CSV is skipped. To analyse it again, delete its
results CSV, then rebuild the results and reports with `step03_aggregate.py` and
`step05_report.py` (the pipeline guide's [Re-running part of the pipeline](pipeline.md#re-running-part-of-the-pipeline) section).

Run directly, this script does not run `run_all.py`'s position check (the AudioMoth position
setting guide's [When a position is missing](audiomoth-position-setting.md#when-a-position-is-missing) section).

### `step03_aggregate.py`

Rebuilds the detection store and `local/results/<profile>/detections.csv` from every raw
results CSV of the detector profile, whichever deployments were just analysed. Detections of a
species the site profile excludes are dropped (the data organisation guide's
[Site profile](data-organization.md#site-profile) section). When no detection survives, the script writes nothing and
the previous store stays.

This rebuilds the bird results:

```bash
python scripts/step03_aggregate.py --profile birds
```

- `--profile NAME`
- `--min_conf F` — drop detections below this confidence (default: 0.5 for `birdnet3`; 0.999
  for `perch`, above the 0.99 `step02_run_birdnet.py` writes at, which the environment guide's
  [Perch 2.0](environment.md#perch-20) section explains; no floor for `birds` and `frogs`).

### `step05_report.py`

Writes the summary tables and charts in `local/reports/<profile>/` from the detection store.
The files are listed in the outputs guide's [Reports](outputs.md#reports) section, and the units counted are in the
[counting units guide](counting-units.md).

This rebuilds the bird reports:

```bash
python scripts/step05_report.py --profile birds
```

- `--profile NAME`

### `step07_vicfrognet_reference_clips.py`

Installs clips from the VicFrogNET training set as the reference calls of the frogs in the
`frogs` detection store, replacing a species' existing reference clips. See the reference calls
guide's section on [frogs](reference-calls.md#frogs-step07_vicfrognet_reference_clipspy).

This installs three clips for each of the 16 VicFrogNET species:

```bash
python scripts/step07_vicfrognet_reference_clips.py --all-species
```

- `--source DIR` — the unzipped training data (default `models/vicfrognet/training_data`; the
  reference calls guide's [Frogs](reference-calls.md#frogs-step07_vicfrognet_reference_clipspy) section says where to get it).
- `--top N` — clips per species (default 3).
- `--all-species` — install for all 16 VicFrogNET species (default: the species in the `frogs`
  detection store).

### `step06_reference_calls.py`

Fetches reference recordings for the species in a detector profile's detection store, from
Xeno-canto or iNaturalist (sources and ranking in the reference calls guide's
[Reference calls from Xeno-canto](reference-calls.md#reference-calls-from-xeno-canto-step06_reference_callspy) section, the files written in its [File layouts](reference-calls.md#file-layouts) section, the API
key and other settings in its [Settings](reference-calls.md#settings) section). It also adds the common names it finds to
`local/models/perch/species_common.csv`.

This fetches one species' reference calls again:

```bash
python scripts/step06_reference_calls.py --profile birds --species "<scientific name>" --force
```

- `--profile NAME`
- `--force` — fetch again for a species that already has a reference.
- `--species NAME` — only this scientific name. It must be a species in the detection store.
- `--species-file PATH` — only the scientific names listed in this file, one per line; a line
  starting with `#` is ignored. Combines with `--species`.
- `--clips N` — reference clips to keep per species (default 3). Without a Xeno-canto API key
  a species gets one.
- `--audition N` — download N times `--clips` candidates and score each with a detector
  (default 0: no audition). See the reference calls guide's [Auditioning candidates](reference-calls.md#auditioning-candidates) section.
- `--skip-covered` — skip a species another detector profile already has a reference for. See
  the reference calls guide's [Species another detector profile already covers](reference-calls.md#species-another-detector-profile-already-covers) section.
- `--check-verdicts` — fetch nothing. Check each verdict on a reference recording against the
  clip on disk and print its status. See the reference calls guide's [Reviewer verdicts](reference-calls.md#reviewer-verdicts) section.

For a frog, the next `frogs` run of `run_all.py` replaces these clips with
`step07_vicfrognet_reference_clips.py`'s.

### `step08_species_photos.py`

Fetches one openly licensed photo per detected species for the review app's species page.
Sources and licences are in the reference calls guide's section on [species photos](reference-calls.md#species-photos-step08_species_photospy).

This fetches one species' photo again:

```bash
python scripts/step08_species_photos.py --profile birds --species "<scientific name>" --force
```

- `--profile NAME`
- `--force` — fetch again for a species whose reference-clip folder already holds a `_PHOTO_*`
  file (default: that file is kept, one the reviewer put there included).
- `--species NAME` — only this scientific name.

### `step10_conservation_status.py`

Fetches each detected species' conservation status from the Atlas of Living Australia into
`local/reports/<profile>/conservation_status.csv`, for the species that file has no row for
(the reference calls guide's [Conservation status](reference-calls.md#conservation-status-step10_conservation_statuspy) section). It does nothing unless
`BUSHCHORUS_COUNTRY_CODE` is `AU` or `BUSHCHORUS_ALA_REGION` is set. The same lookup adds a
common name to `local/models/perch/species_common.csv` for a species with none.

This fetches every bird's status again:

```bash
python scripts/step10_conservation_status.py --profile birds --refresh
```

- `--profile NAME`
- `--refresh` — fetch every species again.
- `--species NAME` — fetch this scientific name again, and no other.

### `step11_reconcile_reviews.py`

After a detection store is rebuilt, some review verdicts and some reference-clip folders may
match no detection in it. This script lists them. For each detector profile it counts the
review verdicts that are matched, orphaned (the store holds no detection of the same
deployment, file, start time and species), drifted (the detection's confidence changed) and
unchecked (the detector profile has no store). It also lists the species each site profile
excludes and warns about reports older than their detection store. It opens every store
read-only and deletes nothing.

The verdict database is the review app's `reviews.sqlite`, in the folder
`BUSHCHORUS_REVIEW_DIR` names (the review app installation guide's [Configuration](review-app-install.md#configuration) section). When
no verdict database exists yet, as before the review app has been used, the script stops with a
message that says so.

This checks two detector profiles against a named verdict database:

```bash
python scripts/step11_reconcile_reviews.py --reviews <path>/reviews.sqlite --profile birds --profile frogs
```

- `--reviews PATH` — the verdict database to read (default: the newest `reviews-*.sqlite` in
  `--backup-dir`, else the review app's own store).
- `--backup-dir DIR` — a folder of dated copies of the verdict database (default
  `$BUSHCHORUS_NAS_DEPLOY/backups` when that variable is set; the environment guide's
  [Settings](environment.md#settings) section has the row). When the folder is given and holds no copy, the
  script stops instead of reading the review app's own store.
- `--profile NAME` — limit to this detector profile; give the option again for each further
  detector profile (default: every detector profile).
- `--list` — print every orphaned and drifted detection as well as the totals.

## Running several Perch analyses at once

### `run_perch_batch.sh`

A shell script for macOS and Linux. It starts one background `step02_run_birdnet.py` process
per deployment, so several deployments are analysed at once. With no arguments it takes every
deployment that is not marked `skip` and whose `source` is not `ad-hoc` (the sources are listed
under [recording sources](#for-maintainers-recording-sources)). Each process writes its own log in `logs/`, and start-up errors go to
`logs/launch_errors.log` (the environment guide's [Running a full Perch batch](environment.md#running-a-full-perch-batch) section). When
every process has finished, run `step03_aggregate.py` and `step05_report.py` for the detector
profile.

This starts Perch on two deployments:

```bash
scripts/run_perch_batch.sh <site>/<location> <site>/<location>
```

- `ID …` — the deployments to run (default: as above).
- `PROFILE` — an environment variable set before the command: the detector profile to run
  (default `perch`).
- `PYTHON` — an environment variable set before the command: the Python interpreter to use
  (default `python` on `PATH`).

## Occasional

### `xc_repertoire_survey.py`

Measures how varied each species' calls are, from its Xeno-canto recordings, and writes
`local/reports/<profile>/xc_repertoire.csv` (the reference calls guide's
[How many clips a species needs](reference-calls.md#how-many-clips-a-species-needs-the-repertoire-survey) section). It reads the species from
`local/reports/<profile>/reference_sources.csv`, so run `step06_reference_calls.py` first, and
it needs a Xeno-canto API key.

This surveys one species:

```bash
python scripts/xc_repertoire_survey.py --profile birds --species "<scientific name>"
```

- `--profile NAME`
- `--refresh` — query Xeno-canto again for a species that has a stored response.
- `--species NAME` — only this scientific name.

## For maintainers: shared modules

These entries are for people changing the code. None of the modules is run directly.
`config.py`, `location.py`, `references.py` and `conftest.py` are in `bushchorus/`, the rest in
`bushchorus/scripts/`.

### `config.py`

The shared configuration: paths, the detector profiles, the taxonomic classes, the recording
sources, the deployments read from the local settings file, and the deployments the `frogs`
detector profile skips, from their `frog_skip` entries. Imported by every script and by the
review app (the environment variables it reads are in the environment guide's [Settings](environment.md#settings) section;
the order a deployment's time zone is taken in is in the data organisation guide's [Timezones](data-organization.md#timezones)
section).

### `location.py`

Works out a deployment's position and runs the position check `run_all.py` makes before
analysing. Imported by `run_all.py`, `step01_inventory.py`, `step02_run_birdnet.py`,
`step03_aggregate.py`, `perch_build_allowlist.py` and `build_species_class.py`. See the
[AudioMoth position setting guide](audiomoth-position-setting.md).

### `conftest.py`

Pytest fixtures shared by the two test trees, `tests/` and `webapp/tests/`. Loaded by pytest.

### `am_meta.py`

Reads the UTC offset an AudioMoth records in each WAV and turns a filename into a start time
in the deployment's time zone. Imported by `step01_inventory.py`, `step02_run_birdnet.py` and
`step03_aggregate.py`.

### `metrics.py`

The counting units behind the reports: vocal events, activity, occupancy and recorded hours.
Imported by `step05_report.py` and the review app.

### `detstore.py`

Builds a detection store in a temporary file and moves it into place, so a failed build leaves
the previous store; also opens a store read-only. Imported by `step03_aggregate.py`,
`step11_reconcile_reviews.py`, `build_species_class.py` and `reference_ranking.py`.

### `fsutil.py`

Whole-file writes through a temporary file. Imported by `netfetch.py` and
`step03_aggregate.py`.

### `netfetch.py`

HTTP helpers for the scripts that fetch from web APIs: a JSON request that retries, and a
size-capped download. Imported by `step06_reference_calls.py`, `step08_species_photos.py`,
`step10_conservation_status.py`, `xc_repertoire_survey.py`, `xc_api.py`,
`species_list_sources.py` and `reference_audition.py`.

### `user_agent.py`

The `User-Agent` header the fetch scripts send, naming the project and a contact. Set
`BUSHCHORUS_CONTACT` to an email address or a URL to give API operators a direct contact (the
environment guide's [Settings](environment.md#settings) table has the row).

### `runlog.py`

Sets up the log file and the `logs/perf.csv` timing rows for a run, and copies everything
`run_all.py` prints to `logs/run_all_<timestamp>.log`. Imported by `run_all.py` and
`step02_run_birdnet.py`.

### `staleness.py`

Checks whether a detector profile's `species_summary.csv` report is missing or older than its
detection store, and builds the warning. Imported by `run_all.py`, `step05_report.py` and
`step11_reconcile_reviews.py`.

### `taxonomy.py`

Scientific-name helpers: the aliases in `models/perch/name_aliases.csv` and the common names
in `local/models/perch/species_common.csv`. Imported by `step05_report.py`,
`step06_reference_calls.py`, `step10_conservation_status.py` and `xc_repertoire_survey.py`.

### `references.py`

Helpers for a species' reference-clip folder: its name, its clips and its credit files.
Imported by `step06_reference_calls.py`, `step07_vicfrognet_reference_clips.py`,
`step08_species_photos.py`, `step11_reconcile_reviews.py`, `xc_repertoire_survey.py`,
`xc_api.py`, `reference_ranking.py`, `reference_verdicts.py` and the review app.

### `perch_infer.py`

Runs Perch 2.0 over one deployment and writes its results CSVs, keeping only the species in
`local/models/perch/allowlist.txt`. Called by `step02_run_birdnet.py --profile perch`;
`perch_build_allowlist.py` loads the model through it for Perch's class names, and
`reference_scoring.py` for an audition scored with Perch.

### `species_list_sources.py`

The species-list sources (occurrence records, BirdNET's range list, the VicFrogNET labels, a
curated file). Imported by `perch_build_allowlist.py` and `build_species_class.py`.

### `xc_api.py`

The Xeno-canto API client. Imported by `step06_reference_calls.py`, `reference_audition.py`
and `xc_repertoire_survey.py`.

### `reference_ranking.py`

Ranks candidate Xeno-canto recordings and picks a set spread across call type and recordist.
Imported by `step06_reference_calls.py`, `reference_audition.py` and `xc_api.py`.

### `reference_verdicts.py`

Reads the verdicts on reference recordings and checks each against the clip on disk. Imported
by `step06_reference_calls.py` and `reference_audition.py`.

### `reference_audition.py`

The `--audition` pass of `step06_reference_calls.py`: downloads candidates, scores them with a
detector and chooses which to keep. Imported by `step06_reference_calls.py`.

### `reference_scoring.py`

Runs a detector over candidate reference recordings and returns the scores. Imported by
`reference_audition.py`.

### `audio_validate.py`

The audio check run on each reference clip, described in the reference calls guide's section
[The audio check](reference-calls.md#the-audio-check). Imported by `step06_reference_calls.py` and
`step07_vicfrognet_reference_clips.py`.

### `photo_assets.py`

Writes `local/reports/<profile>/photo_sources.csv`, keeping the rows of earlier runs.
Imported by `step08_species_photos.py`.

## For maintainers: recording sources

All paths are under `bushchorus/`.

The sources are the entries of `SOURCE_TYPES` in `config.py`: `audiomoth`, `wildlife-camera`
and `ad-hoc`, and a deployment with no `source` is `audiomoth`. A deployment whose `source` is
not one of them stops every script with an error. To add a source, add an entry:

```python
"other-recorder": {
    "sampling": "scheduled",
    "effort_comparable": True,       # True counts its recordings in recorded hours
    "filename_tz": "local",          # "local", or "from-comment" for the AudioMoth comment
    "audio_glob": "*.wav",
},
```

The code reads `filename_tz` and `effort_comparable`. Nothing reads `sampling` or `audio_glob`.

- `config.py` checks each deployment's `source`, and `get_source()` returns its entry.
- `scripts/am_meta.py`: `filename_start_time()` is the one function that turns a file name
  into a local time. For `from-comment` it shifts the time from the file's UTC offset to the
  deployment's timezone. For `local` it attaches the timezone without a shift.
  `step01_inventory.py` and `step03_aggregate.py` both call it. (`step02_run_birdnet.py` reads
  only the date from file names, for BirdNET's week of the year.)
- `scripts/step01_inventory.py` reads the WAV comments only for a `from-comment` source. It
  writes each file's `source` to `inventory.csv` and leaves `filename_utc_offset` blank for a
  `local` source.
- `scripts/metrics.py`: `recording_effort_hours()` counts hours only for the sources with
  `effort_comparable` true, from the `source` column of `inventory.csv`.
  `scripts/step05_report.py` and `webapp/charts.py` take their recorded hours from it.
- `webapp/storage.py` passes each deployment's `source` to the review app's Storage page,
  for display.
- `scripts/run_perch_batch.sh` tests for `ad-hoc` by name.
