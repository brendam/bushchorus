Perch 2.0 — species lists and curated tables
============================================

Perch 2.0 scores 14,795 classes from all over the world and has no filter by place or
season. Without a species list it reports species from every continent. allowlist.txt below
is that list. perch_infer.py applies it while it analyses a recording, before the result file
is written, so a rebuilt list applies only to recordings analysed after it
(docs/environment.md, section "Perch 2.0 (third detector)").

Several tables here are shared by all three detectors and the review app, not only Perch.

Built lists (regenerate, do not edit). scripts/perch_build_allowlist.py writes them from the
position and sources in profiles/<site>.toml. A fresh copy has perch_classes.txt only, and
the first build writes the other two:

  allowlist.txt        The species perch_infer.py may report. Birds, frogs,
                       mammals, reptiles and feral animals: (species recorded near the
                       site at or above a count floor, plus BirdNET's list for the
                       position, plus the VicFrogNET species,
                       plus the curated file) kept where Perch has a class of that name.
                       One scientific name per line, "#" starts a comment. When the file
                       is absent, or none of its names match a Perch class, Perch reports
                       every species.
  unmatched_names.txt  Source names that matched no Perch class, grouped by source. The
                       worklist for profiles/name_aliases.txt.
  perch_classes.txt    Perch's 14,795 class labels (198 name a sound, not a species),
                       written from the model on each build. The builder's --dry-run
                       reads it in place of loading the model.

Built tables (regenerate, do not edit):

  species_class.csv    scientific_name,class (bird, frog, mammal or other). The review app
                       reads it to sort species into its class tabs, and the reference-call
                       audition reads it to choose a detector. Written by
                       scripts/build_species_class.py, which applies class_overrides.csv
                       as it writes the file.
  species_common.csv   Common names by scientific name, for species a detection store
                       holds under the scientific name alone. Filled from the Atlas of
                       Living Australia by step10_conservation_status.py and from a
                       reference recording by step06_reference_calls.py.
                       common_overrides.csv wins over it.

Curated inputs (edit by hand):

  name_aliases.csv     perch_name,search_name. A Perch label mapped to the name Xeno-canto,
                       GBIF and the Atlas of Living Australia hold the species under. Read
                       by the reference-call fetcher, the conservation status step and the
                       repertoire survey. profiles/name_aliases.txt is the list builder's
                       equivalent, in the other direction.
  synonyms.csv         scientific_name,canonical_name. Names the detectors give one
                       species, mapped to one name, so the review app shows one page.
  class_overrides.csv  Corrections to species_class.csv. An edit takes effect when
                       scripts/build_species_class.py is run again.
  common_overrides.csv scientific_name,common_name. Common names that win over
                       species_common.csv and the name in a detection store.
  common_names_au.csv  The working table behind the Australian names in
                       common_overrides.csv. No script reads it.
  au_feral_canids.txt  Domestic and feral animals added to the allowlist. Occurrence records
                       under-count them near a property. Named by `curated` in the site
                       profile's [params]. scripts/build_species_class.py also reads it,
                       as a list of mammals.

Created per site (not in a fresh copy). Both hold one site's review decisions, and the code
reads a missing file as empty. Create each with its header row when you first need it:

  reference_rejects.csv
                       A reviewer's verdicts on reference recordings. A `reject` keeps a
                       recording out of every fetch and a `keep` pins it for its species
                       (docs/reference-calls.md, section "Reviewer verdicts"). Header:

                       scientific_name,source,id,verdict,reviewer,date,reason,clip_file,source_length_s

  advisories.csv       A short note for a species that is often confused with another,
                       shown as a banner on its page in the review app. The key is the
                       scientific name. The first row is a header and a line starting
                       with "#" is a comment. Header:

                       scientific_name,advisory

A fresh copy has neither built table: each is written at your site. Build the lists for your
own position (docs/getting-started.md, section 7), and build species_class.csv with
scripts/build_species_class.py once the detection stores exist. Until then the review app
shows every Perch species under Other. Until species_common.csv holds a name, a species with
no common name in its detection store or in common_overrides.csv is shown by its scientific
name.
