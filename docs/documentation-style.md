# Documentation style

This guide is for anyone adding to or changing a guide in this folder.

## Target audience

- Write for someone using the project for the first time. They want to try it, see it work,
  and change things later.
- The path to trying it comes first. Reference material, settings and operating an instance
  come after it, or in their own guide. The review app installation guide covers running and
  configuring; the review app operating guide covers backups, builds and checks; the review app
  maintainers' guide covers how the app is built.
- Say early what the reader does not need: "Nothing here needs setting to try the app."
- A guide longer than a screen opens with a contents list under a `## Contents` heading, one
  section per item with a few words on what it holds, the first-time path first.
- All guides live in `docs/`. A folder's README is a short list of links to them.
- A quirk of one person's data stays out of the shipped docs. Document only what the
  shipped code can produce. A measurement made on one computer may stay, with the computer
  named.

## Topics in one guide

- A fact is explained in full in one guide. Every other place gives one sentence and a link
  to that guide's section.
- Before cutting a repeat, measure it: grep the names involved across the shipped docs and
  list where each is explained, not where it is mentioned. A mention with a link is fine.

## Sentences

- Plain sentences, one fact each. Say what the reader does.
- Say what the reader sees, in plain verbs: "the two detections are merged into one clip",
  not what the code does with them. A paragraph that states a rule and then restates it
  from the other side keeps the first statement.
- No editorialising. Phrases that have been cut: "stated plainly", "stands for", "X is a
  different thing", "the thing to look for", "Two things matter", "That is why", "In short",
  "For scale:", "Read this first:", "and both matter", "on purpose".
- No "X, not Y" and no "X, never Y". State what is true. When a reader would otherwise assume
  the negated half, give it its own sentence.
- No sentence split in two by a dash. A dash is fine as the separator after a code term in an
  option list.
- No "we", no "actually", no "by hand", no capitals for emphasis, no stacked "never"s.
- Renaming a heading changes its anchor, so grep for links to it first.
- Bold is for a label that opens a list item or a paragraph, a term being defined, or a
  sentence the reader must not miss, such as "You do not need a NAS to use the review app."

## Terms

- "detector profile" (`birds`, `frogs`, `birdnet3`, `perch`) and "site profile"
  (`profiles/<site>.toml`), never bare "profile". The `--profile` flag names a detector
  profile; the site side is `--site-profile`.
- The models are "BirdNET 2.4" and "BirdNET 3.0", without a "v". Use "BirdNET" alone only for
  what both share. A table of detectors gives the model first and the detector profile beside
  it.
- "site" is a property or reserve. "location" is one place within it where a recorder sits, and
  its folder's name. "deployment" is a location's folder and its settings entry, holding every
  visit's recordings. None of the three means one recorder out for one period.
- "position" for coordinates.
- Reviewers review and give a verdict. "Judge" is out of reader-facing text.
- "the owner" is the reviewer the app is set up with. "the local settings file" is
  `deployments.local.toml`. "the verdict database" is `reviews.sqlite`. Name a file by its
  name, `compose.yml`, rather than by a role such as "the stack file".
- A value the reader replaces is a placeholder, written `<in angle brackets>`, and the guide
  says what happens when one is left in place.

## Links

- Link text says what the thing is: "the [environment guide](environment.md)", never the bare
  file name, a bare product name or a bare DOI. In a reference list the address stands at the
  end of the entry as itself.
- A link to a section is framed by its guide: "the data organisation guide's
  [Positions](data-organization.md#positions) section".
- Link to a vendor's own instructions rather than reproducing them, and only after reading
  the page and confirming it covers the step. Synology's help pages render only in a browser.
- Detail belongs in the guide that contains the topic, and a getting-started step keeps one or
  two sentences and a link.

## Commands, examples and tables

- One command per code block, each with a sentence saying what it does.
- An example sits indented under the step it belongs to and shows every key the text names.
- A guide with commands gives the activate-and-change-folder lines once, before its first
  command. A guide whose steps are followed on separate days, such as getting-started, repeats
  them at each step.
- A table says what kind of thing its rows are. The web app's settings table opens with
  "Every setting below is an environment variable" and says how to set them.
- A fact about one setting goes in that setting's table row.
- Group a long table with a bold label row, `| **In the container only** | | |`, rather than
  subheadings, which render too large. A Markdown table cannot merge cells.

## Layout

- A sentence that lists things with commas is a candidate for a bullet list, one item per
  thing. Prose is kept where the items are few and short.
- A preview that keeps line breaks, such as the VS Code preview or Obsidian with strict line
  breaks on, renders each source line as a line. Wrap by rendered width: a link's URL takes
  source width but renders as its text. Never split a link's text across lines, and never leave
  a short line before or after a long link.
- Keep the hard wrap at about 95 rendered characters. A line that holds a long URL may run
  longer in the source.
- `tools/doc-linkcheck.py` checks every shipped Markdown file's links and anchors, and
  `markdownlint-cli2` checks the rest.
