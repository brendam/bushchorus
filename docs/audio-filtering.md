# Audio filtering: labelling non-target sound

Machines and other noise make the detectors report animals that are not there: BirdNET,
VicFrogNET and Perch all give confident false detections on sounds such as a chainsaw, a
train or a pump. This guide describes an approach to finding and labelling the detections
one noise source causes, and what Bush Chorus provides for it.

- **No filter script ships.** Bush Chorus provides the annotations in the review app, the
  verdict database to read them from, and an address to post verdicts to. The script that
  recognises your noise is yours to write, and this guide outlines it without a worked
  example.
- **Nothing is removed from the audio or the results.** The outcome is a `reject` verdict and a
  noise annotation on each affected clip. A rejection counts against the detector's precision
  for that species (see the [precision estimation guide](precision-estimation.md)). The report tables still count every
  detection in the store. Only a stricter store floor (see [What you can change](confidence-thresholds.md#what-you-can-change) in the
  confidence thresholds guide) or excluding a species at a site (see
  [Excluding species at a site](data-organization.md#excluding-species-at-a-site) in the data organisation guide) takes detections out of the
  results.
- **It suits a steady source with a signature.** A pump, a generator or another source with
  a narrow band or a regular beat can be recognised this way. Rain and wind can be annotated
  in the review app, but they have no simple signature and are not filtered this way.
- **It is worth it only for a large set of false detections.** For a few dozen false
  detections, reject them by hand in the review app.

---

## The approach

1. **Label examples in the review app first.** Open the species page of the species the noise
   is mistaken for, and on each clip that is the noise choose `reject` and add the matching
   annotation from the **heard** group of the **annotate** menu (see [Annotations](review-app-user.md#annotations) in the review
   app user guide). The noise annotations are chainsaw, vehicle, train, gunshot, aircraft,
   other machinery, human voice, domestic or farm animal, wind, rain and other noise; a pump is
   other machinery. Verify the clips with real calls as well. These labels are what the filter
   is calibrated against.
2. **Find the recordings behind the detections.** The detection store,
   `bushchorus/local/results/<profile>/detections.sqlite`, where `<profile>` is the detector
   profile (`birds`, `frogs` or `perch`), has one row for each detection in its `detections`
   table, with the recording in `deployment_id` and `file`, the window in `start_s` and
   `end_s`, and the species in `scientific_name` (see the [outputs guide](outputs.md#detection-store)). The recordings
   themselves are under `data/<site>/<location>/`, the folder `deployment_id` names.
3. **Characterise the signature.** Look at the power spectrum of the noisy recordings (Welch's
   method), at how the loudness rises and falls over time, and at the same hours on other
   recorders and nights. Ask what sets this noise apart from a real call as well as from
   silence.
4. **Pick one feature** that separates the noise from real calls, and write a script that
   computes it for a recording.
5. **Calibrate against your labels.** The labels are in the `review` table of the review app's
   store, `reviews.sqlite`: see the [review app maintainers' guide](review-app-maintainers.md#store-tables) for its columns. A row is one
   detector's detection of one species on one clip, verified by one reviewer, so a clip can
   appear more than once. The groups below count recordings.
   - *Positives* are the recordings holding a clip annotated with the noise key.
   - *Negatives* are the recordings holding any clip verified as `accept`, `likely` or
     `uncertain`. A recording in both groups is a negative.
   - Set the feature's cut-off so that no negative recording is flagged, with a margin above
     the strongest one. If the two groups do not separate, the feature is wrong: go back to
     step 4.
6. **Dry-run and spot-check.** Have the script list the recordings it would flag, and in each
   the detections of the species the noise is mistaken for. Those detections are the clips to
   reject. Listen to a sample of them in the review app. Never flag a negative recording,
   whatever its score.
7. **Apply.** With a local copy of the review app running (see [Run the review app](getting-started.md#6-run-the-review-app) in the
   getting-started guide), send one POST request for each clip to
   `http://localhost:8000/api/verdict` with a JSON body naming the clip, the verdict and the
   noise annotation's key (`machinery` for other machinery):

   ```json
   {
     "profile": "perch",
     "deployment_id": "example-site/example-location",
     "file": "20260101_060000.WAV",
     "start_s": 15.0,
     "scientific_name": "Vulpes vulpes",
     "verdict": "reject",
     "annotations": ["machinery"]
   }
   ```

   `profile` is the detector profile whose store the detection is in, and the rejection counts
   only for that detector. `start_s` is the window's start in seconds, as in the detection
   store (the verdict database holds it as `start_ms`). The app does not check that the clip
   exists: a body that matches no detection is saved and counts for nothing, so take each value
   from the detection store. The `annotations` list replaces the set held on that reviewer's
   row for the clip: an empty list clears it, and leaving the field out keeps it as it is.
   Another reviewer's row is not touched. Each save is added to the clip's review history. A
   save made this way has no draw record, and the verdict counts like any other, at its clip's
   place in that detector's [preset order](precision-estimation.md#the-preset-order). An unknown detector profile is refused with a 404,
   and an unknown verdict or annotation key with a 400.

   Which reviewer the save is recorded under is in the [review app maintainers' guide](review-app-maintainers.md#reviewer-identity).
8. **Count what is left.** Once the bulk is cleared, look at the remaining false detections
   of the species. If they are rare, note what they are and stop.

---

## Lessons

- **A steady low-frequency machine beat can be separated.** A sustained comb of harmonics at
  low frequency is a feature that real calls do not share.
- **Try a lower floor before high-passing the audio.** The detectors can hear calls through a
  loud low-frequency beat, and high-passing the audio first can give fewer detections, not
  more. For calls buried in noise, see [What you can change](confidence-thresholds.md#what-you-can-change) in the confidence thresholds guide.
- **Rain has no cheap spectral signature.** On a spectrogram with a logarithmic scale rain
  reads as a uniform wash, but in linear energy it is weighted to low frequencies, and a
  background with heavy insect noise is itself broadband. Detecting rain means looking for
  call structure on top of the wash.

The models themselves are described in the [detectors guide](detectors.md).
