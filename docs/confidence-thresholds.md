# Confidence thresholds

Each detector gives every detection a confidence score from 0 to 1, and only detections at or
above a minimum score are kept. A lower minimum finds more real calls but adds wrong
detections to review; a higher one means less reviewing but misses calls. This guide gives the
minimums Bush Chorus uses, why, and how to change them.

Two words are used:

- **floor** is a minimum Bush Chorus applies to all of one detector profile's detections:
  `birds` (BirdNET 2.4), `frogs` (VicFrogNET), `birdnet3` (BirdNET 3.0) or `perch` (Perch),
  described in the [detectors guide](detectors.md).
- **threshold** is a minimum chosen for one species. Bush Chorus cannot apply one.

---

## What Bush Chorus does

Each detector has two floors. The detector profile is the name to use in commands:

| Model | Detector profile | Raw floor: changing it means analysing the recordings again | Store floor: changing it needs only a rebuild of the store |
| --- | --- | --- | --- |
| BirdNET 2.4 | `birds` | 0.5 | none |
| VicFrogNET | `frogs` | 0.5 | none |
| BirdNET 3.0 | `birdnet3` | 0.25 | 0.5 |
| Perch 2.0 | `perch` | 0.99 | 0.999 |

- **The raw floor** applies when a detector analyses the recordings. A detection scoring below
  it is not written down at all.
- **The store floor** applies when the detection store is built. The store is the file of
  detections the reports and the review app read (the outputs guide's [Detection store](outputs.md#detection-store) section).
- The store floor for BirdNET 3.0 is provisional and probably too low, given the number of
  detections it lets through. The steps to raise it are in [What you can change](#what-you-can-change).
- Perch's scores are on a different scale from BirdNET's and crowd up near 1. Even at 0.99 it
  reports about three species in each 5-second window at 3 am, which is why its floors are so
  high. The raw floor is lower than the store floor so that a different store floor can be
  tried without analysing the recordings again. A later release may set both to 0.999.

## The trade-off

**Precision** is the share of a species' detections that are right. **Recall** is the share of
its real calls that are detected.

- **A lower floor** raises recall. It keeps calls that score low, such as birds far from the
  recorder, since scores fall with distance (Pérez-Granados 2025). It also adds wrong
  detections, including species that are not there, and each species detected needs reviewing
  before its results can be trusted.
- **A higher floor** raises precision and means less reviewing, but misses more real calls,
  and a species that only ever scores low is missed altogether.

The floor of 0.5 for `birds` and `frogs` was chosen to balance missing species against the
amount of reviewing. Pérez-Granados (2023), reviewing published BirdNET studies of birds,
suggests a minimum around 0.5 as a starting point for checking BirdNET's performance, and says
the best minimum varies with the species and the goals of the study. Missed calls distort
counts of calling more than they distort whether a species was present (Wood & Kahl 2024).

## What you can change

Work from the `bushchorus/` folder with the environment from the [getting-started guide](getting-started.md) active:

```bash
conda activate bushchorus_env
cd bushchorus
```

**Try a stricter store floor.** This rebuilds one detector profile's store with a higher floor,
without analysing the recordings again:

```bash
python scripts/step03_aggregate.py --profile birdnet3 --min_conf 0.7
```

- The review app shows the rebuilt store without a restart. A review app running on another
  computer sees it once the new store is copied there.
- Verdicts are kept. A verdict on a detection the higher floor drops stops counting until the
  floor goes back down.
- To undo the trial, run the same command without `--min_conf`. A full pipeline run,
  `run_all.py`, also rebuilds the store at the profile's own floor.

**Analyse one deployment with a lower raw floor.** A deployment is one location's folder of
recordings, `<site>/<location>`. A recording that already has results is skipped, so first move
that deployment's results folder, `bushchorus/local/results/<profile>/raw/<site>/<location>/`,
out of the `raw/` folder. Then analyse it with the lower floor:

```bash
python scripts/step02_run_birdnet.py --dep <site>/<location> --profile frogs --min_conf 0.1
```

Then rebuild the store, which takes in the new low-scoring detections:

```bash
python scripts/step03_aggregate.py --profile frogs
```

- Existing reviewer verdicts on that deployment re-attach to the same detections.
- That deployment keeps the lower floor from then on, so its counts are not comparable with
  deployments analysed at 0.5.
- For `perch` and `birdnet3`, give the rebuild the same `--min_conf` as the analysis. Without
  it the store floor removes the new detections, and a later full pipeline run removes them
  again.

**Change a floor for good.** Set its environment variable before a run (the environment guide's
[Settings](environment.md#settings) table says how):

| Model | Detector profile | Raw floor | Store floor |
| --- | --- | --- | --- |
| BirdNET 2.4 and VicFrogNET together | `birds` and `frogs` | `BUSHCHORUS_MIN_CONF` | none |
| BirdNET 3.0 | `birdnet3` | `BUSHCHORUS_BIRDNET3_MIN_CONF` | `BUSHCHORUS_BIRDNET3_STORE_MIN_CONF` |
| Perch 2.0 | `perch` | `BUSHCHORUS_PERCH_MIN_CONF` | `BUSHCHORUS_PERCH_STORE_MIN_CONF` |

A changed raw floor, higher or lower, applies only to recordings analysed after the change. To
apply a higher floor to recordings already analysed, set the store floor.

**Leave a species out at a site.** When a species' detections at a site are nearly all wrong,
exclude it in the site profile (the data organisation guide's [Excluding species at a site](data-organization.md#excluding-species-at-a-site)
section). This is the only per-species control.

## Checking a floor against your reviews

The review app shows, for each detector and species, a precision estimate worked out from
reviewers' verdicts on a random sample of its detections (the [precision estimation guide](precision-estimation.md)). A
species with low precision is one to review closely.

Bush Chorus has no view of precision against score. To set a threshold for one species, the
published method is to review a random sample of its detections across the range of scores and
fit the chance a detection is right against its score (Wood & Kahl 2024). The verdict database
keeps each verdict with its score for this (the review app maintainers' guide's
[Store tables](review-app-maintainers.md#store-tables) section); use verdicts from Random mode,
since the Top and Lowest lists are ranked by score.

## What the published studies say

- **The score is not a probability.** A score of 0.8 does not mean the detection is 80% likely
  to be right (Wood & Kahl 2024).
- **The best threshold differs between species.** Studies that fit one per species often find
  values well below 0.5 (Bota et al. 2023; Tseng et al. 2025). Wrong detections of some species
  score as high as 0.98 (Cole et al. 2022), so a higher floor does not remove every mistake.
- **A detector names sounds it was not trained on.** BirdNET 2.4 has no Victorian frogs, and
  can give a frog call a bird's name at a high score. Reviewing finds it.

### The Victorian study (Bell et al. 2026)

The paper that introduces VicFrogNET tests it and BirdNET on AudioMoth recordings from 60
Victorian waterbodies. BirdNET's precision varied widely between bird species, and VicFrogNET's
between its frog labels. At a minimum of 0.5, VicFrogNET detected the species in half or fewer
of the 3-second segments where it was annotated as calling, for seven of the eight frog species
tested. Its [data record](https://doi.org/10.5281/zenodo.17773400) gives the figures for each species, and the detectors guide's
[Reported performance](detectors.md#reported-performance) section lists the five frog classes it found weakest.

---

## Sources

- Bell, K., Edwards, B., Phan, T. L. & Malerba, M. E. (2026). *Promise and pitfalls: variable
  performance of AI-assisted passive acoustic monitoring of birds and frogs using BirdNET and
  VicFrogNET.* Ecological Informatics 94, 103644.
  <https://doi.org/10.1016/j.ecoinf.2026.103644>
- Bota, G., Manzano-Rubio, R., Catalán, L., Gómez-Catasús, J. & Pérez-Granados, C. (2023).
  *Hearing to the Unseen: AudioMoth and BirdNET as a Cheap and Easy Method for Monitoring
  Cryptic Bird Species.* Sensors 23(16), 7176.
  <https://pmc.ncbi.nlm.nih.gov/articles/PMC10459908/>
- Cole, J. S., Michel, N. L., Emerson, S. A. & Siegel, R. B. (2022). *Automated bird sound
  classifications of long-duration recordings produce occupancy model outputs similar to
  manually annotated data.* Ornithological Applications 124(2), duac003.
  <https://doi.org/10.1093/ornithapp/duac003>
- Pérez-Granados, C. (2023). *BirdNET: applications, performance, pitfalls and future
  opportunities.* Ibis 165(3), 1068–1075. <https://doi.org/10.1111/ibi.13193>
- Pérez-Granados, C. (2025). *BirdNET confidence scores decrease with bird distance from the
  recorder: revisiting Pérez-Granados (2023).* Ardeola 72(2), 149–159.
  <https://doi.org/10.13157/arla.72.2.2025.fo1>
- Tseng, S., Hodder, D. P. & Otter, K. A. (2025). *Setting BirdNET confidence thresholds:
  species-specific vs. universal approaches.* Journal of Ornithology 166(4), 1123–1135.
  <https://doi.org/10.1007/s10336-025-02260-w>
- Wood, C. M. & Kahl, S. (2024). *Guidelines for appropriate use of BirdNET scores and other
  detector outputs.* Journal of Ornithology 165(3), 777–782.
  <https://doi.org/10.1007/s10336-024-02144-5>
