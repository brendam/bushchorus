# Maintaining the review app

How the review app is built, for whoever changes it or reads its verdict database outside the
app. Names in `code style` are files and functions in the [review app's source folder](../bushchorus/webapp).

## Contents

- [Architecture](#architecture): the stack, what it reads and writes, the cache, and the one
  rule for a new handler.
- [The modules](#the-modules): where things live.
- [Tests](#tests): running the app's tests alone, or with the pipeline's.
- [Store tables](#store-tables): the tables of `reviews.sqlite`, migrations, and the columns of
  `review`.
- [Reviewer identity](#reviewer-identity): how a request is matched to a reviewer.
- [Owner-only routes](#owner-only-routes).
- [Checks made only in the page](#checks-made-only-in-the-page).
- [Clips](#clips): the clip cache.
- [Reading verdicts outside the app](#reading-verdicts-outside-the-app).

Using the app is in the [review app user guide](review-app-user.md). Running and configuring it is in the
[review app installation guide](review-app-install.md). Backing up the verdict database and keeping an instance running
is in the [review app operating guide](review-app-operating.md).

## Architecture

- **Backend:** FastAPI on uvicorn, with pages rendered on the server by Jinja2 templates in
  `templates/`. The route handlers are ordinary (non-async) functions, so FastAPI runs their
  SQLite and ffmpeg work in its thread pool. A new handler stays non-async for the same reason.
- **Frontend:** plain JavaScript in `static/` (`app.js`, and `spectrogram.js` for the
  spectrogram and context stepping), charts drawn on canvas, and a copy of wavesurfer.js in
  `static/vendor/`. Nothing loads from another site, so the app works with no internet.
- **Reads** each detector's `local/results/<detector profile>/detections.sqlite` through
  read-only connections. Once, at startup, it opens each store for writing to add the indexes
  its queries need, and skips a store it cannot write. It also reads the report CSVs and the
  `local/clips/<detector profile>/` folders, and takes effort and event counts from
  `scripts/metrics.py`, so the app and the reports agree.
- **Writes** `reviews.sqlite`, the clip cache and the backup copies. It also creates the review
  folder with its `clip-cache/`, and, through `config.py`, the `local/results/`,
  `local/reports/`, `local/clips/`, `local/models/perch/` and `models/` folders in
  `bushchorus/` when they are absent.
- **Caching:** species totals and index charts are cached in memory on `db.store_stamp`, each
  store file's modification time and size (the index charts also on
  `local/reports/inventory.csv`'s), so a replaced store or inventory is picked up without a
  restart. Verdict counts and the species page's charts are read on every request.

## The modules

| Module | What it does |
|---|---|
| `app.py` | FastAPI routes and page handlers |
| `db.py` | read-only queries against the detections, and the indexes it adds at startup |
| `reviews.py` | the verdict database: schema, versioned migrations, history |
| `identity.py` | reviewer identity per request (Cloudflare Access token → reviewer) |
| `activity.py` | each reviewer's most recent request and save, held in memory since the last start |
| `order.py` | each pool's preset random order, the two-stage rule for how many clips it needs (the precision estimation guide's [How many clips](precision-estimation.md#how-many-clips-the-pilot-the-total-and-one-top-up) section), and the precision estimate with its interval |
| `sampling.py` | Cochran's sample size and the Beta and beta-binomial quantiles behind `order.py` |
| `relisten.py` | the blind re-listen: its candidates, the one-in-twenty slot and the agreement rates (the precision estimation guide's [Checking the reviewer](precision-estimation.md#checking-the-reviewer-the-blind-re-listen) section) |
| `precision_report.py` | the per-pair precision table, as a CSV from the command line (with the re-listen agreement file beside it) or the owner's route |
| `sun.py` | NOAA solar maths (standard library only) behind the dawn/day/dusk/night badges |
| `charts.py` | chart data for the index and species pages; the index charts cached on the store stamps, the species page's computed at request time |
| `clips_cache.py` | on-demand ffmpeg clip cutting into a disk cache, names built with `references.safe()`, path-traversal guarded |
| `storage.py` | where each deployment's recordings are, for the Storage page and the sign-off feed; it lists and never deletes |
| `settings.py` | configuration, layered over `bushchorus/config.py` |
| `version.py` | the build version shown on the index page, read from the `_version.txt` the bundle script writes, the `archive_version.txt` GitHub fills in for a ZIP, or git |

The deploy folder's `deploy.py`, `make_bundle.py` and `walk_site.py` are in the
[review app NAS guide](review-app-synology-nas-deploy.md). `tests/_helpers.py` holds the
neutral sites the fixtures use.

## Tests

Work from the `bushchorus/` folder with the environment active:

```bash
conda activate bushchorus_env
cd bushchorus
```

This runs the app's tests alone:

```bash
python -m pytest -q webapp/tests
```

`python -m pytest -q` runs the pipeline's tests as well. A new test goes in `webapp/tests/`.
Installing the test tools, the fixtures, the linters and the switch that leaves out the tests
reading your own results are in the environment guide's [For contributors](environment.md#for-contributors) section.

## Store tables

`reviews.init_db()` creates `reviews.sqlite` and brings an older one up to date, one migration
at a time. Before migrating an existing database it writes
`reviews-premigrate-v<n>-<timestamp>.sqlite` beside it, `<n>` the version it is leaving, and it
refuses to start against a database newer than the code. A schema change is one migration in
`reviews.py`: raise `SCHEMA_VERSION` and add the new version's function to `_MIGRATIONS`, keyed
by the version it upgrades to; the comment above `_MIGRATIONS` gives the rules. A new column of
`review` goes into `review_history` as well unless it is display-only, like the three at the
foot of the column table below.

At every start `init_db()` also moves rows stored under a synonym in
`models/perch/synonyms.csv` to the canonical scientific name, in `review_history` too, dropping
a synonym row the canonical one already covers. A `relabel` row of that file (a detector's
label folded into the local species it is hearing) also names its detector and carries a note;
the app's How to review page lists those rows under *Known traps*.

| Table | Holds |
|---|---|
| `review` | Each reviewer's current verdict on a clip and species. No row means not reviewed. |
| `review_history` | Every save, appended; only the synonym move at start changes a row, and only its `scientific_name`. The columns of `review` except the three marked below, with `id` and `changed_at` in place of `updated_at`, and `relisten` as well. |
| `reviewer` | `reviewer_id`, `name`, `display_name`, `email`, `inat_username`. |
| `human_detection` | Species added by a reviewer. Keyed on `deployment_id`, `file`, `start_ms`, `scientific_name`, with `common_name`, `start_s`, `end_s`, `site`, `location`, `detection_datetime`, the clip it was added on (`source_profile`, `source_scientific_name`), `created_by`, `created_at`. Its verdict is in `review` under `profile='human'`. |
| `deployment_signoff` | `deployment_id`, `signed_off`, `reviewer`, `updated_at`. |
| `reference_report` | `id`, `scientific_name`, `asset_profile`, `clip_file`, `clip_index`, `reasons` (a JSON list), `comment`, `reporter_id`, `created_at`, `handled_at`, `handled_by`. |
| `meta` | `key`, `value`. Holds `order_salt`, drawn once when the database reaches schema 14: every preset order is hashed with it, so a copy of the database reproduces the orders. |

Columns of `review`. Its key is the six columns in the first five rows, so one detection
reached from two species pages is one row of `review`.

| Column | Meaning |
|---|---|
| `profile` | The detector: `birds`, `frogs`, `birdnet3`, `perch`, or `human`. |
| `deployment_id`, `file` | The recording. |
| `start_ms` | The window's start, `round(start_s × 1000)`. |
| `scientific_name` | The species reviewed, by its canonical scientific name. |
| `reviewer_id` | The reviewer's id. |
| `verdict` | `accept`, `likely`, `uncertain`, `reject` or `not-reviewed`. A `not-reviewed` row holds a note or annotation saved without a verdict, or a cleared verdict. |
| `remarks`, `annotations` | The note, and a sorted JSON list of annotation keys. |
| `clip_mode` | The mode the clip was shown in: `top:<detector>`, `bottom:<detector>` (the Lowest button), `random`, `random:<detector>` or `all`. |
| `row_kind` | `primary` (the clip itself), `cospecies` (a same-window row), `crossgrid` (a row from an overlapping window of a detector on the other grid) or `human`. |
| `draw_params` | The page's settings when the verdict was saved, as JSON: `scope`, `scope_ids` (null for all data), `status`, `q`, `n`, `pool_n` (the clips the mode served from), `app` (the build), `page` in All mode, `clip` and `by` when used, `order_salt` in Random mode, and `relisten` (the stored verdict and the kind) on a re-listen event. An audit record: nothing reads it when deciding which verdicts enter the precision estimate. |
| `heard_span` | JSON `[lo, hi]`: the seconds of the recording loaded in the player when saving. |
| `confirmed_from` | The `reviewer_id` whose verdict this save confirmed. NULL for an independent verdict, and cleared by a later plain verdict. |
| `updated_at` | The save time, in UTC. |
| `relisten` | `review_history` only: 1 on a blind re-listen's event. Its `draw_params.relisten` holds the verdict it replaced (`previous`) and the `kind`, `own` or `row`. |
| `common_name`, `confidence`, `clip_path` | Not in `review_history`. The name and score as displayed; `clip_path` is unused. |

A save is a POST to `/api/verdict` whose body carries the columns of `review`; a field left out
keeps the value stored on `review`. In `review_history`, `clip_mode`, `row_kind`,
`draw_params`, `heard_span` and `confirmed_from` are what that save sent. A verdict saved by a
script that sends none of them has no draw record. It counts like any other: what a verdict
counts for is decided by its clip's place in the [preset order](precision-estimation.md#the-preset-order).

## Reviewer identity

`identity.py` decides who each request is recorded as, in this order:

1. **A Cloudflare Access login**, when `BUSHCHORUS_ACCESS_TEAM` and `BUSHCHORUS_ACCESS_AUD` are
   set (what is verified, and how a request with no login is treated, is in the
   [security policy](../SECURITY.md#reaching-the-app-from-outside-your-network)). A bad token is refused with 401.
2. **The `reviewer_id` in a write's body**, for scripts. The id must be the owner's or one in
   `BUSHCHORUS_REVIEWERS`; any other is refused with 400. Without a login, any client on the
   network can write under any registered id. A verified login overrides the body's id.
3. **The owner:** `BUSHCHORUS_REVIEWER_ID`, or the default id `reviewer` when it is unset.

The variables are in the review app installation guide's [Configuration](review-app-install.md#configuration) table.

## Owner-only routes

Only the owner sees the **Storage** link, and seven routes answer 403 to anyone else:
`/deployments`, `/deployments/signoff`, `/api/storage/signed-off` (the sign-offs with each
deployment's storage state, as JSON), `/api/backup`, `/api/activity` (each reviewer's last
request and save, read by the [deploy script](review-app-synology-nas-deploy.md#scripted-deploy-for-upgrades)), `/api/precision.csv` (the per-pair precision
table, from `precision_report.py`) and `/api/reference/report/<id>/handle`. A new owner-only
route is listed in `OWNER_ONLY` in `app.py`, which `_owner_only` enforces.

## Checks made only in the page

Three rules are enforced by the browser and not the server: the reject lock on a cross-grid
row whose window runs past the clip's audio, lifted once the whole window has been heard; the
same lock when confirming another reviewer's reject; and the disabled Sign off button. The
server accepts any verdict on `/api/verdict` and `/api/verdict/confirm`, and any sign-off from
the owner. A rule that must hold for scripts as well as the page goes in the server.

A sign-off made with no mirror (a complete copy of the deployment's recordings elsewhere)
frees nothing: the Storage page's list of recordings that could be removed checks the mirror
again, and leaves out a deployment the mirror does not hold in full.

## Clips

`clips_cache.py` cuts a clip with ffmpeg the first time it is asked for: the detection's window
plus `BUSHCHORUS_CLIP_PAD` (1 s) each side, from the recording found as the review app
installation guide's [The data it expects](review-app-install.md#the-data-it-expects) section says. Cut clips are kept in `clip-cache/`
beside `reviews.sqlite`, under `<detector profile>/<common name>/`, named from the review key;
the file is the source's format, cut with no resampling, and `/audio/clip` serves it with Range
support so the player can seek. After each new cut the app deletes least-recently-played clips
until the cache is under `BUSHCHORUS_CLIP_CACHE_MB` (the review app installation guide's
[Configuration](review-app-install.md#configuration) section).

## Reading verdicts outside the app

The app has no export: query a backup copy (the review app operating guide's
[Back up the verdict database](review-app-operating.md#back-up-the-verdict-database) section says how one is made). This counts verdicts by detector
and species, with the `sqlite3` command, which Windows does not come with:

```sh
sqlite3 reviews-<timestamp>.sqlite "SELECT profile, scientific_name, verdict, COUNT(*) FROM review WHERE verdict != 'not-reviewed' GROUP BY 1, 2, 3;"
```

It prints one line for each combination, such as `birds|Gymnorhina tibicen|accept|12`.
