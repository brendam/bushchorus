# Using the review app

The review app browses the results by species, location and detector and then displays each
detection's clip spectrogram with a play button to listen and records a reviewer's verdict on
it.

This guide is for someone reviewing. Inside the app, **How to review** has the same verdict
definitions as this guide and breaks after them, so a new reviewer can stop at "That is enough
to start".

- To start the app and set it up, see the [review app installation guide](review-app-install.md).
- For how verdicts become a precision estimate, and how to review so that the estimate can be
  reported, see the [precision estimation guide](precision-estimation.md).

- To back up the verdicts, sign off a deployment and keep an instance running, see the
  [review app operating guide](review-app-operating.md).

- To run it as a container on a NAS, see the [review app NAS guide](review-app-synology-nas-deploy.md).
- For how the app is built, the tables of the verdict database and the checks it makes, see the
  [review app maintainers' guide](review-app-maintainers.md).

## Contents

- [Pages and scopes](#pages-and-scopes): [index page](#index-page), [species page](#species-page)
- [Verdicts](#verdicts)
- [What a clip shows](#what-a-clip-shows): [spectrograms](#spectrograms), [time of day](#time-of-day), [reference calls](#reference-calls), [advisory banner](#advisory-banner)
- [Multi-species clip review](#multi-species-clip-review)
- [Add species](#add-species)
- [Annotations](#annotations): [remarks](#remarks), [report a reference clip](#report-a-reference-clip)
- [Finding clips again](#finding-clips-again)
- [Cross-reviewer view](#cross-reviewer-view)
- [About page](#about-page)
- [The owner's Storage page](#the-owners-storage-page)
- [Screen readers](#screen-readers)

## Pages and scopes

Two menus in the top bar set what the pages show. Both are added to the url, so a page can be
bookmarked.

- **Class**: Birds, Frogs, Mammals or Other (species the class table does not place). The menu
  offers the classes that have detections. A class decides which detectors' results the page
  shows, of those that have been run:

  - Birds: BirdNET 2.4, Perch and BirdNET 3.0
  - Frogs: VicFrogNET, Perch and BirdNET 3.0
  - Mammals and Other: Perch and BirdNET 3.0

- **Scope**: which deployments (`<site>/<location>`) are included. `batch`, the default, is the
  set the owner has chosen (details in the data organisation guide's [The local settings file](data-organization.md#the-local-settings-file)
  section); `all` is every deployment; or choose one.

A species' total is the largest of its detectors' counts, so a call found by two detectors is
counted once.

### Index page

The index page (`/`) has:

- charts for
  - the class and scope,
  - top species,
  - detections by hour in local time,
  - by location,
  - detections against vocal events,
  - recording effort,
- a panel giving each detector's window length and the lowest score its results keep,
- and the species list.

![The index page in the Birds class and Current batch scope: the Class and Scope menus in the top bar, the summary line, the charts, and the first species rows with their detector counts, verdict tallies and To do.](images/review-app/01-index.png)

Each species row has:

- each detector's count and observed precision,
- the date last detected,
- the reviewer's verdict counts,
- and **To do**, the clips the species' detectors still need in their [preset orders](precision-estimation.md#how-many-clips-the-pilot-the-total-and-one-top-up).

Under a detector's count, the species list shows its precision estimate as a percentage, greyed
until the review is finished. For a detector with more than 20 detections of the species, it
shows how many clips are still needed, for example "18 more", until the first 20 random clips
are reviewed. Blank means the random review of that species has not started.

Click **#**, **Last seen**, a verdict or **To do** to sort the species. The footer names the
reviewer the app is recording verdicts under.

Recordings from every `source` (AudioMoth, wildlife camera, one-off) are reviewed alike. The
recording-effort chart counts only the sources the [multi-source audio guide](multi-source-audio.md#what-differs-by-source) marks as
comparable.

### Species page

The species page has:

- the species' name and photo,
- conservation status,
- locations at which it was detected,
- the review progress for each detector (details in the precision estimation guide's
  [What the page shows](precision-estimation.md#what-the-page-shows) section),
- charts by hour of day and over time,
- the species reference calls panel,
- and the audio clips.

![The top of a species page: the photo with its credit, the conservation badge, the detection line, one progress row per detector with its tally and its "more needed" line, and the per-location counts.](images/review-app/02-species-header.png)

![The clip controls on a species page: the eight mode buttons with Random pressed, the clips-per-page menu, the draw from menu, and the line saying how many clips are still to review.](images/review-app/02b-mode-buttons.png)

A **mode** button above the clips chooses which are shown:

| Mode                  | What it shows                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Random**            | The clips to achieve the precision estimate. A species page opens in this mode.<br>The next clips of the species' [preset random order](precision-estimation.md#the-preset-order) that have no verdict recorded yet. Give every one it shows a verdict, then press next clips. <br>The line under its controls says how many clips the precision estimate still needs.<br>When a detector's precision estimate is finished a pop-up says so; Keep going carries on. If another detector still needs clips, the pop-up names it and offers to continue with that detector's clips alone. About one clip in twenty is a [blind re-listen](precision-estimation.md#checking-the-reviewer-the-blind-re-listen). |
| **Top** *detector*    | That detector's highest-scoring clips. A ranked list, so it does not feed the precision estimate.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Lowest** *detector* | That detector's lowest-scoring clips, where the doubtful detections sit. A ranked list, so it does not feed the precision estimate.                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **All**               | Every clip in time order, a page at a time.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

The menu beside the buttons sets how many clips are shown at a time: 3, 5, 10 or 20 (the
default).

Top and Lowest are chosen from the detector's 500 highest or lowest scores and kept
at least 10 minutes apart at each location where there are enough of them, so the list is not
one calling bout.

## Verdicts

Each clip has five verdict buttons. A press saves at once, and pressing another changes the
verdict. Every change is kept in the clip's **history**, a list that opens under the clip.

| Button | Meaning |
|---|---|
| **accept** | The species named is calling in this clip and you are sure of the ID. |
| **likely** | Sounds right but you are not certain. Still a positive ID, so it counts with accept. |
| **uncertain** | You cannot say either way. The clip stays open for another listen or a second opinion. |
| **reject** | Not this species, or so faint you would be guessing. If you know what it really is, mark it on the other species listed for this window, or add it with + add species. |
| **not-reviewed** | Clears your verdict so the clip is unreviewed again. Notes and annotations stay. |

- **A faint call** that you can identify gets accept or likely, with the annotation *Distant*.
  If it is so faint you would be guessing, reject it.

- **A clip with no animal in it is a reject.** The detection is "not this species". Recording
  what is heard (wind, a vehicle, silence etc) from the annotate menu is optional: do it when
  it is useful to you.

- **uncertain is an answer**, saved like any other verdict. The *Uncertain* status filter lists
  such clips for another listen.

If a save fails because the connection dropped or the server had an error, the page tries once
more after five seconds, then says so and leaves the clip showing the verdict the server holds.

## What a clip shows

Each clip has

- a spectrogram player,
- the deployment,
- file and time,
- a time-of-day badge,
- a verdict line for each detector that flagged it,
- a **link** that copies the clip's own address to send to someone,
- the history,
- the annotate menu
- and a remarks box.

![One clip on a species page: the play button and time, the ‹ › context buttons, the file and time line, the dawn badge with its minutes from sunrise, the spectrogram with the detection window marked by two lines and the ruler bars under it, then the species name and the BirdNET 2.4 badge with its score, the five verdict buttons with likely pressed, the BirdNET 3.0 and Perch rows below it with their counts tags, the link and history controls, and the annotate menu and remarks box.](images/review-app/03-one-clip.png)

**Badges and scores.** Each verdict line has a coloured badge naming the detector: BirdNET 2.4,
BirdNET 3.0, VicFrogNET, Perch, or Human for a species a reviewer added. The clip's first line
also starts with the species name. Both BirdNET models and VicFrogNET show their score as a
percentage. Each detector has its own scale, so do not compare one detector's percentage with
another's. Perch shows none: its results keep only windows scoring 0.999 or more, on a scale
that is not a calibrated confidence, so every score would read as 100%.

**One clip per window.** Where another detector also found the clip's species in the same
window or an overlapping one, the detections are merged into one clip: each further detection
is a verdict line under the main clip, with its badge and score, rather than a clip of its own.
Each line is still its detector's review (see [Multi-species clip review](#multi-species-clip-review)): a verdict on one line
leaves the others as they are, and a line left blank is presented as its own clip later.

### Spectrograms

A spectrogram is a picture of the sound: time runs left to right, frequency (pitch) runs
bottom to top, and brighter means louder at that pitch.

Every player uses one time scale, so a 5 s clip is wider than a 3 s one. A clip plays the
detector's window with one second of padding each side that the detector did not score. A thin
line marks where padding meets the scored window, and a call heard only in the padding is not
the detection. Under the picture a ruler shows seconds, with a bar over the scored window and a
bar for each overlapping window of the other length (3 s or 5 s).

**‹** and **›** beside the play button load the previous or next stretch of the same
recording, whether or not anything was detected there. While the player is off the detection's
own window the verdicts, annotations and rows are locked, and **⟲ detection** returns to it.
The part of each new view that was already played is marked. A bar that ran off the edge of the
detection's view is carried on in the new view.

![A clip after pressing ›: the status line reads "context +1 · 5.0–10.0 s — verdicts paused" with the ⟲ detection button, the spectrogram marks the part already played, and the verdict buttons are greyed out.](images/review-app/08-off-window.png)

### Time of day

A badge gives the part of the day (dawn, day, dusk or night, with civil twilight as dawn and
dusk) and how long before or after sunrise or sunset the clip was recorded. It is worked out
from the recorder's position and the recording's own time zone, and is left off when either is
missing.

The species page's **By hour** chart is in local time and colours each bar by how light the sky
was: dark blue for night through grey to yellow for day. A bar is stacked, darkest at the
bottom (under it, a grey block for detections with no position or time zone), so an hour that
is dark in winter and light in summer shows a blue block under a yellow one.

![The species page's By hour chart: bars at the hours the species was detected, stacked in the light-of-sky colours, with the night-to-day gradient key beneath.](images/review-app/09-by-hour.png)

### Reference calls

The panel above the clips plays reference calls for the species, with a numbered button for
each when there is more than one. It stays in view while the page scrolls. A species with no
reference calls has no panel, which is every species until the owner's pipeline has fetched
them (fetching and choosing them is in the [reference calls guide](reference-calls.md)).

![The reference-call panel while the page is scrolled down to the clips: it stays at the top of the window, with the play button, the five numbered call buttons, the recordist's credit, the Xeno-canto id and licence, the src link and the report link.](images/review-app/06-reference-panel.png)

Each call shows its credit and licence with a link to the source recording. Clicking a species
name on a row under a clip opens that species' reference calls over the page, and **Listen to
another species**, below the panel, does the same for any species in the results. Neither
records anything.

### Advisory banner

A species page can show a "Heads-up" note for a species that is easily mistaken for another. It
is guidance only. The notes are written by the site, as the review app installation guide's
[The data it expects](review-app-install.md#the-data-it-expects) section says.

![A species page's header with the Heads-up banner: the tag, then one sentence of guidance about a known confusion, sitting between the detector progress rows and the per-location counts.](images/review-app/12-advisory-banner.png)

## Multi-species clip review

Under each clip, **other species in this window** lists every other detection in the same few
seconds, each with its own verdict buttons, so one listen can settle them all. There are two
kinds of row.

- **Same-window rows:** other species found in exactly the clip's window. BirdNET 2.4,
  BirdNET 3.0 and VicFrogNET all use 3 s windows on the same grid (see the [detectors guide](detectors.md#analysis-windows--grids)).

- **Cross-grid rows:** detections from a detector with the other window length (3 s against
  Perch's 5 s) whose window overlaps the clip's.

The clip's own species found by another detector is not a row here: it is a verdict line on the
clip (see [What a clip shows](#what-a-clip-shows)).

![The same clip with its other-species rows open: the clip's own BirdNET 2.4 line starting with the species name, the BirdNET 3.0 and Perch rows for the same species carrying the counts tag, and under "5 other species in this window" three Perch rows, one without the counts tag and two with it, a Laughing Kookaburra row a reviewer added, with the Human badge and accept pressed, and an Eastern Yellow Robin row struck through and tagged withdrawn after a reject, each with its own verdict buttons, and the add species button.](images/review-app/04-multi-species.png)

**Every row is reviewable.** A verdict on any row counts for that row's species and detector
(details in step 3 of the precision estimation guide's
[How to review so the precision estimate can be reported](precision-estimation.md#how-to-review-so-the-precision-estimate-can-be-reported) section).

**Rejecting a cross-grid row.** Hearing the call anywhere in the overlap is enough to accept
it, so accept, likely and uncertain are always available. A reject says the species is absent
from the row's whole window, so reject is enabled only once the clip has played all of it.
Step **‹ ›** until you have, and the button unlocks until the page reloads.

The other detections rows can be collapsed, and a tick box above the clips sets whether they
start open. When a clip overlaps two or three windows of the other length, each row and
verdict line is marked **L**, **M** or **R** for its bar under the spectrogram, and a verdict
line whose window runs past the clip's audio carries the same reject lock as a cross-grid row.

## Add species

A species you hear that no detector listed is recorded with **+ add species**, the last line
under every clip.

- **Entering it.** Type a name and press accept, likely or uncertain, which saves it. The box
  suggests every species in the results, by common and scientific name. A name not in the list
  is kept exactly as typed. The entry line has no reject, since adding a species says it is
  present.

- **Afterwards** the species is a row under the clip with a **Human** badge, no score and all
  five buttons. It is counted on the index and listed on its species page (in All only: it
  has no place in a detector's order), where it has a **Human** line in the review progress.
  That line gives the verdict counts only: an added species has no precision calculation,
  since it is not a detector's output.

- **Withdrawing.** If you set a row you added to reject, it is withdrawn: it stays under its
  clip, greyed, and counts nowhere. Any other verdict from you restores it. A reject from a
  different reviewer is a disagreement and withdraws nothing.

![A clip with its own BirdNET 2.4, BirdNET 3.0 and Perch rows, then under "other species in this window" two rows a reviewer added: Laughing Kookaburra with the Human badge and an accept verdict, and Eastern Yellow Robin greyed out and tagged withdrawn after its creator pressed reject, with the add species button at the foot.](images/review-app/13-added-species.png)

- **A species already listed for the window is refused**, and the page points at its row.

## Annotations

Annotations describe the clip, not the species. They never change the verdict.
The **annotate** menu under each clip adds one, the ones set show as chips, and clicking a chip
removes it. Each change saves at once.

- **heard**, other sounds in the clip: unidentified frog or insect; other bird; chainsaw;
  vehicle; train; gunshot; aircraft; other machinery; human voice; domestic or farm animal;
  wind; rain; other noise; radio.

- **clip**, how well the call can be heard: *Distant* marks a call that was identifiable, and
  keeps its verdict, but is a poor recording to share or train on. *Silent* marks a clip with
  nothing audible.

- **⚑ follow-up**: a flag to come back to the clip. The *⚑ Flagged* status filter lists them.

### Remarks

The remarks box holds one note on the clip, edited in place. It saves when you leave the box or
press Enter. A 💬 beside the verdict buttons marks a clip that has a note. History records the
changes to the remarks.

### Report a reference clip

Every reference panel has a **report** link for the call it is playing. Tick any of nine
reasons (wrong species, species doubtful, silent, noise swamps the call, other species
dominate, mimicry, not the call heard here, too short, too loud or distorted) or write a
comment. A report is about the reference call and changes nothing by itself. It goes to the
owner, who replaces or pins the call and marks the report handled (details in the review app
operating guide's [The Storage page](review-app-operating.md#the-storage-page) section).

## Finding clips again

The **All** mode has filters for coming back to clips:

- **Status:** a verdict, *Not reviewed*, or *⚑ Flagged* (clips marked for follow-up).
  *Uncertain* lists the clips left for another listen.

- **Comment:** text to find in the remarks. A single `*` finds every clip that has a remark.
- **By:** whose verdicts the filters read (see [Cross-reviewer view](#cross-reviewer-view)).

Random has no filters: it serves clips without a verdict only.

## Cross-reviewer view

**Who is a reviewer.** Unless the app is set up with Cloudflare Access, everyone who opens it
is recorded as the one reviewer it was started with (details in the review app installation
guide's [Reviewer identity](review-app-install.md#reviewer-identity) section; adding people is the `BUSHCHORUS_REVIEWERS` setting under
its [Configuration](review-app-install.md#configuration) section).

Each reviewer sees their own verdicts, so a first look at a clip is not influenced by anyone
else's. Once a second reviewer has saved something, these controls appear:

- **Also show verdicts by** (above the clips): nobody, one reviewer, or all. Off by default.
  Each other reviewer's verdict then shows beside the buttons as a badge with their name,
  verdict, flag and note.
- **By** (among the All-mode filters): makes the status and comment filters read another
  reviewer's verdicts, for working through their flags.

- **Confirm** (on a badge): records the same verdict as your own. It is a second opinion,
  counted in your own precision estimates. Notes and annotations are not copied. To disagree,
  press a different verdict.

![A clip with "also show verdicts by" set to all reviewers: under the reader's own verdict buttons sits another reviewer's badge with their name and verdict, and its confirm button.](images/review-app/05-cross-reviewer.png)

The counts on the species page and index are your own. The owner's Storage page shows a
progress that counts every reviewer's verdicts.

## About page

The **About page** lists the detectors and the sources of the reference material, with
citations, and links to the software's code and website.

## The owner's Storage page

The owner (the reviewer the app is set up with) also sees a **Storage** page for managing the
deployments, backing up the verdicts and handling reports on reference clips. It is described
in the review app operating guide's [The Storage page](review-app-operating.md#the-storage-page) section.

## Screen readers

Each chart also carries a hidden table of its figures for a screen reader, built from the same
data the chart is drawn from. The verdict buttons announce their pressed state, icon-only
controls have spoken names, the symbol column headers on the species list speak their verdict,
and the message that confirms a save or reports an error is read out. The spectrogram has no
text equivalent. The state a reader needs for stepping (reject locked until the whole window
is heard, the way back to the detection window) is on the controls.
