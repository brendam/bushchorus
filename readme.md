# bushchorus — acoustic monitoring of birds, frogs and mammals

[![CI](https://github.com/brendam/bushchorus/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/brendam/bushchorus/actions/workflows/ci.yml) [![Install](https://github.com/brendam/bushchorus/actions/workflows/install.yml/badge.svg?branch=main)](https://github.com/brendam/bushchorus/actions/workflows/install.yml) [![Latest release](https://img.shields.io/github/v/release/brendam/bushchorus)](https://github.com/brendam/bushchorus/releases/latest) [![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)

Passive acoustic monitoring of **birds, frogs and mammals**, developed on Box-Ironbark woodland
in central Victoria, Australia. AudioMoth recorders capture audio in the field; this project
detects and identifies species from those recordings and logs **how often each species is
detected, by location and time**.

![One clip on a species page: the play button and time, the ‹ › context buttons, the file and time line, the dawn badge with its minutes from sunrise, the spectrogram with the detection window marked by two lines and the ruler bars under it, then the species name and the BirdNET 2.4 badge with its score, the five verdict buttons with likely pressed, the BirdNET 3.0 and Perch rows below it with their counts tags, the link and history controls, and the annotate menu and remarks box.](docs/images/review-app/03-one-clip.png)

*An Australian Magpie detection in the review app, with a verdict row for each detector that
found it.*

Four detectors can run over the same recordings through one pipeline. A first run uses BirdNET
2.4 and VicFrogNET, and the other two are optional. The detector profile is the name you give a
detector on the command line:

| Model | Detector profile | Detects | Notes |
|-------|------------------|---------|-------|
| **BirdNET 2.4** | `birds` | Birds | Built in. Its range filter limits the species to those expected at the deployment's position in the week at the middle of its recording dates |
| **VicFrogNET** (Zenodo 2025-12-01) | `frogs` | Frogs | 16 frog species of south-eastern Australia; a custom classifier on the BirdNET 2.4 engine. **Trained on recordings of frogs native to Victoria**, so read the caution in the getting-started guide's [frog model section](docs/getting-started.md#2-get-the-frog-model-vicfrognet) before using it elsewhere |
| **BirdNET 3.0** (optional) | `birdnet3` | Birds, frogs, mammals and insects | A newer model from the BirdNET team. Its range filter limits the species to those expected at the deployment's position. The getting-started guide's [Add the BirdNET 3.0 detector](docs/getting-started.md#8-add-the-birdnet-30-detector) section covers adding it |
| **Perch 2.0** (optional) | `perch` | Mammals, birds and frogs | Google's model of 14,795 classes from all over the world, limited to a species list you build for your site. Needs extra packages, which the getting-started guide's [Add the Perch detector](docs/getting-started.md#7-add-the-perch-detector) section covers |

A deployment is one location's folder of recordings within a site, listed in the local
settings file.

## Scope

- **Recorders.** The pipeline is built around AudioMoth recordings. It also takes WAV
  recordings from a wildlife camera or a phone: see the [multi-source audio guide](docs/multi-source-audio.md).
- **Region.** Both BirdNET models and Perch cover species from all over the world. VicFrogNET
  covers 16 frogs of south-eastern Australia. The conservation-status step covers Australia
  only and runs once `BUSHCHORUS_COUNTRY_CODE` is `AU`, and of the sources a Perch species
  list is built from, all but iNaturalist and BirdNET are Australian.
- **Time.** A large set of recordings takes hours to analyse, and Perch is far slower than the
  others. The figures are under [Run the pipeline](docs/getting-started.md#4-run-the-pipeline) in the getting-started guide.
- **What you get.** A database of detections for each detector, summary tables and charts,
  and a review app that plays each detection's clip so you can accept or reject it.
- **Licence.** This project's code is licensed under the MIT License. The BirdNET 2.4
  model is CC BY-NC-SA 4.0, a non-commercial licence: see [Licence](#licence).
- **You need** conda, ffmpeg and, for the full run, an internet connection. How to install
  the first two is under [Prerequisites](docs/getting-started.md#prerequisites) in the getting-started guide.
- **Tested on.** macOS and Windows 11, for the pipeline and the review app. An automatic check
  on Linux and Windows installs the project, analyses one recording with both BirdNET models
  and Perch, and opens the review app. The app also runs in a Docker container built on Debian
  (the `python:3.11-slim` image).

## Getting started

Install conda and ffmpeg, then download the project, as the getting-started guide's
[Prerequisites](docs/getting-started.md#prerequisites) section shows.

Then follow the [getting-started guide](docs/getting-started.md). It takes you through, in order: creating the environment
and downloading the frog model; adding your site and recordings; listing the recordings and
running the bird and frog detectors; running the review app; and adding the two optional
detectors, Perch and BirdNET 3.0.

## Documentation

| Doc | What it covers |
|-----|----------------|
| **Start here** | |
| The [getting-started guide](docs/getting-started.md) | Installing Bush Chorus and running it for the first time, step by step |
| The [overview](docs/overview.md) | What the project is for, how its parts fit together, and the design choices that affect how you use it |
| The [review app user guide](docs/review-app-user.md) | Reviewing in the app: its pages, what a verdict records, what a clip shows |
| **Recordings and sites** | |
| The [data organisation guide](docs/data-organization.md) | Where recordings go, how files are named, timezones, and the two files you edit: the local settings file, which lists your deployments, and the site profile, which holds a site's species settings |
| The [AudioMoth position setting guide](docs/audiomoth-position-setting.md) | Deploying an AudioMoth so every batch of recordings carries its position; `DEPLOYMENT.txt`, the text file that gives a recordings folder its position when the recordings do not; what a recording carries |
| The [multi-source audio guide](docs/multi-source-audio.md) | Recordings from a wildlife camera or a phone: the `source` setting and what the pipeline does differently for each |
| **The detection pipeline and what it writes** | |
| The [detectors guide](docs/detectors.md) | The four models, their analysis windows, the species they cover |
| The [pipeline guide](docs/pipeline.md) | The steps `run_all.py` runs, how data flows between them, where the confidence floors apply, re-running |
| The [scripts reference](docs/scripts-reference.md) | Every script and shared module: what it is for and its options |
| The [outputs guide](docs/outputs.md) | Every file the pipeline writes, and the columns of the detection database |
| The [reference calls guide](docs/reference-calls.md) | The reference calls, photo and conservation status fetched for each species |
| The [confidence thresholds guide](docs/confidence-thresholds.md) | Which thresholds the project applies, and the published evidence on choosing one |
| The [audio filtering guide](docs/audio-filtering.md) | A recipe for building a filter for noise the detectors mistake for animals, such as a pump or other machinery |
| **Reviewing and interpreting detections** | |
| The [precision estimation guide](docs/precision-estimation.md) | How review verdicts become a precision estimate: how clips are drawn, how many to verify, the two estimates |
| The [counting units guide](docs/counting-units.md) | What a count means: single detections, bouts of calling, presence, and the recording effort behind them |
| **Running the review app** | |
| The [review app installation guide](docs/review-app-install.md) | Running the review app, the data it expects and its settings |
| The [review app operating guide](docs/review-app-operating.md) | Backing up the verdict database, which build is live, checking the pages |
| The [review app maintainers' guide](docs/review-app-maintainers.md) | How the app is built, the tables of the verdict database, who a verdict is saved under, the tests, the modules |
| The [review app NAS guide](docs/review-app-synology-nas-deploy.md) | Optional: a worked example of keeping the review app running on a Synology NAS. The app does not need one |
| The [security policy](SECURITY.md) | Trusted-network design, the Cloudflare Access boundary, reporting a vulnerability |
| **Reference** | |
| The [environment guide](docs/environment.md) | Package versions and lock files, how settings are read, the tests and linters, the Perch settings, keeping recordings on a network share or in a cloud-synced folder |
| The [third-party notices](THIRD-PARTY-NOTICES.md) | Credits and licences for dependencies, models and data sources |
| The [example settings file](.env.example) | A reference list of the environment variables the pipeline and the review app read, each with its default or an example value. How to set one is under [Settings](docs/environment.md#settings) in the environment guide |
| The [frog model's source note](bushchorus/models/vicfrognet/SOURCE.txt) | Where the frog model comes from and how to credit it |
| The [documentation style guide](docs/documentation-style.md) | The rules the guides are written to, for anyone changing them |

## Layout

The main parts:

```text
├── readme.md
├── LICENSE              ← MIT
├── SECURITY.md          ← trusted-network design; how to report a vulnerability
├── THIRD-PARTY-NOTICES.md
├── .env.example         ← the environment variables, all commented out
├── docs/                ← the guides listed above
├── data/                ← your recordings, in <site>/<location>/ (holds one example)
└── bushchorus/          ← the pipeline and the review app
    ├── config.py                  ← the detector profiles and paths
    ├── deployments.example.toml   ← copy to local/deployments.local.toml and add your sites
    ├── profiles/                  ← the example site profile and a name-alias list
    ├── scripts/                   ← the numbered pipeline steps and run_all.py
    ├── models/                    ← model files and the curated species tables (VicFrogNET, Perch)
    ├── webapp/                    ← the review app
    ├── tests/                     ← the pipeline's tests
    └── local/                     ← your own material, git-ignored; its README lists it
        ├── deployments.local.toml ← your sites and deployments
        ├── profiles/<site>.toml   ← your site profiles, one per site
        ├── models/perch/          ← the species tables built for your sites
        ├── results/<profile>/     ← the detections: detections.sqlite and its CSV copy
        ├── reports/<profile>/     ← summary tables and charts to open first
        └── clips/<profile>/       ← each species' reference calls and photo
```

`<profile>` is the detector profile: `birds`, `frogs`, `birdnet3` or `perch`. The first run
creates `local/results/` and `local/reports/`. The review app cuts a detection's clip from the
recording when you play it. The files you edit are the local settings file and the site
profiles; both are explained in the [data organisation guide](docs/data-organization.md#the-local-settings-file).

## Privacy & data

- **Your data stays out of git.** The repository's `.gitignore` leaves out everything under
  `data/` (apart from the example deployment) and under `bushchorus/local/` (apart from its
  README), so your recordings, positions, detections and site files are not committed unless
  you add them yourself. The detections and the inventory hold each exact position, unrounded.
  Before you share any of those files, read [Before sharing a copy](docs/outputs.md#before-sharing-a-copy) in the outputs guide.
- **Check your region's sensitive-species list.** Species on such a list (ALA's for Victoria,
  for instance) require their positions generalised, typically to **1 km**, before the records
  are shared. The AudioMoth position setting guide shows how to keep a coarse position beside
  the exact one, under [Keeping the precise fix out of the repository](docs/audiomoth-position-setting.md#keeping-the-precise-fix-out-of-the-repository).
- **No media in the repository.** No raw field audio, no Xeno-canto or iNaturalist reference
  recordings, and no species photographs are tracked. The pipeline fetches those at runtime
  under their own per-item licences (see the [third-party notices](THIRD-PARTY-NOTICES.md)) and records the credit beside
  each one.
- The review app has no sign-in of its own, so anyone who can reach it can change verdicts.
  It is made for your own computer or a trusted network. To reach it from the internet, put
  the access layer the [security policy](SECURITY.md) describes in front of it.

## Licence

The code is under the MIT licence, in the [licence file](LICENSE). Credits and licences for every
dependency, model and data source are in the [third-party notices](THIRD-PARTY-NOTICES.md). The **BirdNET 2.4
model** is CC BY-NC-SA 4.0, a non-commercial licence, even though the BirdNET code is MIT.
VicFrogNET is built on that model, so the same terms apply to its detections. BirdNET 3.0 and
Perch 2.0 are under Apache-2.0. Check the notices before any commercial use.
