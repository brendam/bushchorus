# AudioMoth position setting

The pipeline needs a position (a latitude and longitude) for every deployment. The position
gives the deployment its timezone, so detection times are local; gives BirdNET the place, to
leave out species that do not occur there (BirdNET 2.4 is also given the week at the middle of
the recording dates); and, when the Perch species list and the class table are built with
`--from-deployments`, centres their search on it. This guide is for two readers:

- **You have recordings and the pipeline says a deployment has no position.** Go to
  [When a position is missing](#when-a-position-is-missing): `run_all.py` asks for the position and writes it to a
  file for you. [Recordings with no position](#recordings-with-no-position-add-a-deploymenttxt) is the file to write when it cannot ask.
- **You are about to put an AudioMoth out.** Go to [Setting the position on the AudioMoth](#setting-the-position-on-the-audiomoth), so
  the recordings carry their position from the start.

In this guide "position" means the coordinates. A "location" is the place a recorder sits,
named by its folder `data/<site>/<location>/`, and a "deployment" is that folder with its entry
in the local settings file, holding every visit's recordings.

## Contents

- [Where a deployment's position comes from](#where-a-deployments-position-comes-from): the
  three sources, in order.
- [When a position is missing](#when-a-position-is-missing): the prompt, and the run that
  cannot ask.
- [Recordings with no position: add a `DEPLOYMENT.txt`](#recordings-with-no-position-add-a-deploymenttxt): the file and its
  lines.
- [Keeping the precise fix out of the repository](#keeping-the-precise-fix-out-of-the-repository): coarse coordinates in
  the shared file, exact ones in a private one.
- [Check every deployment has a position](#check-every-deployment-has-a-position): the
  inventory's position source.
- [Setting the position on the AudioMoth](#setting-the-position-on-the-audiomoth): firmware,
  two settings, the chime.
- [Check a recording has a position](#check-a-recording-has-a-position): one command.
- [Field checklist](#field-checklist).
- [A folder with more than one position](#a-folder-with-more-than-one-position): which one the
  pipeline uses.

## Where a deployment's position comes from

Every deployment has a position before it is analysed. Give it in one of these ways. The
pipeline uses the first it finds, in this order:

1. **In the recordings.** Set the position on the AudioMoth from a phone when you put it out.
   The AudioMoth then writes it into every WAV. See [Setting the position on the AudioMoth](#setting-the-position-on-the-audiomoth).
2. **In a `DEPLOYMENT.txt` file in the deployment's folder.** Use this for recordings that do
   not carry a position: an AudioMoth put out without one, a phone clip, or camera audio. See
   [Recordings with no position](#recordings-with-no-position-add-a-deploymenttxt).
3. **In the local settings file**, `bushchorus/local/deployments.local.toml`, on the
   deployment's own entry:

   ```toml
   [[deployment]]
   site = "my-site"
   location = "dam"
   lat = -36.76
   lon = 144.28
   coords_placeholder = false
   ```

   `coords_placeholder = false` says that `lat` and `lon` are the deployment's real position.
   Give the three keys together: `coords_placeholder = false` on its own makes the site's
   `[towns]` position, a rough town-centre fallback, count as this deployment's position (the
   entry's other keys are in the data organisation guide's [local settings file](data-organization.md#the-local-settings-file) section).

The `[towns]` position on its own does not count as a deployment's position.

### When a position is missing

`run_all.py` checks every deployment in the run before any step starts. At a terminal it asks
for the position of each deployment that has none, as two numbers in decimal degrees, south
and west negative:

```text
[position] my-site/dam has no position. Enter coordinates (decimal degrees, WGS84):
  Latitude for my-site/dam: -36.76
  Longitude for my-site/dam: 144.28
[position] wrote <your data folder>/my-site/dam/DEPLOYMENT.txt
```

It writes the two numbers as typed, without rounding them, to a `DEPLOYMENT.txt` in the
deployment's folder, with an empty `Timezone` line and a `Notes` line; add a timezone to the
file afterwards if you need one. If you will share or commit that file, type two decimal places
(about 1 km) and put the exact fix in `DEPLOYMENT.private.txt` afterwards (the
[Keeping the precise fix out of the repository](#keeping-the-precise-fix-out-of-the-repository) section). A `DEPLOYMENT.txt` already in the
folder that gave no position is replaced. When the folder cannot be written to, the run prints
`[position] could not write DEPLOYMENT.txt` and uses the typed position for that run only.

A run that cannot ask (a scheduled or piped run) stops with `ABORT: no position for:` and the
ids of the deployments with no position. Add a `DEPLOYMENT.txt` to each folder named (the next
section) and run again.

Only `run_all.py` makes this check. Run on its own, `step02_run_birdnet.py` logs a warning for
a deployment with no position and analyses it without BirdNET's range filter.

## Recordings with no position: add a `DEPLOYMENT.txt`

Put a text file named `DEPLOYMENT.txt` in the deployment's folder, beside the recordings. Take
the two numbers from a map application at the spot the recorder sat: most show a point's
latitude and longitude in decimal degrees when it is pressed and held.

```text
# Position of the recordings in this folder.
Latitude   : -36.76
Longitude  : 144.28
Timezone   : Australia/Melbourne
Notes      : phone recordings at the dam
```

- Each line is a key, a colon and a value. Capitals and the spaces around the colon do not
  matter. Text after a `#` is a comment.
- `Latitude` and `Longitude` are required, in decimal degrees (WGS84), south and west
  negative. A file missing either, or with a value that is not a number, gives no position.
- `Timezone` is optional, an IANA timezone name such as `Australia/Melbourne`; leave the line
  out, or its value empty, to have the timezone found from the position. It is read only when
  this file supplies the position (how the timezone is chosen otherwise is in the data
  organisation guide's [Timezones](data-organization.md#timezones) section).
- Every other key, such as `Notes`, is ignored.

Recordings from a phone or a camera also need a `source` on their entry in the local settings
file (the multi-source audio guide's [Adding recordings that are not from an AudioMoth](multi-source-audio.md#adding-recordings-that-are-not-from-an-audiomoth) section).

### Keeping the precise fix out of the repository

An exact position at a home gives away the address. This section applies when you commit your
copy of the repository and others can see it.

Your recordings and their `DEPLOYMENT.txt` files are not committed unless you add them
yourself: the repository's `.gitignore` leaves `data/` out, except the example deployment. If
you do keep `DEPLOYMENT.txt` under version control or share it, put coarse coordinates in that
file (two decimal places, about 1 km) and the exact ones in a second file beside it,
`DEPLOYMENT.private.txt`, which `.gitignore` excludes everywhere under `data/`, the example
deployment included.

`DEPLOYMENT.txt`:

```text
Latitude   : -36.76
Longitude  : 144.28
```

`DEPLOYMENT.private.txt`:

```text
Latitude   : -36.761234
Longitude  : 144.281234
```

The pipeline reads both and uses the private file's coordinates. A private file holding only
one of `Latitude` and `Longitude` is ignored and `DEPLOYMENT.txt` is used. A `Timezone` line
in the private file, even an empty one, is used in place of the other file's. A private file
on its own, with no `DEPLOYMENT.txt`, is enough.

The results hold the position the pipeline used, which is the exact one when it comes from the
recordings or from the private file; a chimed position is stored to six decimal places, much
finer than the phone's accuracy of a few metres. Which output files hold it is in the outputs
guide's [Before sharing a copy](outputs.md#before-sharing-a-copy) section.

## Check every deployment has a position

The inventory lists every deployment in the local settings file with the source of its
position. It needs your sites and recordings in place (step 3 of the [getting-started guide](getting-started.md#3-add-your-site-and-recordings)).

Work from the `bushchorus/` folder with the environment active:

```bash
conda activate bushchorus_env
cd bushchorus
```

List the recordings.

```bash
python scripts/step01_inventory.py
```

Under a header line, it prints one line for each deployment:

```text
deployment                         files        first         last  notes
my-site/dam                          412   2024-09-12   2024-09-19  fn=UTC+0; pos=guano
my-site/house                          3   2025-01-04   2025-01-04  fn=local; ad-hoc; pos=sidecar
```

The line ends with the source: `pos=guano` (the recordings), `pos=sidecar` (`DEPLOYMENT.txt`),
`pos=config` (the local settings file) or `NO-POSITION`. The other notes give the file names'
time basis (`fn=`) and a source other than an AudioMoth. A deployment whose folder is not found
prints `MISSING` and the path looked for, and has no position source.

## Setting the position on the AudioMoth

An AudioMoth has no GPS of its own. Open Acoustic Devices' AudioMoth Chime App sends the
phone's position and the time to the recorder as a sound, and the recorder writes that position
into each recording. The recorder itself is set up with Open Acoustic Devices' AudioMoth
Configuration App, downloaded from their [Apps page](https://www.openacousticdevices.info/applications). The steps below say only what this pipeline
needs; follow Open Acoustic Devices' own instructions for the rest (the
[Configuration app guide](https://www.openacousticdevices.info/config-app-guide), the [AudioMoth operation manual](https://github.com/OpenAcousticDevices/Application-Notes/blob/master/AudioMoth_Operation_Manual.pdf), the [Chime App's page](https://www.openacousticdevices.info/mobileapplications) and its
[Chime Explanation page](https://www.openacousticdevices.info/chime-explanation)).

1. Use firmware 1.12.0 or later; the setting in step 2 that requires a position in the chime
   needs it (Open Acoustic Devices' [firmware release notes](https://github.com/OpenAcousticDevices/AudioMoth-Firmware-Basic/releases)). The `Firmware` line of the
   `CONFIG.TXT` file a recorder writes to its card shows the version. To update the firmware,
   follow Open Acoustic Devices' [Flashing page](https://www.openacousticdevices.info/flashing) and section 6 of the [AudioMoth operation manual](https://github.com/OpenAcousticDevices/Application-Notes/blob/master/AudioMoth_Operation_Manual.pdf).
2. When you configure the recorder, switch on the two settings that `CONFIG.TXT` lists as
   **Always require acoustic chime** and **Also require location in chime**. The recorder then
   does not start recording until it hears a chime that carries a position, so a recorder that
   is recording has one. The first is under Advanced settings (step 6) in the
   [Configuration app guide](https://www.openacousticdevices.info/config-app-guide). The second is in Configuration App 1.13.0 or later, named in
   its [release notes](https://github.com/OpenAcousticDevices/AudioMoth-Configuration-App/releases/tag/1.13.0), and the guide does not show it.
3. Leave off the settings `CONFIG.TXT` lists as **Use device ID in WAV file name** and **Use
   daily folder for WAV files**. The pipeline reads files named `YYYYMMDD_HHMMSS.WAV` that sit
   directly in the deployment's folder. The daily folder setting is under Advanced settings
   (step 6) in the [Configuration app guide](https://www.openacousticdevices.info/config-app-guide). The device ID setting is in Configuration
   App 1.12.0 or later, named in its [release notes](https://github.com/OpenAcousticDevices/AudioMoth-Configuration-App/releases/tag/1.12.0).
4. At the place the recorder will sit, wait until the Chime App has the phone's position, with
   sending the position switched on. Stand at the recorder, so the position is the
   microphone's.
5. Play the chime with the phone's speaker close to the recorder's microphone. How to send the
   position and play the chime, and what the recorder's lights show, is on Open Acoustic
   Devices' [Chime Explanation page](https://www.openacousticdevices.info/chime-explanation).
6. Back at a computer with the card, check that a recording has a position (the
   [Check a recording has a position](#check-a-recording-has-a-position) section). Do this after the first visit with a
   recorder; once one recording carries a position, later visits with the same settings can be
   trusted.

Set the position each time a recorder is put out. A chimed position is as accurate as the
phone's: a few metres.

### Check a recording has a position

Work from the `bushchorus/` folder with the environment active:

```bash
conda activate bushchorus_env
cd bushchorus
```

Print the position in one recording. Replace `<site>`, `<location>` and `<file>` with your
own; a path with a placeholder left in prints `None`.

```bash
python -c "import location; print(location.read_guano_location('../data/<site>/<location>/<file>.WAV'))"
```

A recording with a position prints its latitude and longitude, a chimed one to six decimal
places:

```text
(-36.761234, 144.281234)
```

`None` means the recording has no position, the path is wrong, or the file is a cloud-sync
placeholder not yet downloaded, so check the path and the file first. For recordings with no
position, add a `DEPLOYMENT.txt` to the folder, as in [Recordings with no position](#recordings-with-no-position-add-a-deploymenttxt), and set the
position at the recorder on the next visit.

## Field checklist

- [ ] Firmware 1.12.0 or later.
- [ ] **Always require acoustic chime** and **Also require location in chime** on.
- [ ] **Use device ID in WAV file name** and **Use daily folder for WAV files** off.
- [ ] At the recorder: the Chime App sending the phone's position, the position taken where the
  recorder sits, the chime played close to the microphone.
- [ ] Back at the computer: one recording checked for a position.
- [ ] If the recordings carry no position: a `DEPLOYMENT.txt` with the latitude and longitude
  added to the folder.

## A folder with more than one position

The pipeline reads the position from one recording, the first WAV in the folder by file name,
and uses it for every recording in the folder. When that file has no position, the folder's
`DEPLOYMENT.txt` is used, even if later files carry one. When the first WAV carries a position
and the folder also has a `DEPLOYMENT.txt`, the pipeline uses the WAV's; `run_all.py` compares
the two and prints a warning naming both when they are more than 250 m apart. A
`DEPLOYMENT.txt` with coarse coordinates and no private file beside it can be that far from the
true position, so the warning is expected there.

A position typed into the Configuration App is for sunrise and sunset recording. With the
step 2 settings off and that kind of recording on, the recorder writes the typed position into
its recordings to two decimal places (about 1 km), and the pipeline accepts it as the
deployment's position (section 4.3.2 of the [AudioMoth operation manual](https://github.com/OpenAcousticDevices/Application-Notes/blob/master/AudioMoth_Operation_Manual.pdf) covers that kind of
schedule). An AudioMoth fitted with Open Acoustic Devices' GPS board writes its own fix
instead, and the pipeline reads it the same way.
