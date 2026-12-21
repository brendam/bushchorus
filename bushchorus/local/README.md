# local/

This installation's own material, laid out as the code tree beside it is. Git ignores
everything here except this file, so a clone and your site stay separate; set
`BUSHCHORUS_LOCAL_DIR` to keep the folder somewhere else.

| Path | What it holds | Written by |
| --- | --- | --- |
| `deployments.local.toml` | your towns and deployment folders (copy `../deployments.example.toml`) | you |
| `profiles/<site>.toml` | a species-list profile per site (copy `../profiles/example-site.toml`) | you |
| `models/perch/` | the Perch tables built for your sites: `allowlist.txt`, `species_class.csv`, `species_common.csv`, `advisories.csv`, `reference_rejects.csv` | the pipeline; the last two by hand |
| `results/`, `reports/`, `clips/` | the pipeline's outputs: detection stores, tables, photos and reference calls | the pipeline |
| `backups/` | snapshots of the review store | the review app |
| `webapp/templates/site/known-traps.html` | the entries of the help page's Known traps section | you |
| `webapp/deploy/compose.local.yml`, `deploy.local.env` | the deploy settings for your Docker host | you |
| `private-strings.local.txt` | strings the identity test checks no shipped file contains, one per line | you |
| `reference-rejects/` | reference recordings the audio check refused | the pipeline |

The review app's image copies the registry, the three `models/perch/` tables it reads and
the known-traps page from here, and the compose file mounts `results/`, `reports/` and
`clips/` into the container at the same paths under `/app/bushchorus/local/`.
