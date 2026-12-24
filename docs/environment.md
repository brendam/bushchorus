# Environment

One conda environment named `bushchorus_env` runs everything: the four detectors, the pipeline
scripts, the review app in development and the tests. The getting-started guide's
[1. Environment](getting-started.md#1-environment) step creates it. This guide is for what comes after, and has two parts.
Nothing in it is needed to follow the getting-started guide.

## Contents

For someone using the pipeline:

- [Packages and versions](#packages-and-versions): what is installed, and how to install the exact versions the project
  was tested with.
- [Settings](#settings): the environment variables the pipeline reads, and how to set one.
- [Perch 2.0](#perch-20): the model download, the confidence floors, and running Perch over a large set of
  recordings.
- [Raw audio storage & throughput](#raw-audio-storage--throughput): keeping recordings on a network share or in a cloud-synced
  folder.

For someone changing the code or the docs: [For contributors](#for-contributors) covers the
tests, the linters and refreshing the lock files.

Every command in this guide is run from the `bushchorus/` folder with the environment active,
unless it says otherwise. Activate the environment:

```bash
conda activate bushchorus_env
```

Change to the folder:

```bash
cd bushchorus
```

## Packages and versions

The getting-started guide installs the packages in three groups: the pipeline's in
[1. Environment](getting-started.md#1-environment), the review app's in [6. Run the review app](getting-started.md#6-run-the-review-app) and Perch's in
[7. Add the Perch detector](getting-started.md#7-add-the-perch-detector). It fixes the versions of `birdnet-analyzer` and `birdnet` only:
BirdNET 3.0 analysis stops with a filter error on newer `birdnet` versions. This should be
fixed in BirdNET-Analyzer 3.1.0, which is not yet released.

- **Python 3.11.** The project is tested on Python 3.11 only. The review app's Docker image
  (called the container in these docs) uses the same version.
- **Install packages with `pip`.** Do not use `conda install` in this environment. Conda
  provides Python and pip itself, and pip installs everything else. `birdnet-analyzer`
  declares TensorFlow, librosa and pandas among its own dependencies, so pip resolves the
  whole set together. A package added
  with `conda install` would put conda and pip in charge of the same libraries.
- **`guano` is required and `timezonefinder` is optional.** The pipeline uses `guano` to read
  the position an AudioMoth writes into each WAV. It uses `timezonefinder` to find a
  deployment's timezone from its position. Without that package it uses the
  `BUSHCHORUS_LOCAL_TZ` setting (see [Settings](#settings)).

### The tested versions

The versions the project was tested with, which a fresh install may be newer than:

| Package | Version |
|---------|---------|
| Python | 3.11 |
| `birdnet-analyzer` | 3.0.0 |
| `birdnet` | 1.6.0 |
| `tensorflow` | 2.21.0 |
| `numpy` | 2.4.6 |
| `pandas` | 3.0.3 |
| `opensoundscape` | 0.12.1 |
| `bioacoustics-model-zoo` | 0.12.3 |
| `tensorflow-hub` | 0.16.1 |
| `torch` | 2.12.1 |

`opensoundscape` 0.13.2 and `bioacoustics-model-zoo` 0.13.4 have also run the getting started
steps, on a small set of recordings. `opensoundscape` 0.13.5 and
`bioacoustics-model-zoo` 0.14.2 have run the Perch steps on Windows and Linux, on one short
recording.

Two lock files in `bushchorus/` list every package of the tested environment with its version:
`requirements.lock.txt` for pip and `environment.bushchorus_env.yml` for conda. Both hold all
three groups above and the test tools, so installing from either adds the review app, Perch and
PyTorch even if you wanted the pipeline alone. Both were written on a Mac with Apple Silicon.
On another system a listed version may not exist. There, use the unpinned installs in the
getting-started guide.

To move the environment you have to the tested versions, install the pip lock file into
it:

```bash
pip install -r requirements.lock.txt
```

To build the environment from nothing instead, use the conda lock file. It creates an
environment named `bushchorus_env`, and conda stops with an error when one of that name exists.
Leave the environment first:

```bash
conda deactivate
```

Remove the existing one. This also removes any settings stored in it (see [Settings](#settings)).

```bash
conda env remove -n bushchorus_env
```

Then create it from the file:

```bash
conda env create -f environment.bushchorus_env.yml
```

## Settings

The pipeline's settings in this section are environment variables. Two other kinds of setting
live elsewhere: your sites and deployments are in the local settings file,
`local/deployments.local.toml` (see the data organisation guide's [The local settings file](data-organization.md#the-local-settings-file)
section), and a site's species settings are in its site profile. How to set one follows the
table.

| Variable | Default | Example | What it sets |
|----------|---------|---------|--------------|
| `BUSHCHORUS_DATA_ROOT` | `data/` beside `bushchorus/` | `/path/to/recordings` | the folder that holds the `<site>/` folders of recordings |
| `BUSHCHORUS_LOCAL_DIR` | `bushchorus/local/` | `/path/to/site` | this installation's own material, laid out as `bushchorus/` is: the local settings file, site profiles, results, reports, clips, backups and the deploy overlay |
| `BUSHCHORUS_MIN_CONF` | `0.5` | `0.6` | the raw confidence floor of the `birds` and `frogs` detectors: the lowest score step 2 writes (the confidence thresholds guide's [What you can change](confidence-thresholds.md#what-you-can-change) section) |
| `BUSHCHORUS_BIRDNET3_MIN_CONF` | `0.25` | `0.1` | BirdNET 3.0's raw floor, the lowest score step 2 writes |
| `BUSHCHORUS_BIRDNET3_STORE_MIN_CONF` | `0.5` | `0.7` | BirdNET 3.0's store floor: step 3 drops detections below it, and the review app never sees them |
| `BUSHCHORUS_PERCH_MIN_CONF` | `0.99` | `0.95` | Perch's raw floor, the lowest score step 2 writes |
| `BUSHCHORUS_PERCH_STORE_MIN_CONF` | `0.999` | `0.995` | Perch's store floor: step 3 drops detections below it, and the review app never sees them |
| `BUSHCHORUS_LOCAL_TZ` | `UTC` | `Europe/London` | the timezone, as an IANA name, of a deployment that has no `tz` and either no position or no `timezonefinder` package |
| `BUSHCHORUS_COUNTRY_CODE` | unset | `AU` | the two-letter country code a GBIF reference-call search tries before worldwide; `AU` also turns on the conservation status step |
| `BUSHCHORUS_INAT_PLACE_ID` | unset | `6744` | the iNaturalist place id that reference-call and photo searches try before worldwide |
| `BUSHCHORUS_ALA_REGION` | unset | `VIC` | the Australian state or territory list the conservation status step reads beside the national list; setting it also turns that step on |
| `BUSHCHORUS_XC_COUNTRY` | unset | `australia` | the country a Xeno-canto search tries before worldwide, spelled as Xeno-canto's `cnt:` search tag spells it |
| `XENO_CANTO_API_KEY` | unset | your own key | the Xeno-canto API key; without it the reference-call step uses its keyless GBIF search |
| `BUSHCHORUS_CONTACT` | `contact via the bushchorus repository` | `you@example.org` | an email or URL sent to the online services the fetch steps call, so their operators can reach you |
| `BUSHCHORUS_REVIEW_URL` | `http://localhost:8000` | `http://my-server:8000` | the running review app that `run_all.py` asks for its report of recordings that can come off the local disk |
| `BUSHCHORUS_NAS_DEPLOY` | unset | `/path/to/share/deploy` | the folder the review app is deployed from; `step11_reconcile_reviews.py` reads the newest backup of the reviews from its `backups/` folder, and `webapp/deploy/make_bundle.py` copies the build archive there unless run with `--no-ship` |
| `TFHUB_CACHE_DIR` | a per-user folder | `/path/to/models` | where `bioacoustics-model-zoo` 0.12 keeps the Perch model (see [Model download](#model-download)) |
| `KAGGLEHUB_CACHE` | `~/.cache/kagglehub` | `/path/to/models` | where `bioacoustics-model-zoo` 0.13 and later keeps the Perch model (see [Model download](#model-download)) |

`config.py` reads the first eleven variables, and the scripts that use them read the other
five. What the search settings do is explained in the [reference calls guide](reference-calls.md).

**No file is loaded.** The pipeline reads these variables from the shell that runs a script,
and reads no `.env` file. The [example environment file](../.env.example), `.env.example` at the repository root,
is a reference list of every variable but the two model-folder ones, `TFHUB_CACHE_DIR` and
`KAGGLEHUB_CACHE`, with a comment on each. The review app reads its own variables the same way.
They are listed in the review app installation guide's [Configuration](review-app-install.md#configuration) section.

To set a variable for one run on macOS or Linux, put it before the command:

```bash
BUSHCHORUS_DATA_ROOT="<path to recordings>" python scripts/step01_inventory.py
```

On Windows, set it in Anaconda Prompt before you give the command. It applies to every command
in that window until you close the window:

```bat
set "BUSHCHORUS_DATA_ROOT=<path to recordings>"
```

`<path to recordings>` is the folder that holds your `<site>/` folders. Left in place, it names
a folder that does not exist, and step 1 prints `MISSING` with the path it looked for against
every deployment.

To set a variable every time the conda environment is activated, store it in the conda
environment. Replace the path with your own:

```bash
conda env config vars set BUSHCHORUS_DATA_ROOT="<path to recordings>" -n bushchorus_env
```

The stored value applies from the next `conda activate bushchorus_env`. To remove a stored
variable:

```bash
conda env config vars unset BUSHCHORUS_DATA_ROOT -n bushchorus_env
```

To see what is stored, list the variables. The list shows the values as well as the names, so
do not paste it anywhere public if it holds a key.

```bash
conda env config vars list -n bushchorus_env
```

## Perch 2.0

Perch 2.0 is an optional detector, selected with `--profile perch`.

The steps to add Perch are the getting-started guide's [7. Add the Perch detector](getting-started.md#7-add-the-perch-detector) step: install
its packages, write the site profile, build the species list and run. What the model is and
what it detects is in the [detectors guide](detectors.md). This section covers the model download, the species
list, the confidence floors and running Perch over a large set of recordings.

`step02_run_birdnet.py` is the analysis step for all four detectors, Perch included. With
`--profile perch` it runs the Perch model itself and writes one `<recording>.Perch.results.csv`
per WAV under `local/results/perch/raw/<site>/<location>/`.

Perch scores a recording in whole 5-second windows. A part left over at the end, shorter than
a window, is not scored.

### Model download

The model, about 400 MB, downloads from Kaggle the first time a Perch command needs it. Where
it is kept depends on the version of `bioacoustics-model-zoo`:

- **0.13 and later**, which a fresh install brings, downloads it through the `kagglehub`
  package into `~/.cache/kagglehub`. Set `KAGGLEHUB_CACHE` to keep it somewhere else.
- **0.12**, the tested version, downloads it through the `tensorflow-hub` package into a
  per-user folder: `~/Library/Application Support/tfhub_modules` on macOS, and
  `$XDG_CACHE_HOME/tfhub_modules` (`~/.cache/tfhub_modules`) elsewhere. Set `TFHUB_CACHE_DIR`
  to keep it somewhere else.

`bioacoustics-model-zoo` chooses which of two versions of the model to download. On a computer
with no CUDA GPU, which includes every Mac, it is the CPU version (`perch_v2_cpu`). On a
computer with one it is the GPU version (`perch_v2`). The throughput figures in this guide are
for the CPU version.

Every Perch process that starts before the model is in that folder downloads it. Before a first
[batch](#running-a-full-perch-batch) of several processes, run Perch on one deployment and let the download finish.

### A Perch stall at the first recording

TensorFlow has to be loaded before the `pyarrow` package, which pandas brings in. With the
tested versions (`pyarrow` 24 and TensorFlow 2.21), loading `pyarrow` first leaves Perch
waiting at the first recording for ever, with no error and no processor use. The pipeline's
scripts load the two in the right order. In a script of your own that loads the model through
`perch_infer.load_model()`, call it before importing pandas, `opensoundscape` or
`bioacoustics_model_zoo`.

### The species list

Perch has no filter by place or season, so `local/models/perch/allowlist.txt` limits
the species it may report. Building the list from the site profile is described in the data
organisation guide, under [The species list for Perch](data-organization.md#the-species-list-for-perch). The list affects a run in three ways:

- The list is applied during analysis, so the raw results hold only listed species.
- A recording that has a result file is not analysed again, so a rebuilt list applies only to
  recordings analysed after it. To apply it to a deployment already analysed, delete
  `local/results/perch/raw/<site>/<location>/`, run Perch again and let the run
  rebuild the results.
- When the file is absent, or none of its names match a species Perch knows, Perch reports
  every species it knows and says so in its log.

### Confidence floors

Perch has two floors, `BUSHCHORUS_PERCH_MIN_CONF` (0.99) and `BUSHCHORUS_PERCH_STORE_MIN_CONF`
(0.999), both environment variables in the [Settings](#settings) table. What each floor does and how to
change one is in the confidence thresholds guide's [What you can change](confidence-thresholds.md#what-you-can-change) section. A higher raw
floor does not make Perch faster, because the model scores every species for every window and
the floor only decides what is written.

### A small run or a large one

A small set of recordings needs only the getting-started command,
`python scripts/run_all.py --profiles perch`, which analyses the deployments one after another.
For a large set, the batch launcher below analyses several deployments at once. It does only
the analysis, and skips a recording that already has a result file.

### Running a full Perch batch

Perch is far slower than the other detectors: the measured rates are in the getting-started
guide, under [Run the pipeline](getting-started.md#4-run-the-pipeline). The launcher `scripts/run_perch_batch.sh` shortens a large run
by analysing several deployments at once. It is a shell script for macOS and Linux. On Windows,
use the getting-started command, `python scripts/run_all.py --profiles perch`.

1. Check that the model has been downloaded (see [Model download](#model-download)) and the
   species list built.
2. Decide how many processes to start. The launcher starts one for each deployment, with no
   upper limit. On the development computer (Apple M5, 24 GB) three processes at once each ran
   at about two thirds of the rate of one alone, so three together finished about twice the
   work of one. More processes than the computer has cores to spare gain nothing. With many
   deployments, name a few at a time.
3. Start the processes. To start one for every deployment in the local settings file, leaving
   out those marked `skip = true` and those whose `source` is `ad-hoc` (one-off recordings
   such as a phone clip):

   ```bash
   scripts/run_perch_batch.sh
   ```

   Or to start one for each deployment you name, separated by spaces:

   ```bash
   scripts/run_perch_batch.sh my-site/dam my-site/house
   ```

   The launcher prints a line for each process with its process id and two closing lines that
   name the logs, then returns. The processes keep running after the terminal is closed.

   ```text
   launched perch my-site/dam (pid 41234)
   launched perch my-site/house (pid 41235)
   all launched — per-run logs: bushchorus/logs/perch_*.log ; perf: bushchorus/logs/perf.csv
   watch one with:  tail -f $(ls -t bushchorus/logs/perch_*.log | head -1)
   ```

4. Watch the progress. Each process writes its own log,
   `logs/perch_<site>_<location>_<date>-<time>.log`. To follow one, give its name:

   ```bash
   tail -f logs/perch_my-site_dam_*.log
   ```

   A process that failed before it could open its log leaves its error in
   `logs/launch_errors.log`.
5. Wait until every process has finished. The last line of a finished log contains
   `Done. Next:`. To list the processes still running:

   ```bash
   pgrep -fl step02_run_birdnet.py
   ```

   When that prints nothing, all have finished. To stop one early, give `kill` its process
   id. Nothing is lost: starting the launcher again continues with the recordings that have
   no result file. A file ending `.part` in the results folder is the recording that was being
   written, and the next run writes it again.

   ```bash
   kill 41234
   ```

6. Build the store, the reports and the species resources. `run_all.py` skips every recording
   already analysed, analyses any deployment the launcher left out, and then does the rest:

   ```bash
   python scripts/run_all.py --profiles perch
   ```

Each deployment's run also adds a row to `logs/perf.csv` with its files analysed and files per
hour, which is the figure to plan the next batch with.

The launcher's `PROFILE` and `PYTHON` variables are in the scripts reference's
[`run_perch_batch.sh`](scripts-reference.md#run_perch_batchsh) entry.

**Keep the raw results out of a cloud-synced folder.** A full run writes one small file per
recording under `local/results/perch/raw/`. A sync client, such as Dropbox, that uploads each
one as it is written slows the run and can lock a file while it is being written. Keep the
repository outside the synced folder, or pause the sync for the run.

## Raw audio storage & throughput

The recordings can be on a network share: set `BUSHCHORUS_DATA_ROOT` to the folder on the share
that holds the `<site>/` folders (see [Settings](#settings)). Copy everything in each location folder,
including a `DEPLOYMENT.txt` where one exists, because a deployment's position is read from
there. The folder layout is in the data organisation guide's [Folder layout](data-organization.md#folder-layout) section.

A wired network share keeps up with the analysis. On the development computer BirdNET read from
a share over a wired network at close to the speed it could analyse, and over WiFi at about a
quarter of it. Each detector reads every recording again, so a slow connection is paid for once
per detector.

**Do not run the pipeline on online-only recordings.** A cloud-sync client can leave a
placeholder in place of a file it has not downloaded, which these docs call an online-only
file. Analysing one makes the client download it first, at the speed of the internet
connection. Building the store reads each WAV's header for its UTC offset, and an online-only
WAV gets a fallback offset that can be wrong: see [Timezones](data-organization.md#timezones) in the data organisation guide.
Download the recordings first, or point `BUSHCHORUS_DATA_ROOT` at a complete copy.

The review app can cut clips straight from a network share. It reads only the few seconds
of a recording it needs, so a clip from a wired share takes a fraction of a second.
The review app installation guide's [Configuration](review-app-install.md#configuration) section gives the setting for
a second copy of the recordings.

## For contributors

This part is for someone changing the code or the docs. Some of its commands are for macOS and
Linux only. The project keeps all four of these checks clean: the tests, ruff, pyright and the
Markdown lint. GitHub runs the first three on every pull request and every push to `main`, and
shows a failure on the pull request. Run the Markdown lint yourself before sending a change to
a `.md` file. GitHub does not install the detectors' packages, so its pyright run leaves out
`scripts/perch_infer.py` and `scripts/build_species_class.py`; check a change to either with
pyright on your computer.

### Tests

Install the test tools once. `requirements-dev.txt` lists what the tests need beyond the
pipeline's packages and the review app's packages in `webapp/requirements.txt`. Both files fix
versions, so this command moves the review app's packages to the tested versions.

```bash
pip install -r webapp/requirements.txt -r requirements-dev.txt
```

Run the tests. This one command is the normal check. It runs the pipeline's tests in `tests/`
and the review app's in `webapp/tests/`.

```bash
python -m pytest -q
```

Skipped tests are normal. A test skips when what it needs is absent: `ffmpeg`, the
`timezonefinder` package, a git checkout, or detection results of your own. The tests marked
`realdata` read the detection stores under `local/results/`, and each skips when the store or
the species it looks for is absent. To leave them out, run this in place of the command above:

```bash
python -m pytest -q -m "not realdata"
```

On the development computer that takes under half a minute and ends with a line like this:

```text
1186 passed, 1 skipped, 17 deselected in 17.40s
```

To run only the pipeline's tests, or only the review app's, give the folder (`tests` or
`webapp/tests`):

```bash
python -m pytest tests -q
```

### Test conventions

**Fixtures that apply to every test** (pytest's autouse fixtures):

- `_unknown_deployment_guard`, in `bushchorus/conftest.py`, applies to all tests. It fails a
  test that looks up a deployment id that is not in the list of deployments. A test marked
  `unknown_deployment` is exempt.
- `no_real_sleep`, in `tests/conftest.py`, applies to the pipeline's tests. It replaces
  `time.sleep` with a recorder and returns the list of requested durations. A test that needs
  elapsed time sets file times with `os.utime`.
- `_no_prewarm`, in `webapp/tests/conftest.py`, applies to the review app's tests. It sets
  `BUSHCHORUS_PREWARM=0`, so the app does not start its background cache warm-up.
- `_isolate_nas_dir`, in `webapp/tests/conftest.py`, applies to the review app's tests. It
  points the app's second copy of the recordings (`settings.NAS_AUDIO_DIR`) at a folder that
  does not exist, so no test reads real recordings from a share.

**Markers** (declared in `bushchorus/pyproject.toml`):

- `realdata` marks a test that reads the real detection stores under `local/results/`.
- `unknown_deployment` marks a test whose subject is a deployment id that is not in the list
  of deployments. It switches off `_unknown_deployment_guard` for that test.

**The `neutral_deployments` fixture**, in `bushchorus/conftest.py`, replaces the deployments
read from your local settings file with four made-up ones at two sites (`site-a/loc-1`,
`site-a/loc-2`, `site-a/loc-3` and the ad-hoc `site-b/loc-1`, defined in
`webapp/tests/_helpers.py`) and returns them. A test that uses deployment ids requests it, so
the test passes whatever sites the person running it has.

**Other conventions:**

- `pyproject.toml` puts `bushchorus/` and `bushchorus/scripts/` on the import path, so a test
  imports a script by its name.
- The review app's test stores are built by `make_store()` from the column list
  `DETECTION_COLUMNS` in `webapp/tests/conftest.py`. `test_store_schema.py` compares that list
  with the columns `step03_aggregate.py` writes, so a new store column fails until the list
  gains it.
- A deprecation warning from Starlette, the web framework under FastAPI, fails the test that
  raises it.
- To keep your own site's names out of anything you publish, list them one per line in
  `local/private-strings.local.txt`, which git ignores. `webapp/tests/test_identity.py` then
  fails when a file that would be published, other than `LICENSE`, holds one of them. The test
  skips when the list is absent.

### Lint and type check

Ruff and pyright are command-line tools that are not installed in the conda environment, and
`requirements-dev.txt` does not install them. Each must be on `PATH` while the environment is
active. This project's copies are in conda's base environment, installed from conda-forge:

```bash
conda install -n base -c conda-forge ruff pyright
```

Lint the code with ruff, using the rules in `pyproject.toml`:

```bash
ruff check .
```

Type-check with pyright, giving it the environment's Python so that it finds the installed
packages. It checks the review app, the pipeline scripts, the modules beside them and both test
suites, and that set is kept at zero errors.

```bash
pyright --pythonpath "$(which python)"
```

### Markdown lint

The `.md` files pass `markdownlint-cli2`, another command-line tool installed outside the
conda environment, with the rules in `.markdownlint.jsonc` at the repository root. This
project's copy is installed with Homebrew:

```bash
brew install markdownlint-cli2
```

Change to the repository root:

```bash
cd ..
```

Run it. The arguments that start with `#` are folders to leave out.

```bash
markdownlint-cli2 "**/*.md" "#node_modules" "#.git" "#.pytest_cache"
```

### Refreshing the lock files

After a deliberate install or upgrade of a package, write both lock files again from the
environment and commit them together.

1. Write the conda file:

   ```bash
   conda env export -n bushchorus_env --no-builds > environment.bushchorus_env.yml
   ```

2. Open `environment.bushchorus_env.yml` and delete the `variables:` and `prefix:` sections at
   its end. `variables:` holds the variables stored in the conda environment, which can include
   an API key, and `prefix:` holds the install path on your computer.
3. Write the pip file:

   ```bash
   pip freeze > requirements.lock.txt
   ```

4. Count the lines of the pip file that point at a path on your computer:

   ```bash
   grep -c "@ file://" requirements.lock.txt
   ```

   The count must be 0. Such a line cannot be installed on another computer. It appears when a
   package was installed some other way than with `pip` from the package index, for example
   with `conda install`. Do not commit the files. Put the environment back from the committed
   lock files (see [The tested versions](#the-tested-versions)) and repeat the install with `pip`.
5. Run the tests. `webapp/requirements.txt` is the package list of the review app's container,
   a subset of `requirements.lock.txt`, and `webapp/tests/test_container.py` fails when the
   two disagree on a version or the container's list lacks a package it needs. Edit
   `webapp/requirements.txt` to match.
