# Getting started

Bush Chorus finds animal calls in field recordings and lets you check them. The first run uses
two detectors: BirdNET 2.4 for birds and VicFrogNET for sixteen frogs of south-eastern
Australia. Two more are optional and can be added later: Perch 2.0 for mammals, birds and
frogs, and BirdNET 3.0 for birds, frogs, mammals and insects. Where detectors overlap, the
review app shows what each one reported. Each detector flags the short clips where it thinks a
species is calling. The review app plays those clips so a person can accept or reject each one,
and the results show how often each species was heard, where and when. The models are described
in the [detectors guide](detectors.md) and the project in the [overview](overview.md).

## Contents

The steps, in order:

- [Prerequisites](#prerequisites): installing conda and ffmpeg, and downloading the project.
- [1. Environment](#1-environment): the conda environment and the pipeline's packages.
- [2. Get the frog model (VicFrogNET)](#2-get-the-frog-model-vicfrognet): a download from Zenodo.
- [3. Add your site and recordings](#3-add-your-site-and-recordings): the local settings file and the recordings folder.
- [4. Run the pipeline](#4-run-the-pipeline): the first run.
- [5. Where results go](#5-where-results-go)
- [6. Run the review app](#6-run-the-review-app)
- [7. Add the Perch detector](#7-add-the-perch-detector): optional, after the first run.
- [8. Add the BirdNET 3.0 detector](#8-add-the-birdnet-30-detector): optional, after the first run.

The site profile, the frog reference calls, Perch and BirdNET 3.0 are optional; the first run
needs none of them.

## Prerequisites

Bush Chorus needs two other programs:

- **conda** installs the Python that the project runs on (step 1).
- **ffmpeg** cuts the clips in the review app. Its `ffprobe` reads the recordings for the audio
  check. Both must be on `PATH`.

### Windows

Open PowerShell from the Start menu and give these two commands.

This installs conda, as Miniconda, its small version:

```powershell
winget install -e --id Anaconda.Miniconda3
```

This installs ffmpeg:

```powershell
winget install -e --id Gyan.FFmpeg
```

Then open **Anaconda Prompt** from the Start menu. Type the commands in these guides there,
apart from those marked for macOS and Linux. PowerShell and Command Prompt do not find conda.

### macOS and Linux

- Install conda from [Anaconda's installation page](https://www.anaconda.com/docs/getting-started/installation). Choose Miniconda there, the small version.
- Install ffmpeg from the [ffmpeg download page](https://ffmpeg.org/download.html).

### Download the project

1. Download the [project's ZIP file](https://github.com/brendam/bushchorus/archive/refs/heads/main.zip) from GitHub.
2. Unzip it into your home folder. On Windows, right-click it, choose **Extract All** and
   change the folder to `C:\Users\<your name>`.
3. Change to the folder it makes, `bushchorus-main`. A new terminal or Anaconda Prompt starts
   in your home folder.

   ```bash
   cd bushchorus-main
   ```

The code is in a `bushchorus` folder inside it. Each later `cd bushchorus` in this guide goes
there. Skip it when the window is already in that folder.

If you use git, you can clone `https://github.com/brendam/bushchorus.git` instead. The folder is
then named `bushchorus`.

## 1. Environment

A dedicated conda env named `bushchorus_env` on Python 3.11, the version the project is tested
on. Full details and package versions in the [environment guide](environment.md).

This creates the environment:

```bash
conda create -y -n bushchorus_env --override-channels -c conda-forge python=3.11
```

The command takes Python from conda-forge. Without `--override-channels -c conda-forge`, a new
Miniconda stops until you accept the terms of Anaconda's own channels.

This activates it:

```bash
conda activate bushchorus_env
```

This installs the pipeline's packages:

```bash
pip install birdnet-analyzer==3.0.0 birdnet==1.6.0 matplotlib timezonefinder guano
```

Keep the version numbers in the command: BirdNET 3.0 analysis stops with a filter error on
newer `birdnet` versions. This should be fixed in BirdNET-Analyzer 3.1.0, which is not yet
released.

The install brings in about 70 packages, TensorFlow among them. It took about four minutes on
the development computer, most of it downloading.

The pipeline needs `guano`; `timezonefinder` is optional. What each does is in the environment
guide's [Packages and versions](environment.md#packages-and-versions) section.

## 2. Get the frog model (VicFrogNET)

The bird model needs no setup. The first run downloads it (about 125 MB) and later runs reuse
it. The frog detector runs on the same model. If the download is interrupted, the run reports
that the analysis failed: give the same command again.

Frogs also need the VicFrogNET classifier, which is not part of the download (the weights are
large). Download it once from Zenodo and unzip it into `bushchorus/models/vicfrognet/`:

- Record: the [VicFrogNET Zenodo record](https://doi.org/10.5281/zenodo.17773400) (CC-BY-4.0)
- File: the [model zip](https://zenodo.org/records/17773400/files/VicFrogNET.zip?download=1), `VicFrogNET.zip` (30 MB). It unzips to a `VicFrogNET/` folder holding
  the model, `VicFrogNET.tflite`, with its labels, parameters and sample counts.

`config.py` finds the `.tflite` under that folder whatever its file name.

> **VicFrogNET is a Victorian model.** It knows 16 frog species of south-eastern Australia and
> gives an unfamiliar frog one of their labels (details in the detectors guide's
> [Frogs](detectors.md#frogs-vicfrognet) section). Outside Victoria and its neighbours, treat its detections with
> caution and expect to review more of them.

The model's provenance and attribution are in its [source note](../bushchorus/models/vicfrognet/SOURCE.txt),
`bushchorus/models/vicfrognet/SOURCE.txt`.

**Optional: the frog reference calls.** The same Zenodo record holds
`Training_data_with_700noise.zip` (396 MB, about 550 MB unzipped), the clips the model was
trained on. Unzip it to `bushchorus/models/vicfrognet/training_data/` (details in the reference
calls guide's [Frogs](reference-calls.md#frogs-step07_vicfrognet_reference_clipspy) section).

## 3. Add your site and recordings

The pipeline processes the deployments listed in a local settings file. A new copy has only
an example entry, so add your own before the first run.

1. Copy `bushchorus/deployments.example.toml` to `bushchorus/local/deployments.local.toml` and
   replace the example entry with your own site(s).

   ```toml
   [towns]
   "my-site" = [-36.76, 144.28]

   [[deployment]]
   site = "my-site"
   location = "dam"
   source = "audiomoth"    # optional: this is the default
   ```

   The `[towns]` position is a rough fallback for the site and does not replace a deployment's
   own position. `source` says what made the recordings; leave it out for an AudioMoth. The
   other values are in the [multi-source audio guide](multi-source-audio.md).
2. Give each location a `[[deployment]]` with a `site` and a `location`. Its id is
   `<site>/<location>`.
3. Put the recordings in `data/<site>/<location>/`, beside the `bushchorus/` folder. Set
   `BUSHCHORUS_DATA_ROOT` to keep them somewhere else. Folder layout and file naming are in
   the [data organisation guide](data-organization.md).
4. Give each deployment a position. An AudioMoth set up with the Chime app writes it into every
   WAV; otherwise add a `DEPLOYMENT.txt` to the recordings folder, or let the first run ask for
   it (details in the AudioMoth position setting guide's
   [Where a deployment's position comes from](audiomoth-position-setting.md#where-a-deployments-position-comes-from) section).
5. Optional: write a site profile for the site; the Perch species list is built from it, and it
   is where you exclude a species at the site. Copy `bushchorus/profiles/example-site.toml` to
   `bushchorus/local/profiles/<site>.toml`, creating the `profiles` folder, and change
   `[location]` to your site's position. Every key is explained in the data organisation
   guide's [Site profile](data-organization.md#site-profile) section.

   ```toml
   [location]
   lat = -36.76
   lon = 144.28
   radius_km = 25          # species recorded within this distance go on the Perch list

   [exclude]
   species = []            # scientific names to leave out of this site's results
   ```

## 4. Run the pipeline

Work from the `bushchorus/` folder with the environment active:

```bash
conda activate bushchorus_env
cd bushchorus
```

**First, list the recordings.** This writes the inventory the reports and the review app's
effort chart read. Run it again whenever you add recordings.

```bash
python scripts/step01_inventory.py
```

**Then run the detectors.** Choose one of the two commands below, or the three step commands
after them.

The full run analyses the recordings with the bird and frog detectors, builds the results and
reports, and fetches a photo and reference calls for each species found. It fetches
conservation status too, for Australia. Set `BUSHCHORUS_COUNTRY_CODE` to `AU` for the national
list, and `BUSHCHORUS_ALA_REGION` to your state or territory (for example `VIC`) to read its
list as well (see [Settings](environment.md#settings) in the environment guide). The fetch needs an internet connection.

```bash
python scripts/run_all.py --profiles birds frogs
```

The quick run does the same analysis, results and reports and skips the fetch. Use it offline,
or for a re-run when the species resources are already in place.

```bash
python scripts/run_all.py --profiles birds frogs --no-resources
```

A detector that finds nothing in your recordings is not an error. The run prints a warning
that names it, carries on with the other detectors, and writes no results or reports for that
one. A short test set of a few files will often find no frogs.

On a first run, before the review app is installed, the run also prints that the review app
is unreachable and that there is no verdict database yet. Both are expected.

**How long it takes.** On the computer this was developed on (Apple M5, 24 GB), BirdNET 2.4
analyses 30,000 to 50,000 55-second files an hour. VicFrogNET runs on the same engine at the
same rate, so birds and frogs together take about twice one pass. BirdNET 3.0 analyses about
16,000 files an hour. Perch is far slower, at 800 to 1,200 files an hour, so a large set of
recordings is an overnight job or longer. Your computer may differ.

**To shorten a run.** To skip a location for the frog pass only, add `frog_skip = true` to its
entry in the local settings file. Birds still run everywhere (details in the pipeline
guide's [Re-running part of the pipeline](pipeline.md#re-running-part-of-the-pipeline) section).

This first run leaves out the two optional detectors. Add either once the first run works: see
the [Perch](#7-add-the-perch-detector) and [BirdNET 3.0](#8-add-the-birdnet-30-detector) steps below. Perch needs more packages and a species list
built for your site, and it takes far longer to run. BirdNET 3.0 needs neither.

**Or run one detector a step at a time.** These three commands do the analysis, results and
reports for the frog detector alone. Leave out `--profile` for birds.

This analyses every deployment with the frog detector:

```bash
python scripts/step02_run_birdnet.py --all --profile frogs
```

This builds the frog results from the raw files:

```bash
python scripts/step03_aggregate.py --profile frogs
```

This writes the frog tables and charts:

```bash
python scripts/step05_report.py --profile frogs
```

The [pipeline guide](pipeline.md) describes what each step does, and the [scripts reference](scripts-reference.md) lists every option.

## 5. Where results go

- `bushchorus/local/results/<profile>/detections.{sqlite,csv}` — every detection the pipeline
  keeps
- `bushchorus/local/reports/<profile>/` — summary tables and charts
- `bushchorus/local/clips/<profile>/<scientific>/` — reference calls and species photo (folders
  keyed on scientific name)
- `bushchorus/logs/` — a log of each run
- A detector that found nothing has no `detections` files, reports or clips.

`<profile>` is the detector profile: `birds`, `frogs`, `perch` or `birdnet3`. The [outputs guide](outputs.md)
gives the full schema.

## 6. Run the review app

The review app plays each detection's clip and records your verdict on it. It reads the
results above and cuts clips from the recordings on request.

Work from the `bushchorus/` folder with the environment active:

```bash
conda activate bushchorus_env
cd bushchorus
```

This installs the review app's packages:

```bash
pip install fastapi "uvicorn[standard]" jinja2 python-multipart pydantic pandas "pyjwt[crypto]"
```

This starts the app:

```bash
uvicorn webapp.app:app --reload --port 8000
```

Then open <http://localhost:8000>. Settings, the container build and deployment are in the
[review app installation guide](review-app-install.md).

![The index page in the Birds class and Current batch scope: the Class and Scope menus in the top bar, the summary line, the charts, and the first species rows with their detector counts, verdict tallies and To do.](images/review-app/01-index.png)

## 7. Add the Perch detector

Perch 2.0 detects mammals, birds and frogs. Set it up after the first run.

Work from the `bushchorus/` folder with the environment active, as for the first run:

```bash
conda activate bushchorus_env
cd bushchorus
```

1. Install its packages into the same environment.

   ```bash
   pip install opensoundscape "bioacoustics-model-zoo[perch]" tensorflow-hub
   ```

   The model itself, about 400 MB, downloads the first time a Perch command needs it, which
   on a new install is step 3. The environment guide says where it is kept, under
   [Model download](environment.md#model-download).
2. Write the site profile if you have not already (step 3, item 5).
3. Build the species list that limits Perch. Without one, Perch reports species from all over
   the world. The build searches online records of what has been found near the site profile's
   position. `<site>` is the site's name, as in `local/profiles/<site>.toml`. Type it without
   the angle brackets: with them left in, the command does not run.

   ```bash
   python scripts/perch_build_allowlist.py --site-profile <site>
   ```

4. Run Perch.

   ```bash
   python scripts/run_all.py --profiles perch
   ```

   With no `--profiles`, `python scripts/run_all.py` runs every detector, BirdNET 3.0 included.
5. Sort the species into the review app's class tabs, then restart the review app. Until you do
   this, the app shows every Perch species under Other.

   ```bash
   python scripts/build_species_class.py --site-profile <site>
   ```

Settings, the confidence floors and running a large batch are in the environment guide's
[Perch 2.0](environment.md#perch-20) section.

## 8. Add the BirdNET 3.0 detector

BirdNET 3.0 is a newer BirdNET model that detects birds, frogs, mammals and insects. It runs
beside BirdNET 2.4 and keeps its own results. It needs no extra packages and no species list,
and it reports many more detections than BirdNET 2.4, so expect more to review.

The steps are in the detectors guide's [Add BirdNET 3.0](detectors.md#add-birdnet-30) section.
