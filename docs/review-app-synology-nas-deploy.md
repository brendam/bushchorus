# Deploy the review app on a Synology NAS

**You do not need a NAS to use the review app.** It runs on your own computer, as the
[getting-started guide](getting-started.md) shows, and in a Docker container on any computer, as the
[review app installation guide](review-app-install.md) shows. This guide is one worked example: how one instance is kept
running on a Synology NAS.

The image is built in Portainer from an archive made on your computer, the pipeline's outputs
are copied to a shared folder on the NAS, and the recordings are read from the NAS folder they
are already in.

## Contents

A first deployment is [What you need](#what-you-need), then steps [1](#1-build-the-image) to [5](#5-check-it). After that:

- [Back up the verdict database](#back-up-the-verdict-database): a scheduled snapshot, checking it, and putting
  one back.
- [Updating](#updating): what to do for each kind of change.
- [Reviewers outside the network](#reviewers-outside-the-network): a Cloudflare Tunnel with an Access login.
- [Check links after a deploy](#check-links-after-a-deploy): the link checker against the app on the NAS.
- [Scripted deploy for upgrades](#scripted-deploy-for-upgrades): `deploy.py`, for every deploy after the
  first.
- [Placeholder items in config files](#placeholder-items-in-config-files): every `<placeholder>` in this
  guide and in `compose.local.yml`, in one table.

## What you need

- A Synology NAS with Docker and Portainer, and a shared folder on it that your computer can
  mount.
- The pipeline's outputs on your computer: `local/results/`, `local/reports/` and
  `local/clips/` in `bushchorus/`.
- The recordings on the NAS, in `<site>/<location>/` folders.
- The `sqlite3` command on your computer, to check backups.
- Only for the [Reviewers outside the network](#reviewers-outside-the-network) section: a Cloudflare account with a domain on it.

Where a step says DSM, it means DiskStation Manager, the operating system of a Synology NAS.
The commands in this guide write `<NAS_HOST>` for the NAS's name or address on your network,
and `<DEPLOY_DIR>` for the deploy folder as your computer sees it with the share mounted. Every
other `<angle-bracket>` value is in the [Placeholder items in config files](#placeholder-items-in-config-files) table at the end.

## 1. Build the image

The archive carries the commit as its version, so commit your changes first. The archive holds
everything under `bushchorus/webapp/` except `tests/` and `deploy/`, the pipeline files the app
imports (`config.py`, `references.py`, `scripts/metrics.py`, `scripts/am_meta.py`), the example
settings file, the curated tables `models/perch/common_overrides.csv` and `synonyms.csv`, and
from `local/` your settings file, `species_class.csv`, `species_common.csv`, `advisories.csv`
and the known-traps page, each left out when it does not exist yet. When a file in git has
uncommitted changes the version ends in `(dirty)`; such an archive builds and runs, and its
version does not say which code it holds. The files under `local/` are outside git, so the
version never says which of them it holds either.

1. Activate the project's conda environment, which the [getting-started guide](getting-started.md) creates.

   ```sh
   conda activate bushchorus_env
   ```

2. From the repository root, change to the `bushchorus/` folder.

   ```sh
   cd bushchorus
   ```

3. Build the archive.

   ```sh
   python webapp/deploy/make_bundle.py --no-ship
   ```

   You should see a line such as
   `built build.tar.gz  (… bytes, … entries, version <version> <date>)`. Note the version. The
   file is `webapp/deploy/build.tar.gz`. `--no-ship` keeps the script from also copying
   `build.tar.gz`, `compose.yml` and `review-app-synology-nas-deploy.md` to the deploy folder.
   The deploy does not need those copies.
4. In Portainer, at `http://<NAS_HOST>:9000`, open **Images** → **Build a new image**.
5. Set **Name** to `bushchorus:latest`.
6. Set **Build method** to **Upload** and choose `build.tar.gz`. The browser uploads it from
   your computer.
7. Leave **Dockerfile path** at its default, `Dockerfile`.
8. Click **Build the image** and wait for it to finish. The build installs ffmpeg, sqlite3 and
   the Python packages.

You should see `bushchorus:latest` in the list under **Images**. If the build output ends with
an error, the image is not in the list.

## 2. Fill in `compose.local.yml`

1. Copy `bushchorus/webapp/deploy/compose.yml` to
   `bushchorus/local/webapp/deploy/compose.local.yml`, creating the folder.
2. Replace `<deploy share>`, in the four lines that have it, with the path of the shared
   folder on the NAS. In DSM, **File Station** → right-click the shared folder →
   **Properties** → **Location** shows it. Give the shared folder's path only, without the
   deploy folder. In the same four lines, replace `<deploy folder>` with the deploy folder's
   name. You create the folder in step 3.
3. Replace `<audio share>/<recordings folder>` with the NAS path of the folder that holds the
   `<site>/` folders of recordings.
4. Replace `<host port>` with a port that nothing else on the NAS uses. Portainer itself can
   use host port 8000 (for its Edge agents), so avoid that one.
5. Replace `<reviewer slug>` and `<Reviewer Display Name>`. The slug may hold lower-case
   letters, digits, `.`, `_` and `-`, and starts with a letter or digit. The owner's verdicts
   are stored under it, so choose it once and keep it. Who the owner is, and who else is
   recorded as the owner, is in the review app installation guide's [Reviewer identity](review-app-install.md#reviewer-identity) section.
6. Replace `<uid>` and `<gid>` with the numeric user and group that own the shared folders.
   If you do not know them, put `1000` for both for now and correct them in step 5.
7. Delete the whole `cloudflared:` service, from its comment lines down to its `restart:` line.
   It is added back in the [Reviewers outside the network](#reviewers-outside-the-network) section.
8. Optional: to make the pages show only some deployments by default, remove the `#` from
   the `BUSHCHORUS_BATCH` line and list their `<site>/<location>` ids, comma-separated. Left
   commented out, the pages show every deployment not given `skip = true` in the local
   settings file, `bushchorus/local/deployments.local.toml`.

Leave the other lines that start with `#` as they are. They are for Cloudflare Access.

Leave no angle-bracket placeholder values. A port or mount left as one stops the stack from
deploying, a slug or id left as one stops the container, and a display name left as one shows
on every page.

### Which user the app runs as (`PUID` / `PGID`)

The container starts as root, creates an account with the ids in `PUID` and `PGID`, and runs
the app as that account. The account must be able to read every folder the stack reads, and
write to `backups/`. Synology's [guide to shared folder permissions](https://kb.synology.com/en-global/DSM/help/DSM/AdminCenter/file_share_privilege?version=7) covers giving a user access
to a shared folder in DSM.

Before it starts the app, the container's entrypoint checks that the account can read
`local/results/`, `local/reports/`, `local/clips/` and the recordings. If one is unreadable it
logs these two lines and runs the app as root:

```text
entrypoint: WARNING — uid 1000 cannot read: /app/bushchorus/local/results
entrypoint: WARNING — starting as ROOT instead. Set PUID/PGID in the stack to the user that owns those folders (ls -ln inside the container shows the ids).
```

The check does not cover `backups/`. Step 5 looks for both.

The verdict database, `reviews.sqlite`, and the clip cache are in a Docker volume named
`reviews`. On a start where the volume's owner differs from `PUID`, the entrypoint changes the
owner of everything in it, which takes a moment when the clip cache is large.

## 3. Copy the data to the NAS

Mount the NAS share on your computer and run these from `bushchorus/`.

1. Create the deploy folder with its `data` and `backups` folders.

   ```sh
   mkdir -p "<DEPLOY_DIR>/data" "<DEPLOY_DIR>/backups"
   ```

2. See what the first copy would do. `local/clips/` holds the species photos and reference
   calls (the clips of detections are cut on the NAS). `--delete` removes a file from the NAS
   when it is gone from your computer, and `--dry-run` lists the changes without making them.

   ```sh
   rsync -rt --no-perms --no-owner --no-group --modify-window=2 --exclude=.DS_Store --delete --dry-run -v local/clips/ "<DEPLOY_DIR>/data/clips/"
   ```

3. Copy the photos and reference calls.

   ```sh
   rsync -rt --no-perms --no-owner --no-group --modify-window=2 --exclude=.DS_Store --delete local/clips/ "<DEPLOY_DIR>/data/clips/"
   ```

4. Copy the report tables. Only the CSV files go.

   ```sh
   rsync -rt --no-perms --no-owner --no-group --modify-window=2 --include='*/' --include='*.csv' --exclude='*' local/reports/ "<DEPLOY_DIR>/data/reports/"
   ```

5. Copy the detections. Only the `.sqlite` files go.

   ```sh
   rsync -rt --no-perms --no-owner --no-group --modify-window=2 --include='*/' --include='*.sqlite' --exclude='*' local/results/ "<DEPLOY_DIR>/data/results/"
   ```

   `--include='*/'` also creates every subfolder of `local/results/` and `local/reports/` on
   the NAS, empty. They do no harm.
6. List what arrived.

   ```sh
   ls "<DEPLOY_DIR>"/data/results/*/detections.sqlite
   ```

   You should see one `detections.sqlite` for each detector you ran, such as
   `…/data/results/birds/detections.sqlite`.

## 4. Deploy the stack

1. In Portainer, open **Stacks** → **Add stack**. Portainer's
   [guide to adding a stack in the web editor](https://docs.portainer.io/user/docker/stacks/add#option-1-web-editor) covers this form.
2. Set **Name** to `bushchorus`.
3. Paste the contents of `compose.local.yml` into the **Web editor**.
4. Click **Deploy the stack**.

You should see a container named `bushchorus` (the template gives it that name) under
**Containers**, running, with a health status that reads `starting` and then `healthy`. The
image checks the app every 30 s, after a 20 s start period. If Portainer reports an error
instead, check that each of the five folder paths in `compose.local.yml` exists on the NAS.

Docker names the verdict volume after the stack: `bushchorus_reviews` for a stack called
`bushchorus`. A stack created later under another name gets a new, empty volume, and the app
starts with no verdicts. Keep the stack's name.

## 5. Check it

1. Ask the app for its health.

   ```sh
   curl http://<NAS_HOST>:<host port>/healthz
   ```

   You should see `{"ok":true,"version":"<version> <date>"}`, with the version
   `make_bundle.py` printed in step 1. It means the app is running that build and the verdict
   database opens.
2. Open the container's log in Portainer (see Portainer's [guide to container logs](https://docs.portainer.io/user/docker/containers/logs)) and look for
   a line starting `entrypoint: WARNING`. You should see none. If it is there, the app is
   running as root: open the container's console in Portainer (see Portainer's
   [guide to the container console](https://docs.portainer.io/user/docker/containers/console)) and list one of the folders it names.

   ```sh
   ls -ln /app/bushchorus/local/results
   ```

   The third and fourth columns of the lines are the uid and gid that own the files. Put them
   in `compose.local.yml` as `PUID` and `PGID`, apply it as the [Updating](#updating) table says for a
   changed `compose.local.yml`, and read the log again.
3. Open `http://<NAS_HOST>:<host port>/`. You should see the species list and charts, and the
   same version in the page's footer.
4. Open a species page and play a clip and a reference call. You should see the photo with
   its credit and hear both. A clip that answers "source recording not found" means the
   recording is not at `<site>/<location>/<file>` under the recordings folder, or its
   deployment is not in the local settings file the image was built with.
5. Open **Storage** in the page's menu (`http://<NAS_HOST>:<host port>/deployments`) and
   press **Back up now**. You should see "Backed up → /backups/reviews-….sqlite" and the file
   in `<DEPLOY_DIR>/backups/`. "Backup failed" means the account in `PUID` cannot write to
   that folder.

## Back up the verdict database

`reviews.sqlite` lives in the `reviews` volume, on the NAS's own disk, and must stay there:
SQLite's write-ahead log is unreliable on a network share. Snapshots go to `backups/` on the
share. What a snapshot is, the **Back up now** button, checking and keeping snapshots, and
loading one into the app on your own computer are in the review app operating guide's
[Back up the verdict database](review-app-operating.md#back-up-the-verdict-database) section. This section adds what is specific to the NAS.

**Nightly.** In DSM's Task Scheduler, add a daily task that runs a user-defined script as
`root`, with this command as its script. Synology's [Task Scheduler guide](https://kb.synology.com/en-global/DSM/help/DSM/AdminCenter/system_taskscheduler?version=7) describes the form.
The job writes one dated snapshot a day.

```sh
docker exec bushchorus sqlite3 /data/reviews.sqlite "VACUUM INTO '/backups/reviews-$(date +%F).sqlite'"
```

Run the task once from Task Scheduler. You should see `reviews-<date>.sqlite` in
`<DEPLOY_DIR>/backups/`. The job names the container, and a job that names a container that is
gone writes nothing and reports nothing, so the check below is how a stopped job gets noticed.

**Check the snapshots.** Run the review app operating guide section's check on your computer
with the share mounted, with `<DEPLOY_DIR>/backups` as its `<backup folder>`. You should see a
line for last night. A missing night in the last 30 days means the job has stopped.

**Thin the dated snapshots.** In DSM's Task Scheduler, add a second daily task that runs a
user-defined script as `root`, at a time after the nightly task, with this command as its
script. It removes the dated snapshots that are no longer needed (which ones it keeps is in the
review app operating guide's [Back up the verdict database](review-app-operating.md#back-up-the-verdict-database) section).

```sh
docker exec bushchorus python -m webapp.thin_snapshots --apply
```

**Keep a copy off the NAS.** The live database and every snapshot are on the one NAS, so put a
recent snapshot somewhere that is itself backed up.

**Load a snapshot on your own computer.** The review app operating guide section's steps take
`<DEPLOY_DIR>/backups` as their `<backup folder>`. Snapshots are copied from the NAS to your
computer only. The `reviews` volume on the NAS is the record, and copying a database from your
computer onto it replaces that record.

**Put a snapshot back.** The review app operating guide's [steps for putting a snapshot back](review-app-operating.md#put-a-snapshot-back-into-the-container) are
for the plain Docker route. This guide gives none for the Portainer stack.

## Updating

Press **Back up now** before any of these. After pulling new code, compare the new
`compose.yml` with your `compose.local.yml` and carry across any new lines.

Each row is one kind of change, with what applies it and how to confirm it took.

| What changed | What to do | How to confirm |
|---|---|---|
| App code | Run the [scripted deploy](#scripted-deploy-for-upgrades). In Portainer: step 1, then **Containers** → `bushchorus` → **Recreate**, which starts a new container on the new image with the stack's existing settings. | Step 5, item 1: `/healthz` shows the new version. |
| `compose.local.yml` (a setting, a path, a port) | Run the scripted deploy. In Portainer: **Stacks** → `bushchorus` → **Editor**, paste the new `compose.local.yml`, click **Update the stack**. Recreate does not apply a changed `compose.local.yml`. | `/healthz` answers; the changed setting shows. |
| New pipeline results, same deployments | Step 3, items 2 to 5. No restart: the app notices that the files changed. | The index page shows the new counts. |
| New pipeline results that changed a species table in `local/models/perch/` | Copy the data as above, then deploy as for app code: the table is part of the image. | The species shows its name. |
| A deployment added to the local settings file | Put its recordings on the NAS as `<site>/<location>/`. Copy the data as above, then deploy as for app code: the file is part of the image. | A clip of the new deployment plays. |

The `reviews` volume survives all of these.

Which files make a commit "app code" is the list at the top of [step 1](#1-build-the-image). A commit that touches
none of them needs no deploy.

### Which build is live

Where the app shows its build version, and the command that lists the commits made since that
build with `<deployed>`, are in the review app operating guide's [Which build is live](review-app-operating.md#which-build-is-live) section.

## Reviewers outside the network

The app's settings for Cloudflare Access, and the warning about a request that carries no
login, are in the review app installation guide's [Cloudflare Access](review-app-install.md#cloudflare-access) section. The `cloudflared:`
service in `compose.local.yml` runs the tunnel and takes its token in place of
`<paste the tunnel token>`. Each of the settings is a line in `compose.local.yml` that starts
with `#` until it is filled in.

The Cloudflare lines in `compose.local.yml` take these placeholders:

| Placeholder | What it is | Example | Where to find it |
|---|---|---|---|
| `<paste the tunnel token>` | the token of a Cloudflare Tunnel | | Cloudflare, the tunnel's Configure page |
| `<team>` | your Cloudflare Zero Trust team name | | Cloudflare |
| `<the Access application's AUD tag>` | the tag Cloudflare shows for the Access application | | Cloudflare, the application's overview |
| `<owner email>` | the email the owner signs in to Cloudflare Access with | | you choose it |
| `<public host>` | the host name reviewers open from outside | `listen.example.org` | you choose it |

## Check links after a deploy

The link checker `walk_site.py`, its commands and the two results to expect are in the
review app operating guide's [Check the pages of a running app](review-app-operating.md#check-the-pages-of-a-running-app) section; the app on the NAS is at
`http://<NAS_HOST>:<host port>`.

## Scripted deploy for upgrades

`deploy.py` does step 1 and the Recreate or stack update through Portainer's API, for a stack
that already exists, and checks the result. It does not copy the data (step 3).

Set it up once:

1. Copy `bushchorus/webapp/deploy/deploy.env.example` to
   `bushchorus/local/webapp/deploy/deploy.local.env`, which git ignores, and set these three
   lines. The other lines can stay as they are.

   ```text
   PORTAINER_URL=http://<NAS_HOST>:9000
   APP_URL=http://<NAS_HOST>:<host port>
   STACK_NAME=bushchorus
   ```

2. Create a Portainer access token, as Portainer's [guide to access tokens](https://docs.portainer.io/api/access#creating-an-access-token) describes. The token
   carries your full Portainer rights. The script reads it from the environment variable
   `PORTAINER_TOKEN`. When that is unset, on macOS, it reads the login keychain item whose name
   is the `KEYCHAIN_LABEL` in `deploy.local.env` (default `Portainer`): create that in Keychain
   Access as a password item, with the token as its password and any account name.
3. Activate the environment.

   ```sh
   conda activate bushchorus_env
   ```

4. Install `httpx`, which the script imports.

   ```sh
   pip install httpx
   ```

Each deploy, with the environment active and from `bushchorus/`:

1. Print the plan. This changes nothing on the NAS; it does rebuild the local `build.tar.gz`.

   ```sh
   python webapp/deploy/deploy.py
   ```

   You should see the live version and the archive's version, whether `compose.local.yml`
   differs, whether anyone else is reviewing, and `plan only`. When there is nothing to
   deploy it says so instead.
2. Deploy.

   ```sh
   python webapp/deploy/deploy.py --yes
   ```

   You should see `live: <version> <date>` and two `curl` commands that repeat the check.
   After a new image, it then removes the app's earlier images that no container uses and
   prints how many.

The script stops if the archive's version is `(dirty)` or `unknown`, so commit the files that
go into the archive first (the list at the top of step 1, the local settings file included).
It decides what to do from the plan:

- The live version differs from the archive's: it builds the image, then updates the stack when
  `compose.local.yml` differs from the deployed stack and recreates the container when it does
  not. `--mode stack` or `--mode recreate` chooses instead.
- Only `compose.local.yml` differs: it updates the stack and builds no image.
- Neither differs: it does nothing.
- The running container's entrypoint, working folder or mounts differ from the image's: it
  updates the stack, because a recreate would keep the old container's paths. It refuses
  `--mode recreate`, and it refuses to deploy at all while `compose.local.yml` still mounts a
  folder the image does not hold. Correct the mount in `compose.local.yml` first.

**It waits for a quiet moment.** The plan asks the app for each reviewer's last request since
it started. The script refuses to deploy while a reviewer other than the owner made a request
in the last 10 minutes, because a restart interrupts them for about 15 s. `--force` deploys
anyway. When the app does not answer that question, the plan says the activity is unknown and
the deploy is not blocked.

## Placeholder items in config files

Text in `<angle brackets>` needs to be replaced by your values. The Cloudflare ones are under
[Reviewers outside the network](#reviewers-outside-the-network).

| Placeholder | What it is | Example | Where to find it |
|---|---|---|---|
| **In this guide's commands** | | | |
| `<NAS_HOST>` | the NAS's name or address on your network | `nas.local` | the address you open Portainer at |
| `<DEPLOY_DIR>` | the deploy folder, as your computer sees it with the share mounted | `/Volumes/shared/deploy` | you create it in step 3 |
| **In `compose.yml`** | | | |
| `<deploy share>` | the shared folder that holds the deploy folder, as the NAS sees it | `/volume1/shared` | step 2 |
| `<deploy folder>` | the deploy folder's name | `deploy` | you choose it |
| `<audio share>` | the shared folder that holds the recordings, as the NAS sees it | `/volume1/shared` | step 2 |
| `<recordings folder>` | the folder in it that holds the `<site>/` folders of recordings | `recordings` | step 2 |
| `<host port>` | the port the app is opened on, on your network | `8080` | you choose it |
| `<reviewer slug>` | the owner's id, which the owner's verdicts are stored under | `alex` | you choose it |
| `<Reviewer Display Name>` | the owner's name as the pages show it | `Alex Ng` | you choose it |
| `<uid>`, `<gid>` | the numeric user and group that own the shared folders | `1000`, `1000` | step 2 |
| `<deployed>` | the first part of the version the running app shows | `abc1234` | [Which build is live](#which-build-is-live) |

The deploy folder holds `data/results/`, `data/reports/`, `data/clips/` and `backups/`. With
the examples above it is `/volume1/shared/deploy` on the NAS, and the stack reads
`/volume1/shared/deploy/data/results`.

The files this guide uses are in `bushchorus/webapp/deploy/` in the repository:

- `compose.yml` — the template for `compose.local.yml`. A stack is Portainer's name for the
  containers one compose file describes.
- `compose.local.yml` — your copy of it with the placeholders filled in, kept in
  `bushchorus/local/webapp/deploy/`, which git ignores. It is the file pasted into Portainer.
- `make_bundle.py` — builds `build.tar.gz`, the archive Portainer builds the image from.
- `deploy.py` and `deploy.env.example` — the [scripted deploy](#scripted-deploy-for-upgrades) and the template for its settings.
- `walk_site.py` — a link checker for a running app.
