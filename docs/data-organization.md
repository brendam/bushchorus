# Data organisation

How to lay out your recordings and describe your sites so Bush Chorus can analyse them and give
each detection the right local time.

## Folder layout

A **site** is a property or reserve. A **location** is one place within it where a recorder
sits, and the name of that place's folder. A **deployment** is a location's folder together
with its entry in the [local settings file](#the-local-settings-file). It holds the recordings from every visit to that
place, and its id is `<site>/<location>`.

```text
<project folder>/
├── bushchorus/                    the code
└── data/
    └── <site>/
        └── <location>/            one deployment
            ├── 20240912_024737.WAV
            ├── 20240912_024937.WAV
            ├── CONFIG.TXT         optional
            └── DEPLOYMENT.txt     optional
```

- **`data/`** sits beside the `bushchorus/` folder. To keep the recordings somewhere else, set
  `BUSHCHORUS_DATA_ROOT` to the folder that holds the `<site>/` folders. The environment
  guide's [Settings](environment.md#settings) section shows how to set it.
- **The WAV files** go directly in the location folder, with the extension `.wav` in either
  case, so move any out of subfolders on the card. The detectors and the inventory
  (`bushchorus/local/reports/inventory.csv`, the list of recordings that `step01_inventory.py`
  writes) do not read subfolders.
- **Repeat visits** to the same location go in the same folder. The visits can differ in the
  UTC offset the recorder was set to (see [Timezones](#timezones)).
- **`CONFIG.TXT`** is the file an AudioMoth writes to its SD card to record how it was
  configured. Copy it across with the recordings. The inventory takes one sample rate and one
  gain for the whole folder from it, so a later visit's `CONFIG.TXT` replaces the earlier
  one's settings for every file. Without it the sample rate is read from a WAV and the gain is
  left blank.
- **`DEPLOYMENT.txt`** gives the deployment's position (its latitude and longitude) when the
  recordings do not carry one. See [Recordings with no position](audiomoth-position-setting.md#recordings-with-no-position-add-a-deploymenttxt) in the AudioMoth position
  setting guide.

The detectors analyse a folder only when the local settings file has a deployment for it. See
[The local settings file](#the-local-settings-file) below.

## File names

The start time of a recording is read from its file name. Two shapes are recognised. The date
must start the name, and anything after the matched part is ignored.

| Shape | Example | Written by |
|-------|---------|------------|
| `YYYYMMDD_HHMMSS` | `20240912_024737.WAV` | an AudioMoth |
| `YYYY-MM-DD-HHMM` | `2025-03-14-1050-magpie.wav` | you, for a recording from another device |

Either shape works for a recording from any device. A file whose name matches neither shape is
still analysed. The inventory marks it `False` in its `parsed_ok` column, and its detections
have no date or time.

## Timezones

Every time the pipeline stores is local time at the deployment. Two things turn a file name
into that time: the UTC offset the file name was written in, and the deployment's timezone.

**The UTC offset of the file name.** An AudioMoth names its files in the UTC offset it was
configured with, so the names are not reliably local time. It records that offset in a comment
in each WAV's header:

```text
Recorded at 02:47:37 12/09/2024 (UTC) by AudioMoth ...
Recorded at 06:00:00 15/06/2024 (UTC+10) by AudioMoth ...
```

The pipeline reads the offset from each file's own comment, so one folder can hold visits
configured with different offsets. A file with no readable comment takes the offset of the
first WAV in its folder, or UTC when that file has none, and the run prints a warning that
names it. So does a WAV that a cloud-sync program lists but has not downloaded.

In a deployment whose `source` key in the local settings file is `wildlife-camera` or
`ad-hoc`, the file names are taken as local time already and are not shifted (details in the
[multi-source audio guide](multi-source-audio.md)).

**The deployment's timezone.** It is the first of these that is set:

1. the `Timezone` line of the folder's `DEPLOYMENT.txt`. The line is read only when the
   deployment's position is taken from that file, so it is ignored when the recordings carry a
   position
2. the deployment's `tz` in the local settings file
3. the zone at the deployment's position, looked up with the `timezonefinder` package. A
   deployment with no position uses its rough position (see [Positions](#positions) below)
4. the setting `BUSHCHORUS_LOCAL_TZ` (see the environment guide's [Settings](environment.md#settings) section)
5. UTC

Daylight saving follows from the zone. `step01_inventory.py` and `step03_aggregate.py` print a
line for each deployment whose zone came from the last two.

## File length and analysis windows

A recording can be any length. Each detector cuts every file into windows of a fixed length (3
seconds for both BirdNET models and VicFrogNET, 5 seconds for Perch) and reports detections per
window. The [detectors guide](detectors.md) describes the windows, and the [counting units guide](counting-units.md) explains why a
count of windows is not a count of calls.

## The local settings file

The local settings file is `bushchorus/local/deployments.local.toml`. It lists your sites and
deployments. To create it, copy `bushchorus/deployments.example.toml` to that name, delete the
example site and deployment from the copy, and add your own. Until the file exists the
pipeline reads the example file.

```toml
[towns]
"my-site" = [-36.76, 144.28]

[[deployment]]
site = "my-site"
location = "dam"

[[deployment]]
site = "my-site"
location = "verandah"
path = "phone-clips/verandah"
source = "ad-hoc"
tz = "Australia/Melbourne"
skip = false
notes = "phone recordings"

[[deployment]]
site = "my-site"
location = "gully"
lat = -36.7612
lon = 144.2835
coords_placeholder = false
```

Each `[[deployment]]` table is one deployment. Most need only `site` and `location`, as the
first one above. A key in a `[[deployment]]` that is not in this table stops every script that
reads the file, and the review app, with an error.

| Key | What it does | Default |
|-----|--------------|---------|
| `site` | The site's name, the first part of the deployment id. | required |
| `location` | The location's name, the second part of the deployment id. | required |
| `path` | The folder that holds the recordings, relative to `data/`, when it is not `<site>/<location>`. Write it with `/` on Windows too. | `<site>/<location>` |
| `source` | What made the recordings: `audiomoth`, `wildlife-camera` or `ad-hoc`. See the [multi-source audio guide](multi-source-audio.md). | `audiomoth` |
| `tz` | An IANA timezone name, such as `Australia/Melbourne`. Needed only when the zone looked up from the position is not the one you want. | none |
| `skip` | `true` leaves the deployment out of the detector runs. The inventory still lists it. | `false` |
| `frog_skip` | `true` leaves the deployment out of the `frogs` detector runs only; the other detectors still run on it. | `false` |
| `lat`, `lon`, `coords_placeholder` | A position for this deployment. See [Positions](#positions). | none; `coords_placeholder` is `true` |
| `notes` | Free text for your own use. No script reads it. | empty |

**Names.** Nothing checks `site` and `location`. They become folder names and parts of the
review app's web addresses, so keep to lowercase letters, digits and hyphens.

**Skipping or removing a deployment does not remove its results.** `step03_aggregate.py` builds
the results from every raw result file under
`bushchorus/local/results/<detector>/raw/<site>/<location>/`, where `<detector>` is `birds`,
`frogs`, `birdnet3` or `perch`. A deployment analysed earlier stays in the results until that
folder is deleted. A deployment whose entry is removed loses its position and offsets, so its
times are then read as UTC in the `BUSHCHORUS_LOCAL_TZ` zone: to stop analysing a deployment,
set `skip = true` instead of deleting its entry.

### Positions

Your files can hold three positions:

- **`[towns]`** in the local settings file gives a site a rough position, as
  `[latitude, longitude]`. It is optional. It stands in for a deployment that has no position
  of its own, where a rough one is enough: the deployment's timezone, dawn and dusk in the
  review app, and the species-list builds run with `--from-deployments`.
- **`lat`, `lon` and `coords_placeholder = false`** on a deployment give that deployment's
  exact position: see the [AudioMoth position setting guide](audiomoth-position-setting.md#where-a-deployments-position-comes-from). Without
  `coords_placeholder = false`, `lat` and `lon` only replace the site's `[towns]` position for
  that deployment's timezone and its dawn and dusk in the review app. The species-list builds
  run with `--from-deployments` still use the `[towns]` position.
- **`[location]`** in the site profile is the centre of the search for species near the site,
  so a rough position is enough. It is separate from the other two and need not equal either.

A deployment's position normally comes from its recordings or from a `DEPLOYMENT.txt` in its
folder. The same section of the AudioMoth position setting guide gives the order, and what
happens when a position is missing.

## Site profile

A site profile is a file named after the site, `bushchorus/local/profiles/<site>.toml`. It is
optional, and it is not a detector profile (`birds`, `frogs`, `birdnet3` or `perch`). The
species list that limits Perch is built from it, and it is where you exclude species from every
detector's results at the site.

To make one, copy `bushchorus/profiles/example-site.toml` to
`bushchorus/local/profiles/<site>.toml`, using the `site` name from the local settings file,
and change `[location]` to your site's position.

```toml
[location]
lat = -36.76
lon = 144.28
radius_km = 25

[sources]
enabled = ["ala", "birdnet", "vicfrognet", "curated"]

[params]
inat_min_count = 2
sf_thresh = 0.01
iconic_taxa = ["Aves", "Amphibia", "Mammalia", "Reptilia"]
curated = "models/perch/au_feral_canids.txt"
name_aliases = "profiles/name_aliases.txt"

[exclude]
species = []
```

### The species list for Perch

Perch knows species from all over the world, so it is held to a list of the species recorded
near your site, built from the sources selected in the site profile's `[sources]`, such as the
Atlas of Living Australia and iNaturalist. Building the list needs the Perch packages, which
the getting-started guide installs in [Add the Perch detector](getting-started.md#7-add-the-perch-detector), and an internet connection.

From the project folder, activate the environment and go into `bushchorus/`:

```bash
conda activate bushchorus_env
cd bushchorus
```

This command builds the list from the site profile. `<site>` is the site profile's file name
without `.toml`.

```bash
python scripts/perch_build_allowlist.py --site-profile <site>
```

It writes `local/models/perch/allowlist.txt`, the species Perch may report. Only names that
Perch has a class for go on the list. The names from each source that match no Perch class are
written to `local/models/perch/unmatched_names.txt`.

There is one list for the whole installation, so building it for a second site replaces the
first. With more than one site, add `--from-deployments`. The search then runs around the
position of every deployment not marked `skip`, and the list holds the species from all of
them, using the search distance, sources and settings of the site profile you name.

```bash
python scripts/perch_build_allowlist.py --from-deployments --site-profile <site>
```

The scripts reference lists the [other options of `perch_build_allowlist.py`](scripts-reference.md#perch_build_allowlistpy).

`radius_km` is the search distance from `[location]`.

**`[sources]`** names the sources to search in `enabled`:

| Source | What it adds |
|--------|--------------|
| `ala` | Species with records in the Atlas of Living Australia within the search distance. |
| `inat` | Species with research-grade iNaturalist observations within the search distance. |
| `birdnet` | The birds BirdNET's range filter expects at the position over the whole year. |
| `vicfrognet` | The frogs VicFrogNET knows, read from the labels file of the downloaded frog model. |
| `curated` | The names in the `curated` file. |

Outside Australia, enable only `inat` and `birdnet`, because the others are Australian.

**`[params]`** holds the sources' settings:

| Key | What it does | Default |
|-----|--------------|---------|
| `inat_min_count` | The fewest records a species needs within `radius_km` to go on the list. Despite its name it applies to `ala` as well as `inat`. | `2` |
| `sf_thresh` | The occurrence threshold passed to BirdNET for its range list. | `0.01` |
| `iconic_taxa` | The classes of animal searched for in `ala` and `inat`. | the four shown |
| `curated` | A file of scientific names, one a line, added to the list. The file supplied holds the dog, fox, cat, rabbit, hare, farm animals and deer, which suits any Australian site. | the file shown |
| `name_aliases` | A file that maps a source's name for a species to the name Perch uses, one tab-separated pair a line. | the file shown |

A file path is looked up first under `bushchorus/local/`, then under `bushchorus/`.

`build_species_class.py`, which sorts species into the review app's class tabs, also searches
around the site profile's `[location]`. See its [entry in the scripts reference](scripts-reference.md#build_species_classpy).

### Excluding species at a site

A scientific name listed in `species` under `[exclude]` is dropped from the results of every
detector, for the deployments whose `site` is the site profile's file name.

```toml
[exclude]
species = ["Menura novaehollandiae"]
```

The change takes effect when the results are rebuilt. With the environment active and from the
`bushchorus/` folder, run this once for each detector you use, with `birds`, `frogs`,
`birdnet3` or `perch` in place of `<detector>`:

```bash
python scripts/step03_aggregate.py --profile <detector>
```

The raw detections are kept, so deleting the name and running the command again restores them.
Verdicts already given on an excluded species stay in the verdict database but match no
detection until then; `step11_reconcile_reviews.py` lists them with the exclusions in force.
