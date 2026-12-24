# Counting units: segment hits, vocal events and presence

This guide describes how the **counts** of the detections, segment hits and vocal events are
defined in Bush Chorus, which report tables hold each unit, and how to compare two recorders.
The [confidence thresholds guide](confidence-thresholds.md) covers which detections are kept, and this guide covers how
they are counted.

The reports are created by `step05_report.py` in one folder for each detector profile
(`bushchorus/local/reports/<profile>/`). The current detector profiles are `birds`, `frogs`,
`birdnet3` and `perch` (details in the [detectors guide](detectors.md)). The outputs guide's [Reports](outputs.md#reports) section
lists every file.

The tables count what the detectors wrote. Verdicts given in the review app, and species
added there, do not change them.

A **deployment** is one location's folder of recordings and its entry in the local settings
file, `<site>/<location>`, holding every visit to that place (the data organisation guide's
[Folder layout](data-organization.md#folder-layout) section).

---

## Detections and segment hits

Each detector scores the audio in windows that follow one another without a break: 3 s for the
`birds`, `frogs` and `birdnet3` profiles and 5 s for `perch`. The two window lengths are called
the 3 s and 5 s grids (the detectors guide's [Analysis windows & grids](detectors.md#analysis-windows--grids) section). A detector
writes **one detection for each species it finds in a window**, scoring at or above the
detector profile's confidence floors (the confidence thresholds guide's [What Bush Chorus does](confidence-thresholds.md#what-bush-chorus-does)
section). The detection store, `detections.sqlite`, holds one row for each, so a window in
which two species call holds two rows.

Such a row is a **segment hit**: one species in one window. A single bird calling for a
minute produces about 20 segment hits on the 3 s grid, or 12 on the 5 s grid. A segment hit
does not count calls, calling bouts or individuals. A species with a long repetitive call
gives several segment hits for each calling bout, and one with a short call gives about one.
Segment hits overstate activity, and by a different factor for each species. The column
called `detections` in the report tables is this count.

## The units

- **Segment hit**: one species in one window, as above.
- **Call seconds**: the summed length of a species' segment hits. On one grid it is segment
  hits multiplied by the window length, and it lets the 3 s and 5 s grids be compared in
  seconds.
- **Vocal event**, also called a calling bout: consecutive segment hits of one species at one
  deployment, merged while the gap from the end of one to the start of the next is at most
  `EVENT_GAP_S`. It is the closest available stand-in for a count of separate vocalisations.
  `species_activity.csv` also gives `mean_event_seconds`, `longest_event_seconds` and
  `hits_per_event`, the factor by which segment hits overstate events for that species.
- **Presence per time bin**, also called occupancy: the number of days, hours and minutes
  with at least one detection. Bins are counted for each deployment and added up across
  deployments, so an hour in which two recorders both hear a species counts as two hours. A
  call that fills an hour and a call heard once in it both count one hour, so presence grows
  far less with call length than segment hits do.

![A horizontal bar chart of the demo's top fifteen Perch species, each with a grey bar for segment hits in 5 s windows and a green bar for vocal events with gaps of 5 s or less: Crinia signifera at 42 hits against 5 events, Australian Magpie at 19 against 11, down to Whistling Tree Frog at 6 against 3.](images/hits-vs-events-example.png)

Each row below is one unit and where the reports hold it.

| Unit | From one recorder? | Table and column |
|---|---|---|
| **Segment hits** | yes, but overstated | `species_summary.csv`, column `detections` |
| **Call seconds** and **vocal events** | yes | `species_activity.csv`, columns `call_seconds` and `events` |
| **Presence per time bin** | yes | `species_occupancy.csv` and, for one deployment, `species_occupancy_by_deployment.csv`, columns `minutes_present`, `hours_present`, `days_present` |
| **Individuals** | no | not produced |

### A worked example

The numbers below are invented: one species on the 3 s grid at one deployment, calling in
three bouts in the 06:00 hour of one day, 30 seconds, 12 seconds and 3 seconds long, a quarter
of an hour apart. The last row takes a precision estimate of 0.8 with an interval of 0.7 to
0.9.

![A timeline of the 06:00 hour with three calling bouts a quarter of an hour apart, 30, 12 and 3 seconds long, each enlarged as its 3 s windows: ten, four and one. Beneath, what the hour counts as: 15 segment hits, 45 call seconds, 3 vocal events, 5 hits per event, and presence of 3 minutes, 1 hour and 1 day.](images/counting-units-worked-hour.svg)

| Unit | Value | Where |
|---|---|---|
| Segment hits | 15 | `species_summary.csv`, `detections` |
| Call seconds | 45 | `species_activity.csv`, `call_seconds` |
| Vocal events | 3 | `species_activity.csv`, `events` |
| Hits per event | 5 | `species_activity.csv`, `hits_per_event` |
| Minutes, hours, days present | 3, 1, 1 | `species_occupancy.csv` |
| Correct segment hits | 12 (10.5 to 13.5) | per-pair table, `correct_hits` |

### Individual counts

One microphone cannot count individuals. Two birds calling in turn and one bird calling twice
give the same detections. Counting them needs a microphone array with acoustic localisation,
individual-voice models or spatially explicit capture-recapture, none of which this pipeline
has. Report activity or presence instead.

### The gap between events

`EVENT_GAP_S` in `bushchorus/config.py` is 5 seconds. To change it, edit the number there. A
continuous caller gives back-to-back segment hits. A 5 s gap bridges one missed or
low-scoring window on either grid and splits on a pause of two or more windows. Raise it to
merge across longer pauses, so a dawn session becomes fewer, longer events.

Events are worked out when the reports are written, which keeps every segment hit in the store
and works the same way for all four detectors. BirdNET-Analyzer's own option to merge
consecutive detections is not used. After changing the gap, only the report step needs to run
again. From the `bushchorus/` folder with the environment active (`conda activate
bushchorus_env`), this rewrites the reports for one detector profile:

```bash
python scripts/step05_report.py --profile birds
```

The review app's hits-versus-events chart uses the same gap. It reads `config.py` from its
own bundle, so it shows a changed gap after the app is rebuilt and restarted.

---

## Which table has which rows

The per-species tables add all deployments together. Two tables split a species:
`species_by_deployment.csv` gives its segment hits at each deployment, one column per
deployment headed `<site>/<location>`, and `species_occupancy_by_deployment.csv` gives its
presence at each deployment.

## Recording effort & rates

Counts from deployments of different length are not comparable until they are divided by the
recording effort. `effort_by_deployment.csv` gives each deployment's `recorded_hours`, worked
out from each file's size and sample rate in `inventory.csv` (the outputs guide's [Inventory](outputs.md#inventory)
section). It also gives two rates, `segment_hits_per_rec_hour` and `events_per_rec_hour`, for
all species together at the deployment. Its `hours_present` is the number of clock hours with a
detection of any species at that deployment, so the same column name in `species_occupancy.csv`
holds a different count: one species, over all deployments.

Bush Chorus does not compute a detection rate (bins with a detection ÷ bins sampled). No table
counts the bins sampled, and `recorded_hours` is time recorded, which differs from the number
of hours sampled when the recorder runs on a schedule.

### Comparing two recorders

- **All species together.** Compare `segment_hits_per_rec_hour` or `events_per_rec_hour`
  between the two rows of `effort_by_deployment.csv`.
- **One species.** No report writes a rate for one species at one deployment. The nearest is to
  divide the species' segment hits at each deployment, from `species_by_deployment.csv`, by
  that deployment's `recorded_hours`. The result is segment hits per recorded hour, with the
  overstatement described above, so compare it only for the same species.
- **Presence of one species.** The species' row for each deployment in
  `species_occupancy_by_deployment.csv`. Hours present grow with the hours recorded, so read
  them against each deployment's `recorded_hours`.

Only scheduled recording is comparable. The effort table leaves out a deployment whose
`source` in the local settings file is `wildlife-camera` or `ad-hoc`, because the recording
time of a motion trigger or a one-off clip says nothing about how long it was listening.
Treat detections from such a source as evidence of presence only (details in the
multi-source audio guide's [What differs by source](multi-source-audio.md#what-differs-by-source)
section).

## Correcting segment hits for precision

Some segment hits are wrong, and the share that is wrong differs by species and detector. Once
a species' progress row in the review app reads Finished, the per-pair table,
`reports/precision-<class>.csv`, gives for that detector the pool size in `detections`, the
precision estimate in `precision`, `ci_low` and `ci_high`, and the number of those segment hits
that are correct in `correct_hits`, with `correct_low` and `correct_high` as the range to
report (the precision estimation guide's [What to report](precision-estimation.md#what-to-report) section). The correct count is the pool
size multiplied by the precision estimate. The estimate holds for the scope it was reached in:
apply it to the all-deployments tables, and read the by location line on the species page for
one location's hits. Vocal events and presence are not corrected this way. One wrong window
inside a calling bout adds no event, and one wrong window in a quiet hour adds a whole hour
present. Two recorders compared on the same species need no correction unless their by location
lines differ.

---

## Which unit for which question

- **Is the species here, and when is it active?** Presence: `days_present` and `hours_present`,
  for one deployment from `species_occupancy_by_deployment.csv`, and `species_by_hour.csv`
  (segment hits in each hour of the day) for the time of day.
- **How much is it calling?** Vocal events or call seconds. State the gap used.
- **Is one recorder busier than another?** The rates in `effort_by_deployment.csv`.
- **How many of these segment hits are real?** `correct_hits` in the per-pair table (see
  [Correcting segment hits for precision](#correcting-segment-hits-for-precision)).
- **How many individuals?** Not answerable from a recorder (see [Individual counts](#individual-counts)).

Label the unit in any report or chart ("segment hits", "vocal events", "hours present"), so
that an unqualified "detections" is not read as a count of animals.

The units are derived by `scripts/metrics.py` (the scripts reference's [`metrics.py`](scripts-reference.md#metricspy) entry).
