# Reference calls

For each detected species the pipeline saves example recordings of its call, a photo and its
conservation status. The review app plays the reference calls beside the detection clips, so a
reviewer can compare a detection with a recording of the species by ear.

**Nothing here needs setting to try the app.** The full run in the [getting-started guide](getting-started.md)
fetches the reference calls and the photo, and the conservation status once it is set to run
(see [Conservation status](#conservation-status-step10_conservation_statuspy)). With no Xeno-canto API key set, which is how a fresh installation
runs, each species gets **one** reference recording, chosen simply (see
[Where the recordings come from](#where-the-recordings-come-from)). Several clips per species, the ranking, pinning a recording
and the repertoire survey all need a key. The key is the API key of a Xeno-canto account, set
as `XENO_CANTO_API_KEY` (the environment guide's [Settings](environment.md#settings) section says how to set one). Every
Xeno-canto member with a verified email address has a key, shown on their [account page](https://xeno-canto.org/account): see
Xeno-canto's [API documentation](https://xeno-canto.org/explore/api).

## Contents

The rest of this guide:

- [Settings](#settings): the environment variables the fetch steps read.
- [Reference calls from Xeno-canto](#reference-calls-from-xeno-canto-step06_reference_callspy): step 6, where the
  recordings come from, the ranking, your verdicts on them.
- [Frogs](#frogs-step07_vicfrognet_reference_clipspy): step 7, the clips from the VicFrogNET training set.
- [The audio check](#the-audio-check): what a downloaded recording must pass.
- [Replacing a reference clip](#replacing-a-reference-clip): the steps for one clip.
- [Licensing](#licensing): the licences accepted and how a clip is credited.
- [Species photos](#species-photos-step08_species_photospy): step 8.
- [Conservation status](#conservation-status-step10_conservation_statuspy): step 10.
- [The repertoire survey](#how-many-clips-a-species-needs-the-repertoire-survey): how many clips a species needs.
- [File layouts](#file-layouts): the columns of every file the steps write.

`run_all.py` runs the four fetch steps for each detector profile (`birds`, `frogs`,
`birdnet3` or `perch`), step 7 for `frogs` only, and `--no-resources` skips them: see the
pipeline guide's [Stages](pipeline.md#stages) section.

Paths in this guide are relative to the `bushchorus/` folder. The files named here under
`models/perch/` and `local/models/perch/` apply to every detector profile.

Each species has one folder, `local/clips/<profile>/<species>/`, where `<species>` is its
scientific name with `_` for each space (`Genus_species`). The files in it are listed in the
outputs guide's [Clips](outputs.md#clips) section, and their columns under [File layouts](#file-layouts).

To run a step on its own, work from the `bushchorus/` folder with the environment active:

```bash
conda activate bushchorus_env
cd bushchorus
```

Every command below except step 7's takes `--profile`, the detector profile whose species it
works on. Left out, it means `birds`. Step 7 always works on `frogs`.

## Settings

Five environment variables set what the fetch steps search, all unset in a fresh installation:
`XENO_CANTO_API_KEY`, `BUSHCHORUS_XC_COUNTRY`, `BUSHCHORUS_COUNTRY_CODE`,
`BUSHCHORUS_INAT_PLACE_ID` and `BUSHCHORUS_ALA_REGION`. Each is listed with an example, and how
to set one, in the environment guide's [Settings](environment.md#settings) section. What each does to a search is
described with the step that reads it, below.

## Reference calls from Xeno-canto: `step06_reference_calls.py`

The step fetches reference recordings for every species in a detector profile's detection store
(`local/results/<profile>/detections.sqlite`). `run_all.py` runs it. Run it yourself to fetch
again after changing a setting or adding a verdict. This command fetches for the species of the
`birds` detector profile that have no reference clip yet.

```bash
python scripts/step06_reference_calls.py --profile birds
```

A species that already has a reference clip is skipped. `--force` fetches it again and replaces
its clips, and `--species` limits the run to one species. This command fetches one species
again. Replace `<scientific name>` with the species' scientific name, written with a space, as
in the `scientific_name` column of `local/reports/<profile>/reference_sources.csv`. Left in
place, the name matches no species: the run prints `0 species` and fetches nothing.

```bash
python scripts/step06_reference_calls.py --profile birds --species "<scientific name>" --force
```

A `--force` fetch removes every `_REFERENCE_*` file in the species folder once a new clip has
passed the [audio check](#the-audio-check). Other files in the folder stay.

Where the online sources hold a species under another scientific name,
`models/perch/name_aliases.csv` (columns `perch_name,search_name`) gives the name to search
with. Add a row when a species you detect finds no recording under its own name. The list
covers only species reported at the project's own sites (the detectors guide's
[Species names](detectors.md#species-names) section).

### Where the recordings come from

Step 6 tries three sources in order and stops at the first that returns a recording.

1. **The Xeno-canto API v3**, only when `XENO_CANTO_API_KEY` is set. The search covers
   `BUSHCHORUS_XC_COUNTRY` first. The worldwide search runs only when the country search finds
   no recording with audio, and it is the only search when no country is set, so a clip can
   come from anywhere. The step ranks up to 100 recordings and keeps `--clips` of them per
   species (default 3).
2. **Xeno-canto's records on GBIF**, which need no key. This gives one recording, from the
   `BUSHCHORUS_COUNTRY_CODE` country first and then worldwide: a call when there is one,
   otherwise a song.
3. **iNaturalist**, which gives one recording: the sound of the top-voted research-grade
   observation, from the `BUSHCHORUS_INAT_PLACE_ID` place first and then worldwide. Research
   grade confirms the observation's species, often from a photo, so the sound itself can hold
   other species.

The next two sections apply to the first source only.

### How candidates are ranked

The Xeno-canto API v3 candidates are sorted on these terms, the first deciding and each later
one separating only the recordings the earlier ones leave equal.

1. **Recording type.** A call, then a song, then anything else. Xeno-canto's `type` is free
   text. Within calls and within songs, a recording whose type marks it as atypical (words
   such as `unusual`, `atypical`, `aberrant`, `strange`, `odd`, `imitation` or `mimic`) ranks
   below the others.
2. **Quality grade**, A first. An ungraded recording ranks last.
3. **Background species.** Fewer species listed in the recording's `also` field rank first.
4. **Playback.** A recording whose recordist declared playback ranks last. A blank
   `playback-used` field ranks with a declared no.
5. **Country.** A recording from the country search ranks before one from the worldwide
   search.
6. **Distance from your sites**, in the four bands below.
7. **Length.** The shorter recording ranks first.

The distance is from the recording's coordinates to the nearest deployment position, taken
from every detector profile's detection store.

| Band | Distance to the nearest site |
|------|------------------------------|
| 0 | under 150 km |
| 1 | 150 km to under 500 km |
| 2 | 500 km to under 1,500 km |
| 3 | 1,500 km or more |

A recording with missing or unreadable coordinates takes band 2. When no store holds a
position, every recording takes the same band and the term has no effect.

Every species has one set of reference clips, whichever site its detections come from. Sites
in different countries, or in regions where a species calls differently, are better served by
a separate installation per region, each with its own recordings, stores and country setting.

### How the clips are chosen

The clips are picked from the ranked list so that they differ in call type and recordist.
Each recording's `type` is sorted into categories by keyword (alarm, begging, contact, flight,
duet, mimicry, mechanical, subsong, dawn song, song, call). Recordings whose type is blank or
matches no keyword share one category. Three passes run down the list in rank order:

1. a recording with a category not yet used and a recordist not yet used;
2. a recording with a category not yet used or a recordist not yet used;
3. any recording.

The passes stop when `--clips` recordings are chosen. A species has fewer when Xeno-canto has
fewer recordings of it, or when a download or the audio check fails.

### Auditioning candidates

The ranking reads a recording's description. It does not measure whether the species can be
made out in it. `--audition N` adds that check: step 6 downloads N times `--clips` candidates,
scores each with a detector and prefers the ones that reach a set score. It costs N times the
downloads. Use it for a species whose reference clips are poor. It is of use only with the
key, because without it there is one candidate.

This command fetches one species again and auditions nine candidates for its three clips.

```bash
python scripts/step06_reference_calls.py --profile birds --species "<scientific name>" --force --audition 3
```

The detector is chosen by the species' class in `local/models/perch/species_class.csv`: BirdNET
2.4 for a bird, VicFrogNET for a frog, Perch for a mammal or `other` (which needs the Perch
packages installed). A species with no class there is scored by BirdNET 2.4 and VicFrogNET
together. BirdNET 3.0 is not used for this. A candidate's score is the detector's highest score
for the species in any window of the whole recording. A candidate passes at 0.5 or above, or at
0.999 when Perch is the detector. A candidate the detector could not score, such as a recording
shorter than Perch's 5 s window, scores 0.

When enough candidates pass, the clips are chosen from those, by the same three passes.
Otherwise every passing candidate is taken and the remaining places go to the others.

### Species another detector profile already covers

A species page plays the reference clips of one detector profile: the first in this order that
has detections of the species in view.

1. `birds` for a bird, or `frogs` for a frog
2. `perch`
3. `birdnet3`

So when an earlier detector profile has clips of a species, a later one's clips of it are
played in two places only: on a species page where no earlier detector has detections in view,
and in the reference popup opened from the later detector's own detection. `run_all.py` fetches
them anyway. To leave them out, run the fetch yourself with `--skip-covered`, for `perch` or
`birdnet3`.

```bash
python scripts/step06_reference_calls.py --profile birdnet3 --skip-covered
```

### Reviewer verdicts

In this guide a **verdict** is a `keep` or `reject` you give a reference recording. It is a
row in a file you edit, and it is separate from the verdicts reviewers give detections
in the review app. A **pin** is a `keep` row.

The file is `local/models/perch/reference_rejects.csv`. It holds the `keep` rows as well as the
`reject` rows. Downloads the audio check refuses go to the `local/reference-rejects/` folder.
A fresh installation has no such file, and step 6 reads a missing
file as empty. Create it with this header row, then add one row per recording:

```text
scientific_name,source,id,verdict,reviewer,date,reason,clip_file,source_length_s
Genus species,XC,123456,reject,alex,2026-01-31,mostly traffic noise,,
Genus species,XC,234567,keep,alex,2026-01-31,clear typical call,_REFERENCE_Genus_species_XC234567_2.mp3,
```

The columns are:

| Column | What to put in it |
|--------|-------------------|
| `scientific_name` | The species, written with a space. |
| `source`, `id` | The recording. Read them from the clip's file name: `_REFERENCE_Genus_species_XC234567_2.mp3` is `XC` and `234567`, and an iNaturalist clip (`…_iNat345678_1.mp3`) is `iNat` and `345678`. In the review app the reference panel's numbered buttons play the clips in file-name order, and the credit beside the clip names the catalogue number. |
| `verdict` | `reject` or `keep`. |
| `reviewer`, `date`, `reason` | Your record of the decision, in any form. Step 6 does not read them. |
| `clip_file` | For a `keep`, the file name of the clip you listened to. Blank for a `reject`. |
| `source_length_s` | Leave blank. |

**What a `reject` does.** At the next fetch of any species, step 6 passes over that recording,
from all three sources. It does not remove a clip already in a folder. To remove the clip,
fetch the species again with the `--force` command above, which chooses a whole new set, or
follow [Replacing a reference clip](#replacing-a-reference-clip) to change that one clip.

**What a `keep` does.** When the species is fetched again from the Xeno-canto API v3, the
pinned recording takes a place before the rest are chosen. It counts towards the spread of
call types and recordists, and it keeps its place in an audition whatever it scores, provided
its download succeeds. A species keeps at most `--clips` pins, the first ones in file order.

Only a Xeno-canto recording can be pinned, and only when `XENO_CANTO_API_KEY` is set. A `keep`
row for an iNaturalist recording has no effect, and without the key no `keep` row has any.
When a pinned recording is absent from Xeno-canto's results, step 6 says so and the `--force`
fetch removes the clip with the others. A recording with both verdicts is rejected.

To reverse a verdict, change the `verdict` value and keep the row, so its reason and date stay
on record.

**Checking the pins.** A verdict names a recording by `source` and `id` alone, so `clip_file`
records which clip you heard. This command compares every row with the clips on disk, in
every detector profile's folder, and fetches nothing. Run it after editing the file.

```bash
python scripts/step06_reference_calls.py --check-verdicts
```

It prints one line per row and a count of each status:

```text
  ? unknown   XC123456   reject Genus species                    no record of what was heard
  ✓ ok        XC234567   keep   Genus species                    unchanged
```

The statuses, and what each does to a `keep` row:

| Status | Meaning | Effect on a `keep` |
|--------|---------|--------------------|
| `ok` | The clip named in `clip_file` is in the species folder. | Pins. |
| `missing` | The clip named in `clip_file` is not in the species folder. | Does not pin. |
| `unknown` | `clip_file` and `source_length_s` are both blank. | Pins, with a warning on every run. |
| `mismatch` | `source_length_s` is filled in and differs from the same column of the clip's credits row. | Does not pin. |

A `reject` applies whatever its status, so `unknown` is the expected status of a `reject` row.

A `--force` fetch numbers the clips again, so it can rename a pinned clip (`…_2.mp3` to
`…_1.mp3`). Run `--check-verdicts` after a `--force` fetch and correct `clip_file` in any row
that reads `missing`, or the pin is not applied at the following fetch.

A reviewer can also report a doubtful reference clip from the app (see [Report a reference clip](review-app-user.md#report-a-reference-clip)
in the review app user guide). A report does not change `reference_rejects.csv`. You add the
row yourself.

![The reference-call panel while the page is scrolled down to the clips: it stays at the top of the window, with the play button, the five numbered call buttons, the recordist's credit, the Xeno-canto id and licence, the src link and the report link.](images/review-app/06-reference-panel.png)

## Frogs: `step07_vicfrognet_reference_clips.py`

For the sixteen VicFrogNET species the reference calls come from the model's own training set,
`Training_data_with_700noise.zip` in the model's [Zenodo record](https://doi.org/10.5281/zenodo.17773400) (CC-BY-4.0). Unzip it to
`models/vicfrognet/training_data/`.

`run_all.py` runs the step on every `frogs` run when that folder exists. Run it yourself after
adding the training data to an installation that has already run. This command installs clips
for the species the `frogs` detector profile has detected.

```bash
python scripts/step07_vicfrognet_reference_clips.py
```

The step copies three clips per detected species: the first three by file name in the species'
training folder. `--top` changes the number, and `--all-species` installs all sixteen species,
detected or not. It matches training folders to species by common name, because some VicFrogNET
scientific labels join two species ("Litoria ewingii or verreauxii"). Folders of noise clips
are left out. Each clip goes through the same [audio check](#the-audio-check) as step 6.

**Step 7 replaces a species' reference clips on every run.** For each species that has training
clips it removes every `_REFERENCE_*` file in the species folder once a new clip has passed the
audio check. A clip you added yourself goes too, and `reference_rejects.csv` has no effect on
step 7. While the training data is installed, a training-set clip cannot be rejected or
replaced. The reinstall stops when you run with `--no-resources` or move
`models/vicfrognet/training_data/` away; after the move, step 6 handles frogs as it does birds.

Step 6 then runs for the `frogs` detector profile and fetches only the species that still have
no reference. Without the training data, step 6 fetches every frog's reference calls online.

## The audio check

Step 6 and step 7 check every clip before it enters a species folder
(`scripts/audio_validate.py`). The check measures with `ffmpeg` and `ffprobe`.

- **The file is renamed to match its content.** A WAV, FLAC, Ogg, MPEG-4 or MP3 file saved
  under another extension takes the extension its first bytes identify.
- **The peak level is measured** with ffmpeg's `volumedetect` filter.
- **A silent recording is refused.** A peak under −50 dB moves the file to
  `local/reference-rejects/<profile>/` and it gets no credit row.
- **A distorted recording is accepted and flagged.** A peak of −0.1 dB or above, where the
  loudest samples are cut off, is reported in the run's output so that someone listens to it.
- **A recording that cannot be measured is accepted**, with the reason in the log. This is
  every recording when `ffmpeg` is not installed.

The check never changes a clip's audio. Every result, a refusal included, is a row in
`local/reports/<profile>/reference_audio_checks.csv`.

## Replacing a reference clip

A `--force` fetch chooses a species' whole set again. To change one clip and leave the others
as they are, edit the species folder directly. These steps are for a species fetched by
step 6. They do not work for a frog installed by step 7, which reinstalls its clips on every
`frogs` run (see [Frogs](#frogs-step07_vicfrognet_reference_clipspy)).

1. **Record the rejection.** Add a `reject` row for the recording to
   `local/models/perch/reference_rejects.csv`, with a specific reason, so that a later fetch
   does not choose it again. Leave this step out when the recording is acceptable and you only
   prefer another.
2. **Take the clip out.** Move the file out of the species folder, to somewhere outside
   `local/clips/`. Delete its row from `_REFERENCE_credits.csv`. The other clips keep their
   names.
3. **Choose the replacement by ear.** For a Xeno-canto recording, read the recordist's remarks
   on its page first: they can name other species in the recording.
4. **Install it.** Save the recording, unchanged, in the species folder as
   `_REFERENCE_<species>_XC<id>_<n>.<ext>`, with an `<n>` no other clip uses and the extension
   of the file's real format. Do not trim it or change its level. For a recording from
   somewhere else, put any short name of letters and digits in place of `XC<id>`
   (`_REFERENCE_Genus_species_own1_4.wav`). The app plays every `_REFERENCE_*` file in the
   folder whose extension is `.mp3`, `.wav`, `.m4a`, `.ogg` or `.flac`; a name that keeps
   `.<ext>` is not played.
5. **Credit it.** Append a row to `_REFERENCE_credits.csv`, in the column order given under
   [File layouts](#file-layouts). `attribution` ends with the same licence text as the `license` column, and
   `record` is the recording's web page. Leave the last three columns empty.

   ```text
   _REFERENCE_Genus_species_XC234567_4.mp3,"A. Recordist (Xeno-canto XC234567), https://creativecommons.org/licenses/by-nc-sa/4.0/",https://creativecommons.org/licenses/by-nc-sa/4.0/,https://xeno-canto.org/234567,XC,,,
   ```

6. **Update the species' summary.** In `_REFERENCE_source.txt`, set `Clips:` to the new
   count. The other lines describe the species' first clip. If that is the clip you took out,
   rewrite them for a clip still in the folder, and make the same change to the species' row
   in `local/reports/<profile>/reference_sources.csv` (`source`, `type`, `region`, `record`,
   `license`, `attribution`, `file`, `n_clips`).

   ```text
   Species: Common Name (Genus species)
   Source: XC
   Type: call
   Region: Australia
   Record: https://xeno-canto.org/234567
   Licence: https://creativecommons.org/licenses/by-nc-sa/4.0/
   Attribution: A. Recordist (Xeno-canto XC234567), https://creativecommons.org/licenses/by-nc-sa/4.0/
   Clips: 3
   ```

7. **Pin it**, for a Xeno-canto recording. Add a `keep` row with `clip_file` set to the new
   file's name, as in the example under [Reviewer verdicts](#reviewer-verdicts). With the key set, a `--force` fetch
   then takes it again.
8. **Check the verdicts.** The new `keep` row should read `ok`.

   ```bash
   python scripts/step06_reference_calls.py --check-verdicts
   ```

A recording that is not from Xeno-canto cannot be pinned, so a `--force` fetch of the species
removes it. An ordinary run leaves it alone, because the species has a reference.

The review app reads the folder each time a page loads, so reload the species page to hear the
new clip. No restart is needed. Where the app runs from a copy of the `local/clips/` folder on
another machine, copy the change there too. Step 3 of the [review app NAS guide](review-app-synology-nas-deploy.md#3-copy-the-data-to-the-nas) copies
the whole `local/clips/` tree and the report tables to a NAS.

## Licensing

Reference recordings belong to their recordists. Step 6 applies no licence filter: it saves
the recording its ranking chooses, whatever the licence, and records the licence in the
clip's credit row. Xeno-canto recordings carry Creative Commons licences. An iNaturalist
sound can have a blank `license`, which means no licence is stated for it.

The licence name says what its conditions are:

- **BY** (attribution): credit the recordist.
- **NC** (non-commercial): no commercial use.
- **SA** (share-alike): share an adapted version under the same licence.
- **ND** (no-derivatives): share the recording only whole and unchanged. Do not edit or trim
  it. The review app marks an ND licence in the credit line.

The pipeline saves and plays every reference whole and unchanged, and the review app shows each
clip's recordist, licence and source link beside it. `_REFERENCE_credits.csv` in the species
folder holds the attribution to reproduce if you share a clip. Before you share one, read the
licence text linked in its credit row. The services' own terms are listed in the
[third-party notices](../THIRD-PARTY-NOTICES.md).

A fresh copy of the project holds no audio and no photos.

## Species photos: `step08_species_photos.py`

The step saves one photo per detected species for its page in the review app. `run_all.py`
runs it. This command fetches a photo for each species of the `birds` detector profile that
has none.

```bash
python scripts/step08_species_photos.py --profile birds
```

It tries these sources in order and takes the first photo with an accepted licence:

1. the page image of the species' English Wikipedia article;
2. a photo from the top-voted research-grade iNaturalist observations, from the
   `BUSHCHORUS_INAT_PLACE_ID` place first and then worldwide;
3. a Wikimedia Commons file search, JPEG or PNG images only;
4. the species' default photo on iNaturalist.

When none of those finds one, it searches iNaturalist observations by the common name. A
scientific label that joins two species is split, and each name is tried in turn.

The accepted licences are CC0, CC BY and CC BY-SA. Non-commercial and no-derivatives licences,
the GFDL and public-domain marks are refused.

The photo's credit goes to `_PHOTO_source.txt` and to
`local/reports/<profile>/photo_sources.csv`. A species folder that already has a `_PHOTO_*`
file is skipped, so a photo you put there yourself stays. `--force` fetches again and replaces
it.

## Conservation status: `step10_conservation_status.py`

The step looks up each detected species in the Atlas of Living Australia for the status badge
on its page. It runs only when `BUSHCHORUS_COUNTRY_CODE` is `AU` or `BUSHCHORUS_ALA_REGION` is
set, and otherwise prints that it was skipped. `run_all.py` runs it. This command looks up the
species of the `birds` detector profile that have no status yet.

```bash
python scripts/step10_conservation_status.py --profile birds
```

It reads the national list (EPBC Act) and, when `BUSHCHORUS_ALA_REGION` is set, that state or
territory's list. The badge shows the state or territory status when there is one, and the
national status otherwise. A species on neither list is shown as "Not listed", and a species
with no row in the file has no badge.

The result is `local/reports/<profile>/conservation_status.csv`, which is also the cache: a run
looks up only the species that have no row. `--refresh` looks up every species again, and
`--species "<scientific name>"` one of them. `run_all.py --refresh` passes `--refresh` on.
A species already in the file keeps the lists it was looked up against, so run once with
`--refresh` after setting or changing `BUSHCHORUS_ALA_REGION`.

Step 6 and step 10 also fill in common names. For a species the detection store holds under
its scientific name alone, each writes the common name its source gives to
`local/models/perch/species_common.csv`.

## How many clips a species needs: the repertoire survey

`--clips` sets one number for every species. `scripts/xc_repertoire_survey.py` shows which
species have recordings spread over many call types, as a guide to where more clips would
help. It needs `XENO_CANTO_API_KEY`. Run it after step 6 has fetched for the same detector
profile.

```bash
python scripts/xc_repertoire_survey.py --profile birds
```

For each species in `reference_sources.csv` it reads the `type` field of up to 300 Xeno-canto
recordings, from the `BUSHCHORUS_XC_COUNTRY` search when that finds at least ten and otherwise
from the worldwide search. It sorts each type into the categories step 6 uses and writes
`local/reports/<profile>/xc_repertoire.csv`, broadest first. The raw responses are stored in
`local/reports/<profile>/xc-raw/` and read again on later runs unless `--refresh` is given.

The columns of `xc_repertoire.csv`:

| Column | Meaning |
|--------|---------|
| `n_recordings`, `n_total` | Recordings read, and the number the search matched |
| `entropy_bits` | Shannon entropy of the recordings over the categories. Higher is broader. |
| `n_categories`, `n_specific` | Categories found, and how many are other than plain call and song |
| `n_raw_types` | Distinct `type` texts as the recordists wrote them |
| `modal_share` | The share of the most common category |
| `sufficient` | `yes` with 20 or more recordings. `no` means the species was not measured. `error` means the search failed, with the reason in the `error` column. |

The result is a guide to which species to look at first. It is not a measure of repertoire:

- Entropy counts spread across categories. A species with many song types still has one
  `song` category, and `n_raw_types` is the column that shows that variety.
- `type` is free text written by each recordist.
- Both figures rise with the number of recordings, so compare species with similar
  `n_recordings`.

To give one species more clips, fetch it again with a larger number. This needs the key:
without it the fetch returns one clip. A pinned clip can be renamed by the fetch (see
[Reviewer verdicts](#reviewer-verdicts)).

```bash
python scripts/step06_reference_calls.py --profile birds --species "<scientific name>" --clips 5 --force
```

## File layouts

This section is reference: the columns of the files the fetch steps write.

**`_REFERENCE_credits.csv`**, one row per clip in a species folder. The review app shows each
clip's credit from the row whose `file` is the clip's name. A clip with no row is shown as
"credit unavailable". For a folder with no credits file, the species page shows the species'
one credit from `reference_sources.csv`, and the reference popup shows none. The fetch steps
leave the last three columns empty, and so should a row you add yourself. The review app reads
all three and shows them only when `trimmed` is `yes`, `true` or `1`, and `--check-verdicts`
reads `source_length_s`.

```text
file,attribution,license,record,source,trimmed,trim_start_s,source_length_s
```

`source` is `XC`, `iNat` or `VicFrogNET-train`.

**`local/reports/<profile>/reference_sources.csv`**, one row per species, describing its first
clip. Step 6 and step 7 write the same file. A run replaces the rows of the species it fetched
and leaves every other row.

```text
common_name,scientific_name,source,type,region,record,license,attribution,file,n_clips
```

**`local/reports/<profile>/reference_audio_checks.csv`**, one row per clip the audio check
measured. `verdict` here is the check's result (`ok`, `silent`, `clipped` or `unmeasured`),
and `rule` is the test that gave it.

```text
checked_at,profile,scientific_name,source,clip_id,file,renamed_from,codec,duration_s,mean_db,peak_db,verdict,rule,accepted,flagged,note
```

**`local/reports/<profile>/photo_sources.csv`**, one row per species.

```text
common_name,scientific_name,source,license,author,page_url,file
```

**`local/reports/<profile>/conservation_status.csv`**, one row per species.

```text
common_name,scientific_name,epbc,region,region_status,source_url
```

**`local/reports/<profile>/reference-raw/`** holds every search response step 6 receives,
written before it is read, one file per request: `<Genus_species>__<tag>.json`, under the name
sent in the request (after `name_aliases.csv` is applied). A file is overwritten when the same
request is made again.

The tag names the request:

| Tag | Request |
|-----|---------|
| `xc-v3-<country>`, `xc-v3-global` | Xeno-canto API v3: the `BUSHCHORUS_XC_COUNTRY` search (`xc-v3-australia`), then worldwide |
| `gbif-match` | GBIF species match |
| `gbif-occurrence-<code>`, `gbif-occurrence-global` | GBIF occurrence search: the country code in lower case (`gbif-occurrence-au`), then worldwide |
| `inat-taxa` | iNaturalist taxon lookup |
| `inat-observations-place<id>`, `inat-observations-global` | iNaturalist observation search: the place, then worldwide |

Each file adds `_url` and `_fetched_at` (UTC) to the response, and `_query` for a Xeno-canto
search. The API key in `_url` is replaced by `<redacted>`. A request that fails writes a file
holding the error in place of a response.

**`local/reports/<profile>/audition_scores.csv`**, appended by `--audition`, one row per
candidate per detector. Its columns:

| Column | Meaning |
|--------|---------|
| `fetched_at` | When the audition ran, UTC |
| `profile`, `scientific_name` | The run's detector profile and the store's name for the species |
| `search_name` | The name sent to the source, which matches the raw response file |
| `source`, `id` | The candidate |
| `rank` | Its position in the ranked list given to the audition, from 1 |
| `detector` | `BirdNET` (BirdNET 2.4), `Perch`, or the frog model's file name without its extension |
| `score` | That detector's highest score for the species in the recording |
| `floor` | The pass score in force, `0.5` or `0.999` |
| `heard` | `yes` when the candidate's highest score from any detector reached the pass score |
| `pinned` | `yes` when a `keep` row names the candidate |
| `chosen` | `yes` when the audition took the candidate |
| `download` | `ok`, or why the candidate was never scored |

A candidate that failed to download has one row with `detector` and `score` blank. A score of
0 covers both a recording in which the detector found nothing and one it could not score.
