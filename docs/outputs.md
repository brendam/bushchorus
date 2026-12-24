# Outputs

This guide lists the files the pipeline writes, what their columns mean, and what can be
deleted. Nothing here needs editing: the pipeline writes and rewrites every file below. Paths
are relative to the `bushchorus/` folder; `local/` is wherever `BUSHCHORUS_LOCAL_DIR` points,
by default beside the code, and `logs/` is always beside the code. Step numbers refer to the
scripts in the pipeline guide's [stages table](pipeline.md#stages).

## Contents

- [Inventory](#inventory): every recording, from step 1.
- [Raw results](#raw-results): one results file per recording, from step 2.
- [Detection store](#detection-store): the database the reports and the review app read, from
  step 3.
- [Reports](#reports): the tables and charts from step 5, and the files other steps add
  beside them.
- [Clips](#clips): each species' reference calls and photo.
- [Other files](#other-files): logs, the common-names file, `DEPLOYMENT.txt` and the Perch
  species-list files.
- [What can be deleted](#what-can-be-deleted): what each deletion costs, and what to keep.
- [Before sharing a copy](#before-sharing-a-copy): the files that hold positions, paths and
  your location names.

Most outputs sit in a separate folder for each detector profile: `birds` (BirdNET 2.4), `frogs`
(VicFrogNET), `birdnet3` (BirdNET 3.0) and `perch` (Perch 2.0). A deployment is one location's
folder of recordings, `<site>/<location>`.

```text
bushchorus/
├── local/                                    this installation's own material (git-ignored)
│   ├── results/<profile>/
│   │   ├── raw/<site>/<location>/*.results.csv   raw results, one per WAV
│   │   ├── detections.sqlite                 the detection store
│   │   └── detections.csv                    the same rows as a CSV
│   ├── reports/
│   │   ├── inventory.csv                     every recording
│   │   └── <profile>/                        tables, charts, source credits, conservation status
│   ├── clips/<profile>/<scientific>/         reference calls and a photo per species
│   └── reference-rejects/<profile>/          reference clips the audio check refused
└── logs/                                     analysis logs and perf.csv
```

## Inventory

Step 1 writes `local/reports/inventory.csv`, one row per WAV of every deployment in the local
settings file, `local/deployments.local.toml`. A deployment whose folder is missing is printed
as `MISSING` and has no rows. After a run, this is the first file to check: it shows whether
every recording and every position was found.

| Column | Meaning |
|--------|---------|
| `site`, `location`, `deployment_id` | the deployment |
| `source` | what made the recording: `audiomoth`, `wildlife-camera` or `ad-hoc` (the multi-source audio guide's [What differs by source](multi-source-audio.md#what-differs-by-source) section) |
| `file`, `abs_path` | the WAV's name and its full path on this computer |
| `start_datetime` | start time from the file name, in the same form as `detection_datetime` |
| `parsed_ok` | whether the file name held a time |
| `size_bytes` | file size |
| `sample_rate`, `gain` | from the `CONFIG.TXT` in the recordings folder. Without a sample rate there, it is read from a WAV. |
| `lat`, `lon` | the deployment's position, as in the detection store |
| `location_source` | where the position was read from: `guano` (metadata inside the WAVs), `sidecar` (`DEPLOYMENT.txt`), `config` (the local settings file) or `MISSING` |
| `skip` | whether the deployment has `skip = true` in the local settings file |
| `filename_utc_offset` | the UTC offset, in hours, of the time in an `audiomoth` file name. Empty for the other sources, whose file names are in local time. |

## Raw results

Step 2 writes one CSV per WAV into `local/results/<profile>/raw/<site>/<location>/`, with a row
for each detection at or above the detector profile's raw confidence floor (the confidence
thresholds guide's [What Bush Chorus does](confidence-thresholds.md#what-bush-chorus-does) section). `<name>` below is the WAV's name
without `.WAV`. A reader opens these only to look into one recording; step 3 reads them all.

- `birds`, `frogs` and `birdnet3`: `<name>.BirdNET.results.csv`, written by BirdNET-Analyzer,
  which also puts a `birdnet.analyze-params.csv` in the folder.
- `perch`: `<name>.Perch.results.csv`. A WAV with no detection still gets a file holding the
  header alone, which marks it as analysed.

The columns are `Start (s)`, `End (s)`, `Scientific name`, `Common name`, `Confidence` and
`File`, the recording's path when it was analysed. For the BirdNET-Analyzer detectors
that is a temporary folder, so use the file name at its end. The `birds` and `birdnet3` files
of a deployment with a position add `lat`, `lon` and `week`, the position and week given to
BirdNET to limit the species to those expected there. `week` is always empty for `birdnet3`,
which is given no week, and is empty for `birds` when no file name gave a date.

An interrupted run can leave a `.part` file or a `.birdnet-resume` folder. The next run of that
detector on the deployment replaces or removes it.

## Detection store

Step 3 writes `local/results/<profile>/detections.sqlite` (one table, `detections`) and
`detections.csv`, with the same columns. A row is one detection: one species in one analysis
window of 3 seconds (5 for `perch`). Step 3 drops rows under a stricter store floor and species
the site profile excludes (the pipeline guide's [What step 3 keeps](pipeline.md#what-step-3-keeps) section).

| Column | Type | Meaning |
|--------|------|---------|
| `site`, `location` | TEXT | the deployment's site and location |
| `deployment_id` | TEXT | `<site>/<location>` |
| `file` | TEXT | name of the WAV |
| `detection_datetime` | TEXT | when the window starts, in the deployment's time zone (the data organisation guide's [Timezones](data-organization.md#timezones) section), as in `2025-10-04T05:42:09+11:00`. Empty, like `date` and `hour`, when the file name holds no time. |
| `date` | TEXT | the local date, `YYYY-MM-DD` |
| `hour` | INTEGER | the local hour of day, 0 to 23 |
| `start_s`, `end_s` | REAL | start and end of the window within the file, in seconds |
| `scientific_name` | TEXT | the species. Reports, clip folders and the review app identify a species by this name. |
| `common_name` | TEXT | the detector's common name for the species. Perch gives the scientific name where it has no common name. |
| `confidence` | REAL | the detector's score, 0 to 1. Scores from different detectors are not comparable. |
| `lat`, `lon` | TEXT | the deployment's position at the fullest precision the pipeline has, taken from `DEPLOYMENT.private.txt` where one exists. Empty when it has none. |

The command below counts the frog detections of each species, using `sqlite3`, the SQLite
command-line tool. Windows does not come with it. Any SQLite browser opens the store too, and
`detections.csv` opens in a spreadsheet. Run it from the `bushchorus/` folder.

```bash
sqlite3 local/results/frogs/detections.sqlite "SELECT common_name, COUNT(*) FROM detections GROUP BY 1 ORDER BY 2 DESC;"
```

## Reports

Step 5 writes eight tables and five charts into `local/reports/<profile>/`, and rewrites them
on every run (segment hits, vocal events and presence are defined in the counting units guide's
[The units](counting-units.md#the-units) section). After a run, open `top_species.png` and `species_summary.csv` first; the
review app is where you check the detections themselves.

Each table keyed on species starts with `scientific_name` and `common_name`;
`species_occupancy_by_deployment.csv` puts `deployment_id` first. The common name is the one
the review app shows: the name in `models/perch/common_overrides.csv`, else the detector's,
else the one in `local/models/perch/species_common.csv`.

| Table | One row per | Columns |
|-------|-------------|---------|
| `species_summary.csv` | species | `detections`: rows in the detection store, the same count as `segment_hits`. `mean_conf`, `max_conf`: mean and highest confidence. `deployments`: number of deployments with a detection. |
| `species_by_deployment.csv` | species | segment hits at each deployment, one column per deployment, headed `<site>/<location>` |
| `species_by_hour.csv` | species | segment hits in each hour of the day, one column per hour that has any |
| `detections_by_date.csv` | date and deployment | `detections`: segment hits that day at that deployment |
| `species_activity.csv` | species | `segment_hits`. `call_seconds`: total length of the windows hit. `deployments`. `events`: vocal events. `mean_event_seconds`, `longest_event_seconds`. `hits_per_event`: segment hits divided by events. |
| `species_occupancy.csv` | species | `days_present`, `hours_present`, `minutes_present`: days, clock hours and minutes with a detection, counted for each deployment and added up |
| `species_occupancy_by_deployment.csv` | deployment and species | the same three columns for one species at one deployment |
| `effort_by_deployment.csv` | deployment | `recorded_hours`, from the inventory. `segment_hits`, `events`. `hours_present`: clock hours with a detection. `segment_hits_per_rec_hour`, `events_per_rec_hour`: each per recorded hour. The table lists the deployments the inventory gives recorded hours for (the counting units guide's [Recording effort & rates](counting-units.md#recording-effort--rates) section); when the inventory is missing or gives hours for none, it lists every deployment with the hours and rates blank. |

| Chart | Shows |
|-------|-------|
| `top_species.png` | the 20 species with the most segment hits |
| `activity_by_hour.png` | segment hits in each hour of the day |
| `detections_over_time.png` | segment hits on each date |
| `deployment_comparison.png` | segment hits per recorded hour and number of species at each deployment the effort table lists, with its recorded hours in the label; raw segment hits for every deployment when no recorded hours are known |
| `hits_vs_events.png` | segment hits beside vocal events, for the 15 species with the most hits |

Other steps add their own files to the same folder. The last two rows are written only by an
optional flag or script.

| File | Written by | Holds |
|------|------------|-------|
| `reference_sources.csv` | steps 6 and 7 | one row per species: where its reference calls came from, their licence and attribution |
| `reference_audio_checks.csv` | steps 6 and 7 | one row per reference clip assessed by the audio check, refused clips included (the reference calls guide's [The audio check](reference-calls.md#the-audio-check) section) |
| `reference-raw/` | step 6 | each response from the recording libraries, or the error of a failed request |
| `photo_sources.csv` | step 8 | source, licence and author of each species' photo |
| `conservation_status.csv` | step 10 | each species' conservation listing: `epbc` (the national list), `region` and `region_status` (a state or territory list), `source_url`. Written only where step 10 runs, which needs `BUSHCHORUS_COUNTRY_CODE=AU` or `BUSHCHORUS_ALA_REGION` (the pipeline guide's [stages table](pipeline.md#stages)). |
| `audition_scores.csv` | step 6 with `--audition`, which scores each candidate recording with the detector before choosing | the detectors' scores for each recording considered |
| `xc_repertoire.csv`, `xc-raw/` | `xc_repertoire_survey.py`, an optional script | one row per species: how many recordings Xeno-canto holds and of which call types (the reference calls guide's [repertoire survey](reference-calls.md#how-many-clips-a-species-needs-the-repertoire-survey) section), and the responses it was built from |

## Clips

`local/clips/<profile>/<scientific>/` holds a species' reference calls and photo, which the
review app shows beside your detections. `<scientific>` is the scientific name with underscores
for spaces. The review app cuts the clips of your own detections from the recordings into
`clip-cache/` beside `reviews.sqlite`.

| File | Written by | Holds |
|------|------------|-------|
| `_REFERENCE_<scientific>_<library><record number>_<n>.<ext>` | step 6 | a reference recording, whole as downloaded; `<library>` is the recording library's code and `<record number>` the recording's number there, and `<n>` counts the clips of one fetch from 1 |
| `_REFERENCE_<scientific>_VicFrogNET_<n>.<ext>` | step 7 | a reference recording from the VicFrogNET training data |
| `_REFERENCE_source.txt` | steps 6 and 7 | the species' row of `reference_sources.csv` as labelled lines, without its `file` column |
| `_REFERENCE_credits.csv` | steps 6 and 7 | attribution and licence, one row per reference clip |
| `_PHOTO_<scientific>_<source>.<ext>` | step 8 | the species photo |
| `_PHOTO_source.txt` | step 8 | the photo's species, source, licence, author and page, as labelled lines |

A reference clip that the audio check refuses is moved to `local/reference-rejects/<profile>/`,
outside the folders the review app serves.

## Other files

- **`logs/`**: `run_all.py` writes everything it prints to `run_all_<date and time>.log`. Step
  2 starts a log file on each run, named `<profile>_<deployment or batch>_<date and time>.log`,
  and appends a row of timings per deployment to `logs/perf.csv`. The Perch batch launcher,
  `run_perch_batch.sh`, adds `logs/launch_errors.log`.
- **`local/models/perch/species_common.csv`**: written by steps 6 and 10, which add the common
  names they find for species whose detector gave none. Until a name is there, the review app
  shows such a species by its scientific name, unless `models/perch/common_overrides.csv` names
  it. Steps 6 and 10 fill it again after a deletion.
- **`DEPLOYMENT.txt`**, in a deployment's recordings folder and so outside `bushchorus/`:
  written by `run_all.py` when it asks for a missing position (the AudioMoth position setting
  guide's [When a position is missing](audiomoth-position-setting.md#when-a-position-is-missing) section).
- **In `local/models/perch/`**, from the two builds for Perch:
  - `allowlist.txt` and `unmatched_names.txt`, written by `perch_build_allowlist.py`, which
    builds the species list for Perch. The same script caches Perch's own label list, which
    is not site-specific, as `models/perch/perch_classes.txt`.
  - `species_class.csv`, written by `build_species_class.py`.

  Step 2 reads `allowlist.txt` for `perch`, and the review app reads `species_class.csv`.
  Keep these, or run the builds again.

## What can be deleted

| Files | To get them back |
|-------|------------------|
| `local/results/<profile>/raw/` | Step 2 analyses the recordings again, which takes hours for a large set. Delete these last. |
| `detections.sqlite`, `detections.csv`, the eight tables and five charts step 5 writes in `local/reports/<profile>/` | Steps 3 and 5 rebuild them from the raw results and the recordings folder, which step 3 reads for each file's UTC offset and the deployment's position. Delete these only while the raw results and the recordings are still there: with the recordings missing, or present only as cloud placeholders not yet downloaded, the rebuilt times and positions can be wrong or empty. |
| `local/reports/inventory.csv` | Step 1 rebuilds it. |
| `local/clips/` | Steps 6 to 8 fetch and copy again and may choose different recordings and photos. A clip or photo you added is lost, and a `keep` verdict naming a lost clip lapses until you record it again (the reference calls guide's [Reviewer verdicts](reference-calls.md#reviewer-verdicts) section). |
| `local/reports/<profile>/conservation_status.csv` | Step 10 looks every species up again. |
| `local/reports/<profile>/reference-raw/`, `reference_audio_checks.csv` and `audition_scores.csv`; `local/reference-rejects/`; `logs/` | Records of past runs. No step reads them back. |
| `local/reports/<profile>/xc-raw/` | Saved responses that `xc_repertoire_survey.py` reuses, and fetches again when they are gone, one or more requests per species using your Xeno-canto API key. |

The pipeline does not recreate these, so keep them:

- **The verdict database**, `reviews.sqlite`, where the review app keeps verdicts. It is
  outside `bushchorus/`, by default `~/.bushchorus/reviews.sqlite` (the review app installation
  guide's [The data it expects](review-app-install.md#the-data-it-expects) section), and its backup snapshots are copies of it: keep them
  with it. The `clip-cache/` folder beside it can be deleted; the app cuts a clip again when it
  is next played.
- **`DEPLOYMENT.txt`** and `DEPLOYMENT.private.txt` in a recordings folder, the local settings
  file `local/deployments.local.toml`, and the site profiles in `local/profiles/`, the per-site
  species settings.
- **Your verdicts on reference recordings**, `local/models/perch/reference_rejects.csv` (the
  reference calls guide's [Reviewer verdicts](reference-calls.md#reviewer-verdicts) section). This is a different thing from the
  `reference-rejects/` folders above, which hold clips the audio check refused.

## Before sharing a copy

These outputs hold positions, paths or your location names:

- `local/reports/inventory.csv`: each recording's full path on this computer, and each
  deployment's position.
- `detections.sqlite` and `detections.csv`: each deployment's position, at full precision.
- `local/results/<profile>/raw/`: in the `perch` files, each recording's full path on this
  computer, and in the `birds` and `birdnet3` files the deployment's position. Files written by
  Bush Chorus `v0.1.0` hold the full path for every detector.
- `logs/`: the recordings folder's full path, and for `birds` and `birdnet3` the deployment's
  position.
- `DEPLOYMENT.txt`: the position as it was typed at the prompt, which may be as precise as
  the private file. `DEPLOYMENT.private.txt`: a precise position.
- Every report table, the store and the logs: your site and location names beside the species
  found there.

The repository's `.gitignore` keeps out of git everything under `data/`, the recordings
folder, except the example deployment; everything under `local/` except its README; every
audio file; every `*.sqlite` file; `logs/`; and the `.tflite` model files. To keep one of
those files under version control, add it yourself with `git add -f`, or start a repository of
your own in its folder. A fresh copy of the repository holds none of these; the pipeline writes
them on the computer it runs on.
