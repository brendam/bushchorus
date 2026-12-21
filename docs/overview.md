# Overview

## Purpose

Bush Chorus is for someone who leaves sound recorders out at a site and wants to know which
animals called there. It answers three questions from the recordings: which species were
detected, where and when each was detected, and how often. Because a detector's answer is a
guess with a confidence score from 0 to 1, it also gives you a way to check the detections by
ear and to measure how often each detector is right.

The bird detector covers birds worldwide, and the frog detector covers 16 frogs of
south-eastern Australia. Perch, the optional third detector, covers mammals, birds and frogs
from all over the world, limited to a species list built for your site. Mammals are detected
by Perch alone.

You run Bush Chorus from a terminal on your own computer, one command per step, and the review
app is a web page served from that computer and opened in a browser. You edit two settings
files; every other setting is an environment variable. The getting-started guide lists what to
install: conda and ffmpeg. The code is MIT; the BirdNET models carry a non-commercial licence
(the README's [Licence](../readme.md#licence) section).

## How the parts fit

![The detectors turn recordings into detections; the detections feed the reports and the review app, whose verdicts give each detector's precision.](images/how-the-parts-fit.svg)

1. **Recordings.** A site is a property or reserve, and a location is one place within it where
   a recorder sits. You copy each visit's recordings from the card into the location's folder
   on your computer; that folder, with its entry in the local settings file, is a deployment.
   The pipeline is built around AudioMoth recordings and also takes WAV recordings from other
   devices (the [data organisation guide](data-organization.md) and the [multi-source audio guide](multi-source-audio.md)).
2. **Detectors.** Three models run over the recordings: BirdNET for birds, VicFrogNET for 16
   frogs of south-eastern Australia, and Perch 2.0 for mammals, birds and frogs. Each is a
   detector profile, named `birds`, `frogs` or `perch` on the command line. The getting-started
   guide's first run names the first two; Perch needs extra packages and is added afterwards
   (the [detectors guide](detectors.md)).
3. **Detections.** Each detector's detections go into a database file of its own, the detection
   store, with a CSV copy beside it (the [outputs guide](outputs.md)).
4. **Reports.** Summary tables (CSV) and charts (PNG) are written from the detection store: how
   often each species was detected at each location, and at what time of day (what a count
   means is in the [counting units guide](counting-units.md)).
5. **Review app.** The review app plays the clip of each detection beside reference calls of
   the species, fetched from Xeno-canto and iNaturalist, and records your verdict on it. The
   verdicts give each detector's precision for each species, shown in the app beside the
   species (the [review app user guide](review-app-user.md) and the [precision estimation guide](precision-estimation.md)).

## Where to start

The commands, in order, are in the [getting-started guide](getting-started.md), and each step is described in the
[pipeline guide](pipeline.md).

## Design choices that affect how you use it

- **Each detector's results are kept apart.** The detection store, the reports and the
  reference calls each have a folder per detector profile. The detectors' confidence scores
  are not comparable, so their detections are never added together. The review app shows each
  detector's count and precision beside the other's, and one clip for a window two detectors
  both scored.
- **Analysis, aggregation and reports are separate steps.** Analysis is the slow step: on the
  computer this was developed on (Apple M5, 24 GB), BirdNET analyses 30,000 to 50,000
  55-second files an hour and Perch 800 to 1,200 (the getting-started guide's
  [Run the pipeline](getting-started.md#4-run-the-pipeline) section). Aggregation rebuilds the detection store from the analysis
  results, and the reports are rebuilt from the store, so either can be run again without
  analysing the audio again.
- **A re-run carries on where it stopped.** Analysis skips each recording that already has
  results, so an interrupted run can be started again. To analyse a recording again, delete its
  results file (the pipeline guide's [Re-running part of the pipeline](pipeline.md#re-running-part-of-the-pipeline) section).
- **Detections are kept generously and verified by review.** Analysis keeps every detection at
  or above the detector's confidence floor, of the species it may report there. Building the
  detection store drops the species the site profile excludes and, for Perch, applies a
  stricter floor; the reports count every stored detection. Every species shares its detector's
  floor (the confidence thresholds guide's [What Bush Chorus does](confidence-thresholds.md#what-bush-chorus-does) section).

## What you edit

- Your sites and deployments, and the deployments the frog detector skips: the
  [local settings file](data-organization.md#the-local-settings-file).
- A site's species settings: its [site profile](data-organization.md#site-profile).
- A deployment's position, when its recordings carry none: a `DEPLOYMENT.txt` in its folder
  (the AudioMoth position setting guide's [Recordings with no position](audiomoth-position-setting.md#recordings-with-no-position-add-a-deploymenttxt) section).
- The detectors' confidence floors and everything else: environment variables, set before a
  run (the environment guide's [Settings](environment.md#settings) section).
