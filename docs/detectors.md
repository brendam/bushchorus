# Detectors

Four detectors can run over the recordings. Each is a **detector profile**, chosen by name on
the command line: `--profiles birds frogs` for `run_all.py`, `--profile frogs` for one of the
pipeline's step scripts. With no `--profiles`, `run_all.py` runs all four. Start with `birds`
and `frogs`; `birdnet3` and `perch` are optional and can be added later. A detector profile
is not the site profile, which is the optional file describing a site (the data organisation
guide's [Site profile](data-organization.md#site-profile) section).

## Contents

- [Models in use](#models-in-use): the four models, what each detects, and their licences.
- [Birds: BirdNET 2.4](#birds-birdnet-24).
- [Frogs: VicFrogNET](#frogs-vicfrognet): whether to run it at your site, the species it
  covers, and the classes to review before counting.
- [BirdNET 3.0: birds, frogs, mammals and insects](#birdnet-30-birds-frogs-mammals-and-insects):
  how to add it, and how it differs from BirdNET 2.4.
- [Perch: mammals, birds and frogs](#perch-mammals-birds-and-frogs): the species list and the
  two floors.
- [Analysis windows & grids](#analysis-windows--grids): why clips are 3 s or 5 s, and how the
  two grids meet in the review app.
- [Species names](#species-names): the two lists for species that have more than one scientific
  name.
- [A caution on confidence scores](#a-caution-on-confidence-scores).

The `birds`, `frogs` and `birdnet3` detector profiles run through the same BirdNET-Analyzer
package and score the same windows. The pipeline runs `birds` and `birdnet3` with BirdNET's
range filter, which limits the species to those expected at a place, and `frogs` without it.
The `perch` detector profile (Perch 2.0) is a separate model with its own window length and
sample rate.

## Models in use

| Model | Detector profile | Version | Detects | Source and licence |
|---|---|---|---|---|
| BirdNET 2.4 | `birds` | 2.4 | Birds | Downloaded by the `birdnet-analyzer` package the first time it runs. K. Lisa Yang Center for Conservation Bioacoustics, Cornell Lab of Ornithology, with Chemnitz University of Technology. Model licence CC-BY-NC-SA-4.0. |
| VicFrogNET | `frogs` | Zenodo record published 2025-12-01 | 16 frog species of south-eastern Australia | Downloaded once from Zenodo, [DOI 10.5281/zenodo.17773400](https://doi.org/10.5281/zenodo.17773400), as the getting-started guide describes. Bell, Edwards, Phan & Malerba (RMIT University and Leading Edge Engineering Solutions). CC-BY-4.0. |
| BirdNET 3.0 | `birdnet3` | 3.0 | Birds, frogs, mammals and insects, among 11,725 classes from all over the world | Downloaded by the `birdnet-analyzer` package the first time it runs. Lasseck, Eibl, Klinck & Kahl, [DOI 10.5281/zenodo.24362980](https://doi.org/10.5281/zenodo.24362980). Model licence Apache-2.0, with an acceptable use policy (the [third-party notices](../THIRD-PARTY-NOTICES.md)). |
| Perch 2.0 | `perch` | The version the `bioacoustics-model-zoo` package loads | Mammals, birds and frogs, among 14,795 classes from all over the world that also cover other groups such as insects. A species list built for the site limits what it reports | Google. Code and model weights are Apache-2.0 (the [third-party notices](../THIRD-PARTY-NOTICES.md)). Downloaded from Kaggle the first time it runs. |

Package versions are in the environment guide's [The tested versions](environment.md#the-tested-versions) section.

## Birds: BirdNET 2.4

- There is nothing to download. `birdnet-analyzer` downloads the model the first time an
  analysis runs.
- It runs with BirdNET's range filter. The pipeline passes the deployment's latitude and
  longitude, and the week at the midpoint of the dates in the recordings' file names, so
  species not expected there at that time of year are left out. A deployment whose file names
  carry no date the pipeline can read is filtered on position alone, for the whole year.

## Frogs: VicFrogNET

- The model is not in the repository. Download it once, as the getting-started guide's
  [Get the frog model](getting-started.md#2-get-the-frog-model-vicfrognet) section describes.
- VicFrogNET detects 16 frog species of south-eastern Australia and was trained on
  recordings of frogs native to Victoria. It has no "other" label, so an unfamiliar frog that
  scores above the floor is reported under one of the 16 labels.
- The pipeline passes no position or week for `frogs`, so no range filter applies.
- The model is described in Bell et al., "Promise and pitfalls: variable performance of
  AI-assisted passive acoustic monitoring of birds and frogs using BirdNET and VicFrogNET",
  *Ecological Informatics* 94 (2026). Attribution details are in the [frog model's source note](../bushchorus/models/vicfrognet/SOURCE.txt).

### Whether to run it at your site

Run `frogs` when at least one of the 16 species in the [Species covered](#species-covered) table has been
recorded near your site, and review its detections before counting them. The species list
built for Perch, `local/models/perch/allowlist.txt`, holds the frogs recorded near the site
(the data organisation guide's [The species list for Perch](data-organization.md#the-species-list-for-perch) section), so compare it with the
table.

The model's authors give no boundary for its use. Their training recordings are of 16 frog
species native to Victoria, most of them made in and around Melbourne, and the model was
tested on AudioMoth recordings from farm dams at 60 sites across south-eastern Australia. Most
of the 16 species occur widely across southern and eastern Australia, and many have calls that
vary by region, so the authors advise validating the model wherever the location, the
recording conditions or the equipment differ from theirs. In Bush Chorus that is the review:
the precision estimate on a species page shows how the model is doing at your site.

The pipeline runs the frog detector the same way wherever the site is, and reports every frog
that scores above the floor under one of the 16 labels, whether or not its species is among
them. At a site where the local frogs are not among the 16, leave the frog detector out by
naming only the detectors you want:

```bash
python scripts/run_all.py --profiles birds perch
```

Perch and BirdNET 3.0 detect frogs from all over the world. Perch is limited to the species
list built for the site, and BirdNET 3.0 by its range filter. Where only some locations hold
frogs, skip the others for the frog pass (the getting-started guide's [Run the pipeline](getting-started.md#4-run-the-pipeline) section,
which also gives the run times). Running birds and frogs together takes about twice one pass.

Using another region's frog classifier is not a supported path. A different `.tflite` put
under `bushchorus/models/vicfrognet/` would run (the `frogs` detector profile loads the first
`.tflite` it finds there, one whose name ends `FP32.tflite` ahead of any other, with the labels
from the `_Labels.txt` file of the same name beside it), but the frog reference calls still
assume VicFrogNET.

### Species covered

Three labels carry an "X or Y" name in the model's label file. Each was trained on one species
and also fires on the other, so treat a detection under one of them as either species until it
is reviewed. A *Litoria ewingii* call can be reported under its own label or under *Litoria
ewingii* or *verreauxii*.

| Scientific name in the label | Common name in the label | Trained on |
|---|---|---|
| *Crinia parinsignifera* | Eastern Sign-bearing Froglet | |
| *Crinia signifera* | Common Eastern Froglet | |
| *Geocrinia laevis* or *Crinia signifera* | Southern Smooth Froglet | *Geocrinia laevis* |
| *Geocrinia victoriana* | Eastern Smooth Frog | |
| *Limnodynastes dumerilii* | Pobblebonk | |
| *Limnodynastes peronii* | Striped Marsh Frog | |
| *Limnodynastes tasmaniensis* | Spotted Marsh Frog | |
| *Litoria ewingii* | Brown Tree Frog | |
| *Litoria fallax* or *Crinia* sp | Dwarf Tree Frog | *Litoria fallax* |
| *Litoria lesueuri* | Lesueurs Frog | |
| *Litoria peronii* | Peron's Tree Frog | |
| *Litoria raniformis* | Growling Grass Frog | |
| *Litoria ewingii* or *verreauxii* | Whistling Tree Frog | *Litoria verreauxii* |
| *Neobatrachus sudelli* | Sudells Frog | |
| *Pseudophryne bibroni* | Bibron's Toadlet | |
| *Pseudophryne semimarmorata* | Southern toadlet | |

The common names are spelt as the label file has them. The review app files two of these labels
under another species, by rows in `bushchorus/models/perch/synonyms.csv`: *Litoria ewingii* or
*verreauxii* under *Rawlinsonia verreauxii*, and *Pseudophryne semimarmorata* under
*Pseudophryne bibronii*. Each of these two rows is a site decision; remove it where the folded
species occurs at your site. Other rows in the file give species their current names, so
*Litoria ewingii* appears in the app as *Rawlinsonia ewingii*.

### Reported performance

The source paper reports a macro-average precision of 73.9% for VicFrogNET on recordings from
60 Victorian waterbodies, with large differences between classes. In its [data record](https://doi.org/10.5281/zenodo.17773400), ten of
the sixteen classes have a precision of 100% and *Litoria raniformis* has 97%. The other five:

| Class | Precision | Detections checked |
|---|--:|--:|
| *Geocrinia laevis* | 0% | 211 |
| *Litoria fallax* | 0% | 12 |
| *Neobatrachus sudelli* | 3% | 61 |
| *Litoria verreauxii* | 9% | 229 |
| *Litoria lesueuri* | not detected | 0 |

Review every detection in these five classes before counting it. For *Geocrinia laevis* and
*Litoria fallax*, whose labels carry an "X or Y" name (the [Species covered](#species-covered) section), check
detections by ear and against which of the two species occurs at your site. *Litoria ewingii*
and *Litoria verreauxii* cannot be told apart by ear, so a detection under their shared label
is one of the two.

## BirdNET 3.0: birds, frogs, mammals and insects

BirdNET 3.0 is a newer model from the BirdNET team, and it is optional. Add it to have a second
BirdNET model's results on birds, or to look for mammals without installing Perch. It keeps its
own results, so the `birds` results and their reviews stay as they are.

Expect more to review. On the recordings Bush Chorus was developed with, it reported many more
detections than BirdNET 2.4 at the same minimum confidence.

### Add BirdNET 3.0

1. Work from the `bushchorus/` folder with the environment active:

   ```bash
   conda activate bushchorus_env
   cd bushchorus
   ```

2. **Only if you installed Bush Chorus `v0.1.0`:** update the BirdNET software. Skip this step
   if you installed `v0.2.0` or later.

   ```bash
   pip install birdnet-analyzer==3.0.0 birdnet==1.6.0
   ```

   These are the versions of two software packages, and both BirdNET models run on them. Keep
   the version numbers in the command: BirdNET 3.0 analysis stops with a filter error on newer
   `birdnet` versions. This should be fixed in BirdNET-Analyzer 3.1.0, which is not yet
   released.

3. Run it over your recordings. The first run downloads about 380 MB. On the computer this was
   developed on (Apple M5, 24 GB), it analysed about 16,000 55-second recordings an hour.

   ```bash
   python scripts/run_all.py --profiles birdnet3
   ```

4. Sort the species into the review app's class tabs, then restart the review app. Until you do
   this, species missing from the class list are shown under Other. Do it again when a later
   run finds new species.

   ```bash
   python scripts/build_species_class.py --from-deployments
   ```

The detections then appear in the review app with a BirdNET 3.0 badge. Insects are not given a
tab of their own, and most are shown under Other.

### How it runs

- **Range filter.** It runs with BirdNET's range filter on the position alone. The pipeline
  passes the deployment's latitude and longitude and no week, so the filter uses its list for
  the whole year. A species expected at the position in any season can be reported, whatever
  the date of the recording.
- **Two floors.** A floor is a minimum confidence. The pipeline writes raw results down to
  0.25, and detections below 0.5 do not reach the detection store or the review app. The 0.5
  floor is provisional. It is probably too low, given the number of detections it lets through,
  so you may need to raise it. You can do that without analysing the recordings again (the
  confidence thresholds guide's [What you can change](confidence-thresholds.md#what-you-can-change) section).
- **Confidence.** Its scores are on a different scale from BirdNET 2.4's. Review its
  detections before counting them, including for species you have already reviewed under
  `birds`.

## Perch: mammals, birds and frogs

- Build the species list before running `perch` (the data organisation guide's
  [The species list for Perch](data-organization.md#the-species-list-for-perch) section). Perch has no range filter: it reports only the
  species on that list, and without the list it reports species from all over the world. The
  list is built from records of birds, frogs, mammals and reptiles near the site, BirdNET's
  list for the position, VicFrogNET's labels and a curated file of feral animals, so Perch's
  insect classes are not on it.
- It detects Australian mammals, and writes its results in BirdNET's six result columns (the
  `birds` and `birdnet3` files add the position and week), so the later steps read all four
  detectors the same way.
- Its confidence is on a different scale from BirdNET's, and the detector profile carries two
  floors (minimum confidences): the pipeline writes raw results down to 0.99, and detections
  below 0.999 do not reach the detection store or the review app (the environment guide's
  [Perch 2.0](environment.md#perch-20) section says why).

These guides describe the parts of running Perch:

- installing Perch: the getting-started guide's [Add the Perch detector](getting-started.md#7-add-the-perch-detector) section
- building the species list: the data organisation guide's [The species list for Perch](data-organization.md#the-species-list-for-perch) section
- the model download, the two floors and running a large batch: the environment guide's
  [Perch 2.0](environment.md#perch-20) section
- the files under `bushchorus/models/perch/`: the [Perch model folder's README](../bushchorus/models/perch/README.txt)

## Analysis windows & grids

Each model scores audio in windows of a fixed length, one after another from the start of the
file.

| Model | Detector profile | Grid | Window | Sample rate |
|---|---|---|---|---|
| BirdNET 2.4 | `birds` | 3 s | 3 s | 48 kHz |
| VicFrogNET | `frogs` | 3 s | 3 s | 48 kHz |
| BirdNET 3.0 | `birdnet3` | 3 s | 3 s | 32 kHz |
| Perch 2.0 | `perch` | 5 s | 5 s | 32 kHz |

![Two rows of windows over the same fifteen seconds: the 3 s grid of both BirdNET models and VicFrogNET with five windows, and the 5 s grid of Perch with three. A 3 s clip from 6 to 9 seconds is shaded green; the Perch window from 5 to 10 seconds overlaps it, shaded blue, and the two never share an edge.](images/window-grids.svg)

A recording at another sample rate is resampled to the model's rate as it is read. For both
BirdNET models and VicFrogNET the last window of a file is cut at the file's end and scored,
however short it is. Perch scores whole 5 s windows only; a part left over at the end of a
file, shorter than 5 s, is not scored.

The review app plays each detection's clip for a person to verify. A bird and a frog calling at
the same moment land in the same 3 s window, so one clip serves to review both. When both
BirdNET models report one species in the same window, the clip has a verdict line for each. A
Perch window never lines up with a 3 s window, and windows of different lengths are kept apart
in the store: on a clip from one grid the app lists the other species the other grid detected
in overlapping windows, and shows the clip's own species from the other grid as a verdict line
on the clip (the review app user guide's [Multi-species clip review](review-app-user.md#multi-species-clip-review) section). How consecutive
windows are merged into vocal events is in the [counting units guide](counting-units.md).

## Species names

Detectors and online sources sometimes use different scientific names for one species. Two
lists in `bushchorus/models/perch/` deal with this:

- **`synonyms.csv`** groups detections under one name. A species that two detectors name
  differently has one page in the review app.
- **`name_aliases.csv`** gives the name to search for when looking up reference calls and
  conservation status. The name in the review app stays the same.

Both lists cover only species the detectors have reported in recordings from the project's
sites in central Victoria. They are not complete for other places. Being on a list does not
make a species appear in your results, and does not mean it lives at your site.

Add a row when one of your species has two pages, or when no reference call is found under its
own name. Take care with `synonyms.csv`: saved reviews move to the new name when the review app
restarts, and removing the row later does not move them back.

## A caution on confidence scores

Confidence values from different models are not comparable: a 0.7 from BirdNET 2.4, a 0.7 from
BirdNET 3.0, a 0.7 from VicFrogNET and a 0.7 from Perch do not mean the same thing. Each
detector profile has its own detection store and its own floor (the confidence thresholds
guide's [What Bush Chorus does](confidence-thresholds.md#what-bush-chorus-does) section).
