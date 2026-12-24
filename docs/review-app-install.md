# Installing the review app

The review app is a small, server-rendered web app for **browsing and verifying species
detections** from passive acoustic monitoring. It turns the output of the detectors (BirdNET
2.4, BirdNET 3.0, VicFrogNET, Perch) into reviewable pages: per-species activity, playable
clips cut on demand from the recordings, reference calls for comparison, and a review workflow
that records a verdict per detection.

This guide covers running and configuring the app. Using the app is in the
[review app user guide](review-app-user.md).

To try the app, run the pipeline first (steps 1 to 4 of the [getting-started guide](getting-started.md)) to create
the review data, then run the app one of the two ways below. Nothing needs configuring.

## Contents

The rest of this guide is for later:

- [The data it expects](#the-data-it-expects): the folders and files the app reads.
- [Configuration](#configuration): the settings, each an environment variable.
- [Security](#security): the network the app is built for.
- [Deploy on a NAS](#deploy-on-a-nas) and [Licence](#licence).

Backing up the verdict database, `reviews.sqlite`, which build is live and checking the pages
of a running app are in the [review app operating guide](review-app-operating.md). How the app is built, its tables, its
tests and its modules are in the [review app maintainers' guide](review-app-maintainers.md).

## Run it on your own computer

Follow step 6 of the [getting-started guide](getting-started.md#6-run-the-review-app): it installs the app's packages into the
`bushchorus_env` conda environment and starts the server with
`uvicorn webapp.app:app --reload --port 8000`. `--reload` restarts the server when a file of
the app changes.

`webapp/requirements.txt` lists the same seven packages with everything they depend on, each
pinned to the version the container image installs. The getting-started line installs them
unpinned.

## Run it in a container on another computer

These steps build the image on a computer that has Docker, from an archive made on your own
computer, and run it with plain Docker. For a NAS with Portainer, follow the
[review app NAS guide](review-app-synology-nas-deploy.md) instead. The two routes use the same image and
different compose files: `docker-compose.yml` in this folder for plain Docker, and
`deploy/compose.yml` for the NAS guide.

1. On your own computer, build the archive as items 1 to 3 of the [review app NAS guide](review-app-synology-nas-deploy.md#1-build-the-image)
   describe. The archive holds the app and your local settings file. When that file does not
   exist it holds only the example file, and the app in the container knows none of your
   deployments.
2. Copy these to the other computer, by any means: `webapp/deploy/build.tar.gz`,
   `webapp/docker-compose.yml`, the `local/results/`, `local/reports/` and `local/clips/`
   folders, and the recordings as `<site>/<location>/` folders.
3. On the other computer, in the folder that holds the two files, build the image.

   ```sh
   docker build -t bushchorus:latest - < build.tar.gz
   ```

4. Edit `docker-compose.yml`. Each of the five mount lines with `/path/to/` joins a folder on
   that computer (left of the colon, the part to change) to a folder in the container (right of
   it, to leave).

   | Line contains | Put the path of |
   |---|---|
   | `:/backups` | an empty folder for copies of the verdict database |
   | `:/audio:ro` | the folder that holds the `<site>/` folders of recordings |
   | `:/app/bushchorus/local/results:ro` | the copied `results/` folder |
   | `:/app/bushchorus/local/reports:ro` | the copied `reports/` folder |
   | `:/app/bushchorus/local/clips:ro` | the copied `clips/` folder |

   The mount line above them, `reviews:/data`, needs no change. It keeps the verdict database
   in a volume Docker manages, named `reviews`. This `/data` is the container's
   `BUSHCHORUS_REVIEW_DIR`. It is separate from the `data/` folder of recordings.

   To open the app on another port, change the left side of `"8000:8000"`. Settings go in
   the `environment:` block.
5. Start the container. This uses the image from step 3 and builds nothing.

   ```sh
   docker compose -f docker-compose.yml up -d
   ```

6. Open `http://<that computer>:8000` from your own computer, with that computer's name or
   address.

The container's log holds the app's warnings.

```sh
docker compose -f docker-compose.yml logs
```

The app runs in the container as the user `PUID`:`PGID` (default 1000:1000), which must be able
to read the mounted folders and write to the backups folder. Set both in the `environment:`
block. What the container does when it cannot is in the [review app NAS guide](review-app-synology-nas-deploy.md#which-user-the-app-runs-as-puid--pgid).

Stopping or recreating the container keeps the `reviews` volume. Removing the volume, as
`docker compose down -v` does, deletes every verdict.

Adding a deployment to the local settings file means repeating steps 1 to 3 and step 5, since
the file is part of the image.

## The data it expects

The pipeline in `bushchorus/scripts/` produces three folders the app reads. In the paths
below, `<profile>` is a detector profile: `birds`, `frogs`, `birdnet3` or `perch`.

- `local/results/<profile>/detections.sqlite` — the detections of each detector. The app reads
  them through read-only connections. At startup it also adds its indexes to each file, which
  makes pages faster and changes no detection. Where the folder is mounted read-only, as in
  the container, it skips that and logs a warning that needs no action.
- `local/reports/` — `inventory.csv`, which the chart of recording hours reads, and in
  `local/reports/<profile>/` the photo credits (`photo_sources.csv`), reference-call credits
  (`reference_sources.csv`) and conservation listings (`conservation_status.csv`). Without
  this folder the app runs, and photos show no credit, species show no conservation badge and
  that chart is empty.
- `local/clips/<profile>/<scientific name>/` — species photos and reference calls with their
  credit files. The clips of detections are not here: the app cuts those into its clip cache.

The recordings are read separately. A clip is cut from
`<BUSHCHORUS_NAS_AUDIO>/<site>/<location>/<file>` when that variable is set and the file is
there, otherwise from the deployment's folder under `BUSHCHORUS_DATA_ROOT`, and last by file
name anywhere under that folder. The second copy is always laid out `<site>/<location>/`,
including for a deployment whose `path` in the local settings file is something else.

The app keeps its own data in two places: `BUSHCHORUS_REVIEW_DIR` (the verdict database and the
clip cache) and `BUSHCHORUS_BACKUP_DIR` (copies of the verdict database). Starting the app also
creates the `local/results/`, `local/reports/`, `local/clips/` and `models/` folders in
`bushchorus/` when they are absent.

Two optional files hold notes you write for your own reviewers. Both are absent on a new
install. The image build copies both, so a container shows a change to them after the image is
built again.

- `bushchorus/local/models/perch/advisories.csv` holds the advisory banners. Give it the header
  `scientific_name,advisory` and one row for each species, keyed on the canonical scientific
  name.
- `bushchorus/local/webapp/templates/site/known-traps.html` is HTML shown under *Known traps*
  on the How to review page.

## Configuration

Nothing here needs setting to try the app. Every setting below is an environment variable, read
from the environment the app is started in. On your own computer, set them as the
[environment guide](environment.md#settings) shows for the pipeline's. In a container, put them in the `environment:`
block of the compose file and start the container again. Sites and deployments are not
settings: they come from the local settings file, `bushchorus/local/deployments.local.toml`,
described in [the local settings file](data-organization.md#the-local-settings-file) section of the data organisation guide.

| Variable | Default | What it sets |
|---|---|---|
| **Where things are, and who the owner is** | | |
| `BUSHCHORUS_REVIEWER_ID` | `reviewer` | the owner's id: a short name of lower-case letters, digits, `.`, `_` and `-`, starting with a letter or digit, that the owner's verdicts are stored under. Choose it before the first review and keep it: a changed value starts a second identity beside the existing verdicts, and the app warns at startup when the id has no verdicts in a database that holds some |
| `BUSHCHORUS_REVIEWER` | `Reviewer` | the owner's name as the pages show it, and may change freely |
| `BUSHCHORUS_DATA_ROOT` | `data/` beside `bushchorus/` | the pipeline's recordings folder, described in the environment guide's [Settings](environment.md#settings) table |
| `BUSHCHORUS_NAS_AUDIO` | unset | a second copy of the recordings, on any disk, tried first when cutting a clip; the container image sets it to `/audio` |
| `BUSHCHORUS_LOCAL_DIR` | `bushchorus/local/` | the pipeline's local folder, described in the environment guide's [Settings](environment.md#settings) table; the app reads the local settings file, the species tables, `results/`, `reports/` and `clips/` from it. The image sets `/app/bushchorus/local` |
| `BUSHCHORUS_REVIEW_DIR` | `~/.bushchorus` | the folder of the verdict database `reviews.sqlite` and the clip cache; the container image sets it to `/data` |
| `BUSHCHORUS_BACKUP_DIR` | `/backups` | where **Back up now** writes its copy of the verdict database; on your own computer set it to a folder of yours, since where `/backups` cannot be created **Back up now** reports "Backup failed" |
| `BUSHCHORUS_FFMPEG` | the `ffmpeg` on `PATH` | the ffmpeg program that cuts clips |
| `BUSHCHORUS_BATCH` | unset | the deployments the pages show by default, as comma-separated `<site>/<location>` ids; unset means every deployment not given `skip = true` in the local settings file |
| **The clips and the review method** | | |
| `BUSHCHORUS_CLIP_PAD` | `1.0` | seconds of audio added each side of a detection in a clip |
| `BUSHCHORUS_CLIP_GAP_MIN` | `10` | minutes that separate two clips of one deployment when a species page shows its most or least confident detections |
| `BUSHCHORUS_CLIP_POOL` | `500` | how many of the most or least confident detections those clips are picked from |
| `BUSHCHORUS_CLIP_CACHE_MB` | `2048` | the size cap for the clip cache, in megabytes; after cutting a new clip the app deletes the least recently played clips over the cap, and a deleted clip is cut again on its next play |
| `BUSHCHORUS_REVIEW_CONFIDENCE` | `0.95` | the level of the precision interval, and the confidence each pool's total is planned at |
| `BUSHCHORUS_REVIEW_MARGIN` | `0.10` | the half-width a pool's total is planned for and its precision estimate counts as finished at |
| `BUSHCHORUS_REVIEW_PILOT` | `20` | the clips at the head of each pool's preset order that fix its total; a pool this size or smaller is reviewed in full |
| `BUSHCHORUS_PERIOD_GAP_DAYS` | `14` | a gap of more than this many days in a location's recording dates starts a new period on the species page's by-period line |
| `BUSHCHORUS_RELISTEN_GAP` | `20` | how many verdicts the reviewer must save after a clip's last verdict event before it can be served again as a blind re-listen; saves on any species count |
| `BUSHCHORUS_PREWARM` | `1` | `0` skips filling the chart caches at startup |
| **Cloudflare Access and other reviewers** | | |
| `BUSHCHORUS_REVIEWER_EMAIL` | unset | the owner's Cloudflare Access login email |
| `BUSHCHORUS_REVIEWERS` | unset | further reviewers, as `id:Display Name:email` entries separated by `;`, such as `sam:Sam:sam@example.com` |
| `BUSHCHORUS_ACCESS_TEAM` | unset | the Cloudflare Zero Trust team name, the `<team>` in `https://<team>.cloudflareaccess.com`; with the AUD tag, turns on the login check |
| `BUSHCHORUS_ACCESS_AUD` | unset | the AUD tag Cloudflare shows for the Access application |
| `BUSHCHORUS_PUBLIC_URL` | unset | the address the app is opened at from outside the network, as `scheme://host[:port]` with no path; a value with a path stops the app at startup |
| **In the container only** | | |
| `BUSHCHORUS_HOST` | `0.0.0.0` | the address the entrypoint starts uvicorn on; on your own computer uvicorn's `--host` does that job |
| `BUSHCHORUS_PORT` | `8000` | the port the entrypoint starts uvicorn on; on your own computer uvicorn's `--port` does that job |
| `PUID` | `1000` | the user the app runs as: the owner of the mounted folders |
| `PGID` | `1000` | the group the app runs as |

### Reviewer identity

**The owner** is the reviewer the app itself is set up with (`BUSHCHORUS_REVIEWER_ID`).
Everyone who opens the app on your network is recorded as the owner, with or without
Cloudflare Access; Access identifies only the reviewers who come in through the tunnel.

### Cloudflare Access

Cloudflare Access is the only sign-in the app can check. Its settings are under Cloudflare
Access in the table above; what the app checks, and why the port stays on your own network, is
in the [security policy](../SECURITY.md).

## Security

The app has no sign-in of its own, so it is not safe to put on the internet as it is: anyone
who can reach its port can change verdicts. The [security policy](../SECURITY.md) says what
that means and how to put Cloudflare Access in front of it.

## Deploy on a NAS

Building the image on a NAS with Portainer, copying the data to it, the nightly backup job and
updating are in the [review app NAS guide](review-app-synology-nas-deploy.md).

## Licence

MIT, with non-commercial model licences to note: see the [licence section](../readme.md#licence)
of the readme.
