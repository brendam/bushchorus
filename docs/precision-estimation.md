# Precision estimation

Every detector makes mistakes, so some of its detections of a species are wrong. Precision is
the fraction of a detector's detections of a species that a reviewer, listening to each clip,
verifies as correct. This guide explains how the review app chooses the clips to listen to, how
many it needs, how it estimates precision from the verdicts, and what you can report from the
result.

Nothing here needs setting. The settings the guide names have defaults and are listed in the
review app installation guide's [Configuration](review-app-install.md#configuration) section.

## Contents

- [Terms](#terms)
- [How to review so the precision estimate can be reported](#how-to-review-so-the-precision-estimate-can-be-reported)
- [The preset order](#the-preset-order)
- [How many clips: the pilot, the total and one top-up](#how-many-clips-the-pilot-the-total-and-one-top-up)
- [The estimate](#the-estimate)
- [What the page shows](#what-the-page-shows)
- [Checking the reviewer: the blind re-listen](#checking-the-reviewer-the-blind-re-listen)
- [Limits](#limits)
- [What to report](#what-to-report)
- [Sources](#sources)

## Terms

- **Detection:** one analysis window in which a detector scored a species at or above the
  lowest score its results keep (see the confidence thresholds guide's [What Bush Chorus does](confidence-thresholds.md#what-bush-chorus-does)
  section). Every precision estimate here is conditional on that minimum score. A window a
  store holds under two names of one species is one detection.
- **Precision:** the fraction of one detector's detections of a species that are correct. A
  detection is **correct** when the reviewer's verdict on it is accept or likely. The floor
  and ceiling lines count accept only, and accept, likely and uncertain.
- **Pool:** one detector's detections of one species in the scope. Its size is `N`. Each pool
  is estimated on its own: the same species found by two detectors is two pools.
- **Scope** and **class:** the two menus at the top of every page (see the review app user
  guide's [Pages and scopes](review-app-user.md#pages-and-scopes) section). The scope is the set of deployments included, and the
  class decides which detectors are read.
- **Window grid:** both BirdNET models and VicFrogNET score 3 s windows and Perch scores 5 s
  windows (see the detectors guide's [Analysis windows & grids](detectors.md#analysis-windows--grids) section). A **cross-grid row** is
  a detection from a detector with the other window length, listed under a clip it overlaps.
  A **same-window row** is another species found in exactly the clip's window (see the review
  app guide's [Multi-species clip review](review-app-user.md#multi-species-clip-review) section).
- **Verdict:** a reviewer's decision on one detection: accept, likely, uncertain or reject. A
  fifth button clears a verdict. A verdict is recorded for one detector: the clip's own, or
  the row's own when it is made on a row under a clip.
- **Reviewer:** the person whose verdicts are being recorded: the one signed in, or the owner
  when the app runs without sign-in. Every precision estimate here is worked out from that
  reviewer's verdicts alone.
- **Order:** the pool's detections sorted by a random number fixed for each one. **Random**
  mode serves them in this order.
- **Run:** the clips from the start of the order up to the first one without a verdict.
- **Verified:** a detection with a verdict, however and whenever it was made.
- **Census:** a pool every detection of which is verified. Its precision is exact.

Recall, the fraction of real calls a detector finds, needs fully annotated recordings and is
not estimated.

## How to review so the precision estimate can be reported

1. **Use Random**, the mode a species page opens in. It serves the next clips of the order
   that have no verdict, so the run grows as you save.
2. **Verify every clip Random shows.** Give a clip you cannot place the verdict uncertain. The
   run stops at the first clip without a verdict, and the precision estimate waits on it.
3. **Verify a row when you know the species.** Every row under a clip is reviewable, and a
   verdict on any of them is a real review of that row's species and detector: it goes into
   that species' precision estimate as a known clip (below), narrows the interval a little and
   feeds the co and alone rates. A row marked **counts** is one its own species' preset order
   has set out to verify, so a verdict there also comes off that species' "more needed" and
   saves a listen on its page. A verdict on an untagged row saves no later listen and does not
   shorten any sample: the order fixes the sample, so verifying the easy rows cannot shrink it.
   Leave a row alone when you have not learnt the species: a tagged row left unverified only
   means that clip is served again later under its own species.
4. **Review at the scope you will report.** A pool is one detector's detections in the scope,
   and its order restricted to a scope is a random order of that scope, so a precision estimate
   belongs to the scope it was reached in. A verdict counts in every scope that holds its clip.
5. **Top, Lowest, All and clip links are free to use at any time.** Every verdict counts as
   the known value of its clip; none of them changes which clips are in the sample.
6. **Stop when the progress row reads Finished** for the detector you will report, or go
   on: every further verdict improves the accuracy of the precision estimate.

![The same clip with its other-species rows open: the clip's own BirdNET 2.4 line starting with the species name, the BirdNET 3.0 and Perch rows for the same species carrying the counts tag, and under "5 other species in this window" three Perch rows, one without the counts tag and two with it, a Laughing Kookaburra row a reviewer added, with the Human badge and accept pressed, and an Eastern Yellow Robin row struck through and tagged withdrawn after a reject, each with its own verdict buttons, and the add species button.](images/review-app/04-multi-species.png)

The verdict that is counted is the clip's current one, so a verdict can be corrected later.
Clearing a verdict on a clip inside the run reopens the run at that clip.

## The preset order

Each detection has a random number between 0 and 1, fixed once:

- The number is a hash of three things: a **salt** drawn once when the verdict database,
  `reviews.sqlite`, is created or brought up to schema 14 (the `meta` table, see the review app
  maintainers' guide's [Store tables](review-app-maintainers.md#store-tables) section); the recording (its deployment and file); and the
  3 s **cell** of the recording that holds the centre of the detection's window. A copy of the
  verdict database reproduces every order.
- A pool's order is its detections sorted by their numbers. The first `n` detections of a
  population sorted by random numbers are a simple random sample of size `n` (Ernst, Valliant
  & Casady 2000, who call it sequential simple random sampling; Ohlsson 1998). Extending the
  sample means taking the next detections in the same order.
- **Every detection of one cell shares its number**, whatever the species or detector. A 3 s
  window and the 5 s window whose centre falls in the same cell hash alike, and so do two
  species detected in one window. One listen to that audio sits at the same point of every
  pool's order, so a row under a clip is often in its own species' sample. Each pool's sample
  is still a simple random sample of that pool; only the samples of different pools are
  correlated, which changes no single pool's precision estimate (Ohlsson 1998 calls this
  coordination with permanent random numbers).

Random serves the first clips of the order that have no verdict, within the number of clips
the pool needs. **draw from** chooses one detector's order, or every detector's interleaved by
number. Where two detectors share a number they are served as one clip with a verdict line for
each, and each line is its own detector's review. The clip is the longer of the two windows.
When BirdNET 2.4 and BirdNET 3.0 found the species in the same window, it is BirdNET 2.4's clip
with BirdNET 3.0's verdict line on it. A clip with a
verdict that the order reaches is skipped: it is already known.

Because inclusion depends only on the number, the mode a verdict was made in, the row it was
made on and the time it was made do not matter. The columns `clip_mode`, `row_kind` and
`draw_params` in the verdict database record them for audit and decide nothing.

## How many clips: the pilot, the total and one top-up

Each pool is verified over a prefix of its order, the **total**, fixed in two stages. The
settings are `BUSHCHORUS_REVIEW_PILOT` (20), `BUSHCHORUS_REVIEW_MARGIN` (0.10) and
`BUSHCHORUS_REVIEW_CONFIDENCE` (0.95); see the review app installation guide's [Configuration](review-app-install.md#configuration)
section.

1. **The pilot** is the first 20 positions of the order. Until the run reaches 20 the progress
   row reads "N more needed (pilot of 20)".
2. **The total is fixed from the pilot.** From the pilot's `k` correct of 20 a planning rate
   is taken: one half when the Jeffreys 80% interval for the rate, `Beta(k + ½, 20 − k + ½)`,
   contains one half, otherwise the end of that interval nearer one half. The total is
   Cochran's sample size for a proportion at that rate, to the margin at the confidence level,
   with the finite-population correction for a pool of `N`:

   - `n0 = z² × p × (1 − p) / margin²`
   - `total = n0 / (1 + (n0 − 1) / N)`, rounded up, and held between 20 and `N`

   The table gives the planning rate and the total for three pool sizes, by the count
   correct in the pilot:

   | Correct in the pilot of 20 | 0 | 2 | 5 | 10 | 15 | 18 | 20 |
   |---|---|---|---|---|---|---|---|
   | Planning rate | 0.06 | 0.21 | 0.39 | 0.5 | 0.61 | 0.79 | 0.94 |
   | Total, pool of 100,000 | 24 | 65 | 92 | 96 | 92 | 65 | 24 |
   | Total, pool of 1,000 | 23 | 61 | 84 | 88 | 84 | 61 | 23 |
   | Total, pool of 100 | 20 | 40 | 48 | 50 | 48 | 40 | 20 |

   A pool that is plainly good or plainly bad after 20 clips finishes in about 24; a mixed
   one takes the full 96. Published precision for BirdNET and VicFrogNET is bimodal, with
   most species above 90% or below 25% (Bell et al. 2026), so most pools are short.
3. **One top-up.** When the run reaches the total, the interval of [the estimate](#the-estimate) is read. If its
   half-width is within the margin the pool is **Finished**. If not, a second total is fixed
   the same way from the correct count over the first total, and the pool is Finished when the
   run reaches it, whatever the interval then is. The interval is always shown.
4. **A census** is a pool of 20 or fewer detections, or one whose total reaches `N`. Its row
   reads "N more needed (every clip)" and then "all reviewed".

**"N more needed"** is the number of clips without a verdict among the first `total` positions
of the order. It is recounted on every save, in any mode and on any row: a clip inside those
positions verified from a row, a clip link or the All mode comes off the count at once, and
Random passes over it. A clip verified beyond them is a known clip in the estimate and leaves
this count unchanged. The index's **To do** column is this number summed over the species'
detectors. Rows added with **+ add species** count on neither side: they are not a detector's
output, so they have no order.

The totals are recomputed from the verdicts in the order on every request, so nothing is
stored: a cleared or changed pilot verdict can change the total, and clearing a verdict inside
the run reopens the pool.

## The estimate

For one pool of `N` detections let `J` be the verified detections and `K` of them correct, `n`
the run and `k` the correct clips in it, and `M = N − J` the detections without a verdict.

- **Point:** `(K + M × k / n) / N`. Every verified detection counts at its own verdict, and the
  run's rate is applied to the unverified rest. The floor uses accept only in `K` and `k`; the
  ceiling adds uncertain.
- **Interval:** the rate of the unverified detections is `Beta(k + ½, n − k + ½)`, the Jeffreys
  posterior from the run (Brown, Cai & DasGupta 2001). The number correct among the `M`
  unverified is then beta-binomial, and the precision is `(K + X) / N` for that number `X`. The
  interval is the equal-tailed interval of this quantity at `BUSHCHORUS_REVIEW_CONFIDENCE`. It
  is computed exactly, for the point line only, and stretched to include the point where the
  point falls outside it. A census has `M = 0` and an interval of width zero.
- Before the run has a clip there is no precision estimate.

**Worked example.** A pool of 10. The first four clips of the order are verified accept,
likely, reject, accept; the fifth and sixth are unverified; the seventh was verified accept
from a row; the rest are unverified. Then `J = 5`, `K = 4`, `n = 4`, `k = 3`, `M = 5`.

- Point: `(4 + 5 × 3/4) / 10 = 0.775`.
- Floor (accept only): `K = 3`, `k = 2`, so `(3 + 5 × 2/4) / 10 = 0.55`.
- Interval: `X` is beta-binomial over 5 trials with `Beta(3.5, 1.5)`; `(K + X) / N` runs from
  `4/10` to `9/10` and its 95% interval lies inside that.

The point is design-based: the run is the first `n` of a random order, so it is a simple
random sample of the pool and `k / n` estimates the pool's rate. That rate is applied to the
unverified detections only, since the verified ones are known. See [Limits](#limits) for what this
assumes about clips verified outside the run.

## What the page shows

On the species page, for each detector with detections of the species:

- **The progress row:** "reviewed J of N", the stage ("N more needed", with "pilot of 20",
  "top-up" or "every clip" where that applies, then "Finished" or "all reviewed"), and a bar
  of the total done. Its tooltip gives the run and the total.
- **The verdict tally** (✓ accept, ≈ likely, ? uncertain, ✗ reject).
- **Precision estimate:** the point, its interval, the run, and the verified clips beyond the
  run ("+ k known"). The bar under it shows the floor-to-ceiling span, the interval and the
  point. The line is greyed until the stage reads Finished. The floor, ceiling and share of
  uncertain verdicts are in its tooltip.
- **By location** and **by period**, when the pool spans more than one: the same sample read
  for each deployment, and for each recording period at each deployment. In a domain, verified
  detections count at their verdict and the run's clips in that domain stand for its unverified
  rest; a domain the run has not reached reads "not yet sampled". These are slices of the one
  precision estimate with no target of their own. A **period** starts where a location's
  recording dates have a gap of more than `BUSHCHORUS_PERIOD_GAP_DAYS` (14).
- **Perch-only confirmed**, for a species no other detector caught: its accept and likely
  count.

![Two progress rows on the Common Eastern Froglet page: VicFrogNET reviewed 3 of 17 with 14 more needed (every clip), and Perch reviewed 0 of 42 with 20 more needed (pilot of 20).](images/review-app/14-pilot.png)

![A finished detector row on a frog species page: all reviewed, the precision line with its interval bar, and under it the by-location and by-period lines carrying their own percentages and counts.](images/review-app/10-slices.png)

Under a clip, a same-window or cross-grid row marked **counts** is within its own pool's total
(details in step 3 of [How to review so the precision estimate can be reported](#how-to-review-so-the-precision-estimate-can-be-reported)).

On the index each detector column shows the point for the species, with the interval, the run,
the stage and the co and alone rates in its tooltip, and **To do** sums the clips the species'
detectors still need. The **co** and **alone** rates are the proportion correct among verified
detections where another detector of the class also detects the species in an overlapping
window, and where it does not. They describe the detectors and are no part of the estimate. The
owner's Storage page offers these for every pool as a CSV, the [per-pair table](#what-to-report).

## Checking the reviewer: the blind re-listen

About one clip in twenty that Random serves is a clip already verified, shown again with its
verdict, note and annotations hidden, and nothing on the page marks it. A clip becomes a
candidate once the reviewer has saved `BUSHCHORUS_RELISTEN_GAP` (20) verdicts, on any
species, since its last verdict event, and only while its pool is unfinished. The gap is
counted in saves rather than days so that re-listens fall within a review sitting: a clip
verified on one page can come back on the next. A clip heard twenty clips earlier is
sometimes remembered, which nudges the agreement rates up a little. The same detection is
blanked wherever it appears as a row on that page.

The re-listen's verdict becomes the stored verdict, on the reading that a reviewer's later
listen is at least as good as the earlier one. The history keeps both: the event is flagged
(`relisten = 1`) and carries the verdict it replaced. A note or annotation typed blind
replaces the stored one; left empty, the stored one stays, and the clip shows it after the
save.

Nothing tells the reviewer whether the two verdicts agreed. A reviewer shown a disagreement
learns that clips repeat, and one unsure of their skill is discouraged by it. Reviewers are
told on the how-to page that some clips come back, so the check is not a surprise.

Agreement is reported in two rates by how the clip's first verdict was made, on the clip itself
(**own**) or on a row under another species' clip (**row**), in the per-pair table, and by
reviewer and month in `relisten-agreement.csv` (see [What to report](#what-to-report)). The re-listen measures the
reviewer's agreement with their own earlier verdict; it is not a second reviewer.

## Limits

These follow from how the precision estimate is computed. None is corrected for.

- **Reviewer error.** The interval covers sampling error only. It does not cover a reviewer's
  mistaken identifications, which cannot always be ruled out (Chambert et al. 2018), and no
  second reviewer checks the verdicts. The blind re-listen measures consistency. A
  mistaken identification repeated on the re-listen passes it.
- **Uncertain verdicts.** An uncertain verdict counts as not correct in the point and as
  correct in the ceiling. One published labelling framework treats an "Unsure" label as
  incorrect and drops any species with more than 15% of its labels Unsure (Petry et al. 2026).
  A wide gap between floor and ceiling means the verdicts themselves are unsettled, which more
  listening does not fix.
- **Clips verified outside the run.** They were chosen for a reason (a high score, a row under
  another species, a link), so the unverified rest of the pool can differ a little from the
  pool the run samples. The point gives the rest the run's rate. The more of the pool is
  verified, the less of it is estimated, and a census has no such gap.
- **The total is a plan.** A pilot that happens to fall at an extreme plans a short total; the
  top-up catches most such pools, and the interval shown is the result and the guarantee,
  whatever the stage reads.
- **Extrapolation.** A precision estimate is for the detector's detections in the scope it was
  reached in. It does not give the precision at one location or in one period on its own, which
  the by location and by period lines read from the same sample, nor for recordings added
  later. Precision "should be estimated for every target species in each study and … there
  should be discretion in extrapolating" (Pérez-Granados 2023). New detections join the order
  at their numbers; the run stops at the first of them without a verdict, and "more needed"
  rises by about the total times the new share of the pool.

## What to report

A methods paragraph can state the following, each of which is what the app does.

- Detections were those scoring at or above the detector's floor, and precision is conditional
  on it.
- Each detector's detections of a species in the stated scope formed one pool, reviewed in a
  preset random order: sequential simple random sampling with permanent random numbers
  (Ernst, Valliant & Casady 2000; Ohlsson 1998), the numbers hashed on the recording window so
  that the pools' samples coincide on the same audio.
- Each pool was verified over a pilot of 20 clips and a total fixed from the pilot by Cochran's
  formula at the pilot rate taken towards one half, with a finite-population correction and
  one top-up where the 95% interval still exceeded ±10 points; pools of 20 or fewer were
  reviewed in full. Give the settings if they differ.
- One reviewer verified each detection accept, likely, uncertain or reject; accept and likely
  were counted as correct. State the share of uncertain verdicts, or the ceiling.
- Precision was estimated as the verified detections at their verdicts plus the unverified
  detections at the rate of the run, with an equal-tailed 95% beta-binomial predictive
  interval under a Jeffreys prior.
- About one clip in twenty was a blind re-listen; report the two agreement rates.
- Precision by location or period is a domain estimate from the same sample.

The **per-pair table** holds everything a report needs, one row per detector and species: the
detections, the verified count, the run, the stage, the point with its interval, floor and
ceiling, the detections that are correct with its range (the detections times the point and the
interval ends), the share of uncertain verdicts, the co and alone rates, and the re-listen
agreement. The owner downloads it from the Storage page, or writes one
`reports/precision-<class>.csv` per class, the command filling in `<class>`. Work from the
`bushchorus/` folder with the environment active and the app's environment variables set:

```bash
conda activate bushchorus_env
cd bushchorus
```

This writes the table:

```bash
python -m webapp.precision_report
```

The same command writes `reports/relisten-agreement.csv`: every reviewer's re-listen agreement
by month and kind, with the count beside the rate. One clip in twenty is a re-listen, so a
month holds few of them, and a rise in agreement over months is a trend only once the counts
are large.

## Sources

- Wood, C. M. & Kahl, S. (2024). *Guidelines for appropriate use of BirdNET scores and other
  detector outputs.* Journal of Ornithology 165(3), 777–782.
  <https://doi.org/10.1007/s10336-024-02144-5>
- Pérez-Granados, C. (2023). *BirdNET: applications, performance, pitfalls and future
  opportunities.* Ibis 165(3), 1068–1075. <https://doi.org/10.1111/ibi.13193>
- Ernst, L. R., Valliant, R. & Casady, R. J. (2000). *Permanent and collocated random number
  sampling and the coverage of births and deaths.* Journal of Official Statistics 16(3),
  211–228. <https://www.bls.gov/osmr/research-papers/2000/pdf/st000190.pdf>
- Ohlsson, E. (1998). *Sequential Poisson sampling.* Journal of Official Statistics 14(2),
  149–162. <https://www.scb.se/contentassets/ca21efb41fee47d293bbee5bf7be7fb3/sequential-poisson-sampling.pdf>
- Cochran, W. G. (1977). *Sampling Techniques*, 3rd edition. Wiley.
- Brown, L. D., Cai, T. T. & DasGupta, A. (2001). *Interval estimation for a binomial
  proportion.* Statistical Science 16(2), 101–133. <https://doi.org/10.1214/ss/1009213286>
- Petry, P., Carruthers-Jones, J., Desjonquères, C., Nesenhöner, M. L. & Raymond, C. M. (2026).
  *Framework for consistent BirdNET detection labelling to prevent biases in downstream
  community predictions.* Ecological Indicators 185, 114794.
  <https://doi.org/10.1016/j.ecolind.2026.114794>
- Bell, K., Edwards, B., Phan, T. L. & Malerba, M. E. (2026). *Promise and pitfalls: variable
  performance of AI-assisted passive acoustic monitoring of birds and frogs using BirdNET and
  VicFrogNET.* Ecological Informatics 94, 103644.
  <https://doi.org/10.1016/j.ecoinf.2026.103644>
- Chambert, T., Waddle, J. H., Miller, D. A. W., Walls, S. C. & Nichols, J. D. (2018). *A new
  framework for analysing automated acoustic species detection data: occupancy estimation and
  optimization of recordings post-processing.* Methods in Ecology and Evolution 9(3), 560–570.
  <https://doi.org/10.1111/2041-210X.12910>
