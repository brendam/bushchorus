# Third-party notices

bushchorus is MIT licensed (see the [licence file](LICENSE)). It depends on, and is derived from,
the work below. Licences were read from the installed package metadata and `LICENSE` files in
the project's `bushchorus_env` environment, or from the project's own licence page, on
2026-09-04; the Kaggle licence, the vendored bundles' releases and the Working List's terms
were confirmed on 2026-10-25.

## Models

| Component | Licence | Source |
|---|---|---|
| **BirdNET-Analyzer** 3.0.0 — *code* | MIT (verified: package `LICENSE`, "Copyright (c) 2024 birdnet-team") | <https://github.com/birdnet-team/BirdNET-Analyzer> |
| **BirdNET 2.4 — *models*** | **CC BY-NC-SA 4.0** (verified: the package README's own License section, which licenses the models **differently from the code**) | <https://birdnet.cornell.edu/birdnet> |
| **BirdNET 3.0 — *models*** (the acoustic model and its location model) | Apache-2.0 (verified: the model files' [Zenodo record](https://doi.org/10.5281/zenodo.24362980) and [licence](https://github.com/birdnet-team/model-converter/blob/main/MODEL_LICENSE.md)), with an [acceptable use policy](https://github.com/birdnet-team/model-converter/blob/main/ACCEPTABLE_USE.md) that adds no licence conditions | Zenodo DOI [10.5281/zenodo.24362980](https://doi.org/10.5281/zenodo.24362980) |
| **VicFrogNET** — 16 SE-Australian frog species, custom head on the BirdNET 2.4 backbone | CC BY 4.0 (verified: `bushchorus/models/vicfrognet/SOURCE.txt`) | Zenodo DOI [10.5281/zenodo.17773400](https://doi.org/10.5281/zenodo.17773400) (concept DOI 10.5281/zenodo.17773399) |
| **Perch 2.0** — *code* (`google-research/perch`) | Apache-2.0 (verified: repository licence) | <https://github.com/google-research/perch> |
| **Perch 2.0 — *weights*** (Kaggle `perch_v2_cpu/1`, or `perch_v2/2` on a computer with a CUDA GPU, loaded via TensorFlow Hub or `kagglehub`) | Apache-2.0 (verified: Kaggle's model API gives `Apache 2.0` as the licence of every instance of `google/bird-vocalization-classifier`, `perch_v2` and `perch_v2_cpu` among them) | Kaggle Models, Google |

**BirdNET 2.4's non-commercial model licence applies to this project's output.** The code
here is MIT, but detections produced with the BirdNET 2.4 or VicFrogNET
weights inherit the models' terms. BirdNET's maintainers state that educational and
research use counts as non-commercial.

**VicFrogNET citation:**

> Bell, K., Edwards, B., Phan, T. L. & Malerba, M. E. (RMIT University and Leading Edge
> Engineering Solutions), "Promise and pitfalls: variable performance of AI-assisted passive
> acoustic monitoring of birds and frogs using BirdNET and VicFrogNET", *Ecological
> Informatics* 94 (2026) 103644, DOI [10.1016/j.ecoinf.2026.103644](https://doi.org/10.1016/j.ecoinf.2026.103644).

## Python — review web app (the container's runtime closure)

Pinned in `bushchorus/webapp/requirements.txt`. Licences verified from installed metadata.

| Package | Licence |
|---|---|
| [fastapi](https://github.com/fastapi/fastapi) | MIT |
| [starlette](https://github.com/Kludex/starlette) | BSD-3-Clause |
| [uvicorn](https://uvicorn.dev/) (with `[standard]`, which installs the six packages in the next two rows) | BSD-3-Clause |
| uvloop, httptools, watchfiles, PyYAML | MIT (uvloop: MIT or Apache-2.0) |
| websockets, python-dotenv | BSD-3-Clause |
| [Jinja2](https://github.com/pallets/jinja) | BSD-3-Clause (verified: `LICENSE.txt`, "Copyright 2007 Pallets") |
| [MarkupSafe](https://github.com/pallets/markupsafe) | BSD-3-Clause |
| [pydantic](https://github.com/pydantic/pydantic) / pydantic-core | MIT |
| [pandas](https://pandas.pydata.org) | BSD-3-Clause |
| [numpy](https://numpy.org) | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| [PyJWT](https://github.com/jpadilla/pyjwt) `[crypto]` — Cloudflare Access token verification | MIT |
| [cryptography](https://github.com/pyca/cryptography) | Apache-2.0 OR BSD-3-Clause |
| [python-multipart](https://github.com/Kludex/python-multipart) | Apache-2.0 |
| [anyio](https://github.com/agronholm/anyio) | MIT |
| [click](https://github.com/pallets/click) | BSD-3-Clause |
| [h11](https://github.com/python-hyper/h11) | MIT |
| [python-dateutil](https://github.com/dateutil/dateutil) | Dual: Apache-2.0 and BSD-3-Clause |
| [six](https://github.com/benjaminp/six) | MIT |
| [typing-extensions](https://github.com/python/typing_extensions) | PSF-2.0 |
| [annotated-types](https://github.com/annotated-types/annotated-types), [annotated-doc](https://github.com/fastapi/annotated-doc), [typing-inspection](https://github.com/pydantic/typing-inspection) | MIT |
| [cffi](https://cffi.readthedocs.io/) | MIT |
| [idna](https://github.com/kjd/idna), [pycparser](https://github.com/eliben/pycparser) | BSD-3-Clause |

The container image is built on the official `python:3.11-slim-trixie` image (Debian), and
its `apt` layer installs two system packages, neither a pip dependency. **ffmpeg** is used to
cut clips; its licence depends on the build Debian ships: LGPL-2.1-or-later, or
GPL-2.0-or-later when built with GPL components. **sqlite3** is the SQLite command-line
tool, which is in the public domain. None of these is redistributed by this repository.

## Python — analysis pipeline

Not in the container image; needed to run `bushchorus/scripts`, or, where the row says so,
only the deploy script and the tests. Licences verified from installed metadata.

| Package | Licence |
|---|---|
| [birdnet-analyzer](https://github.com/birdnet-team/BirdNET-Analyzer) | MIT (code) — see the model note above |
| [tensorflow](https://www.tensorflow.org/) | Apache-2.0 |
| [tensorflow-hub](https://github.com/tensorflow/hub) — loads the Perch weights | Apache-2.0 |
| [bioacoustics-model-zoo](https://github.com/kitzeslab/bioacoustics-model-zoo) — the Perch loader | MIT |
| [opensoundscape](https://github.com/kitzeslab/opensoundscape) | MIT |
| [librosa](https://librosa.org) | ISC |
| [resampy](https://github.com/bmcfee/resampy) | ISC |
| [soundfile](https://github.com/bastibe/python-soundfile) | BSD-3-Clause |
| [scipy](https://scipy.org/) | BSD-3-Clause |
| [numba](https://numba.pydata.org) | BSD-2-Clause |
| [matplotlib](https://matplotlib.org) | Matplotlib licence (BSD-style, PSF-derived) |
| [guano-py](https://github.com/riggsd/guano-py) — GUANO metadata in WAV files | MIT |
| [timezonefinder](https://github.com/jannikmi/timezonefinder) — a deployment's zone from its coordinates | MIT |
| [h3](https://github.com/uber/h3-py) — timezonefinder's spatial index | Apache-2.0 |
| [torch](https://pytorch.org/) — the Perch loader's runtime | BSD-3-Clause |
| [httpx](https://www.python-httpx.org/) — imported only by the deploy script and the tests | BSD-3-Clause |
| [pytest](https://docs.pytest.org/) — the test runner | MIT |
| [packaging](https://github.com/pypa/packaging) — imported only by the tests | Apache-2.0 or BSD-2-Clause |

The other packages only the tests need are fixed in `bushchorus/requirements-dev.txt`.

## Vendored JavaScript

`bushchorus/webapp/static/vendor/` carries two minified ES modules, served locally so the app
works offline on a LAN with no CDN:

- `wavesurfer.esm.js` and `spectrogram.esm.js` — **[wavesurfer.js](https://github.com/katspaugh/wavesurfer.js)**, **BSD-3-Clause**,
  "Copyright (c) 2012-2023, katspaugh and contributors". The licence text the BSD terms require
  is beside the bundles as `static/vendor/LICENSE.wavesurfer`. `wavesurfer.esm.js` is release
  **7.12.10** and `spectrogram.esm.js` is release **7.12.8** (verified: each is byte-identical
  to the `dist/` file in that release's npm package).

No other client-side framework is used. The rest of the front end is vanilla JS and
dependency-free canvas charts.

## Redistributed third-party content

Files in this repository that are someone else's work, kept under their own terms:

| Files | Terms | Source |
|---|---|---|
| `bushchorus/models/perch/perch_classes.txt` — Perch 2.0's class labels, dumped from the model | follows the weights' terms, Apache-2.0 (see Models) | Kaggle `perch_v2_cpu/1` |
| `bushchorus/models/perch/common_names_au.csv` — Australian display names joined to the BirdLife Australia Working List v4.3 | names only. BirdLife Australia holds the list's copyright and states no reuse licence on the Birdata taxonomy page or in the workbook; the workbook's own sheet gives the recommended citation: BirdLife Australia (2022), *The BirdLife Australia Working List of Australian Birds; Version 4.3* | BirdLife Australia |

## Data sources fetched at runtime

The pipeline fetches reference audio, photographs and conservation listings from public APIs.
**None of that media is in this repository**, and neither are raw field audio or the credit
sidecars. The fetchers write the sidecars at your site (`_REFERENCE_credits.csv`,
`_REFERENCE_source.txt`, `_PHOTO_source.txt`) and the review app displays each item's
recordist/photographer, licence and catalogue link beside it.

| Source | Terms |
|---|---|
| **[Xeno-canto](https://xeno-canto.org/)** (API v3 with `XENO_CANTO_API_KEY`; with no key, its records on GBIF) — reference recordings | Per-recording Creative Commons licences, varying by recording; attribution required. About 43% of the references this project fetched for its own sites carry a **no-derivatives (`-ND`)** licence (`references.is_no_derivatives` names them). The fetchers save each reference clip as downloaded and the review app serves the saved file. |
| **[iNaturalist](https://www.inaturalist.org/)** — species photographs, research-grade audio fallback, occurrence records for the species lists | Per-observation Creative Commons licences; attribution required. |
| **[Wikimedia Commons](https://commons.wikimedia.org/)** / Wikipedia — species photographs | Per-file CC0, CC BY or CC BY-SA; attribution required. |
| **[GBIF](https://www.gbif.org/)** — taxon matching, occurrences | Open API; see GBIF's terms of use. |
| **[Atlas of Living Australia](https://www.ala.org.au/)** (BIE + biocache) — conservation status, Australian species lists, common names (the conservation-status step writes them to `bushchorus/local/models/perch/species_common.csv` at your site) | CC BY 4.0 (ALA's stated default); attribution required. |
| **EPBC Act listings**, and the listings of the state or territory named in `BUSHCHORUS_ALA_REGION` when it is set — served via ALA | Australian, state and territory government open data; see the issuing agency's terms. |

Anyone re-running the pipeline fetches this content themselves under those terms, and is
responsible for honouring the per-item licence of anything they then redistribute.

## Hardware

**AudioMoth** itself is the recording hardware, from [Open Acoustic Devices](https://www.openacousticdevices.info/). This project uses
the recorders; it does not vendor or redistribute their firmware.
