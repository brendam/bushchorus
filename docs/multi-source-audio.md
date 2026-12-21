# Multi-source audio

Most recordings come from an AudioMoth on a schedule. The pipeline also takes recordings from
other devices, such as the audio of a motion-triggered wildlife camera or a phone clip made to
identify a bird. Each deployment (a location's folder of recordings and its entry in the
settings) has a `source`, which says what made its recordings: `audiomoth`, `wildlife-camera`
or `ad-hoc` (anything else, such as a phone).

## Adding recordings that are not from an AudioMoth

1. **Make WAV files.** The inventory and Perch read only WAV, while BirdNET and VicFrogNET
   also read MP3 and other formats, so convert every file or the detectors cover different
   files. This ffmpeg command takes the audio from a video or a phone recording and writes it
   as a one-channel, 48 kHz, 16-bit WAV. Replace `clip.mp4` with your file, and the output
   name with the name from step 2.

   ```bash
   ffmpeg -i clip.mp4 -vn -ac 1 -ar 48000 -c:a pcm_s16le 20250314_105012.wav
   ```

2. **Name each file for the time it started**, in the local clock time of the place, in one of
   the two shapes in the data organisation guide's [File names](data-organization.md#file-names) section. Use `YYYYMMDD_HHMMSS`
   when you know the seconds, as for camera clips. Without seconds use `YYYY-MM-DD-HHMM`: a
   `YYYYMMDD_HHMM` name is counted as an unparsed timestamp. With `YYYY-MM-DD-HHMM`, two clips
   made in the same minute get the same start time, and need different endings to be different
   files, such as `2025-03-14-1050-a.wav` and `2025-03-14-1050-b.wav`.
3. **Put the files in a folder of their own**, `data/<site>/<location>/`. A folder has one
   position, so recordings made at different places go in different folders.
4. **Add the deployment to the local settings file**,
   `bushchorus/local/deployments.local.toml`, with its `source`. An entry with no `source` is
   `audiomoth`, so an existing AudioMoth entry needs no change.

   ```toml
   [[deployment]]
   site = "my-site"
   location = "bird-bath-camera"
   source = "wildlife-camera"
   ```

   These three keys are a complete entry. The other keys are in the data organisation guide's
   [local settings file](data-organization.md#the-local-settings-file) section.
5. **Give the folder a position** (its latitude and longitude). These recordings carry none, so
   add a `DEPLOYMENT.txt` to the folder, as [Recordings with no position](audiomoth-position-setting.md#recordings-with-no-position-add-a-deploymenttxt) in the AudioMoth
   position setting guide describes. The deployment's timezone is the file's `Timezone` line,
   or if it has none is looked up from that position, and the file names are read as local time
   in that zone. The data organisation guide's [Timezones](data-organization.md#timezones) section gives the detail.
6. **Run the pipeline as usual**, from [Run the pipeline](getting-started.md#4-run-the-pipeline) in the getting-started guide.
7. **Check the inventory step's output.** `step01_inventory.py`, the pipeline's first step,
   prints a line for each deployment: its name, the number of files, the first and last
   dates, and for these deployments `fn=local` (file names read as local time), the source,
   and where the position came from (`pos=sidecar` is the `DEPLOYMENT.txt`):

   ```text
   my-site/bird-bath-camera              42   2025-03-14   2025-03-20  fn=local; wildlife-camera; pos=sidecar
   ```

## What differs by source

| | `audiomoth` | `wildlife-camera` | `ad-hoc` |
|---|---|---|---|
| **Time in the file name** | in the UTC offset the device was configured with, read from the comment in each WAV's header | local time | local time |
| **Counted in recorded hours** | yes | no | no |
| **In the default list of `run_perch_batch.sh`** | yes | yes | no |

**Time in the file name** decides whether times are right. A phone file named for 10:50 was
made at 10:50 local time. In an `audiomoth` deployment the file has no AudioMoth comment, so
its name would be read in the UTC offset of another file in the folder, or as UTC, and then
moved to the deployment's timezone, which puts the detection at the wrong hour of the day.

**Recorded hours** are the hours of audio in a deployment. The report divides by them to give
detections per recorded hour, and the review app charts them. A camera or a phone records when
triggered or when someone chooses, so its hours are not counted and its detections have no
rate (details in the counting units guide's [Recording effort & rates](counting-units.md#recording-effort--rates) section).

**`run_perch_batch.sh`**, which starts Perch on many deployments at once, leaves `ad-hoc`
deployments out unless they are named on its command line (the environment guide's
[Running a full Perch batch](environment.md#running-a-full-perch-batch) section). `run_all.py --profiles perch` runs
Perch on every deployment that is not skipped, whatever its source.

Detection is the same for every source.

How the code reads `source`, and how to add a source, is in the scripts reference's
[For maintainers: recording sources](scripts-reference.md#for-maintainers-recording-sources) section.
