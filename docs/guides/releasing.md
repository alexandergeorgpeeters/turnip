# Releasing and reproducing a version

> **What this is:** what a release is here, the version rule, the checklist to cut one, and how to recalculate an old version.
> **Read this when:** you finish a run you want to keep, change anything that moves a number, or must reproduce a result from an older version.

## What a release is

A **git tag** (`v1.0.0`, one commit, never moved) plus a **GitHub Release** page that carries what git should not: the centroid result file, a snapshot of the downloaded inputs, the dataset README and the manifest. The role file is too large for a release asset; it lives only on Zenodo, and the release notes link the DOI. The tag freezes code, cost parameters and curated inputs; the release freezes the rest.

| Ingredient | Where it is frozen |
|---|---|
| Code, `data/params/cost_parameters.csv`, ferry routes, river whitelist, role points | the tag |
| Python packages | `requirements-lock.txt` in the tag (`scgraph` pinned) |
| World Port Index, OurAirports, UN/LOCODE (live downloads, no version) | `inputs_v<version>.zip` in the release |
| the built graph (`combined_graph_cache.pkl`) and the waterway geojson | `private/` of the bundle, kept on ILVO storage (OpenStreetMap and HydroSHEDS terms, [data-licences](../reference/data-licences.md)) |
| what was run with what | `MANIFEST.json`: commit, parameter / cost / network fingerprints, versions, sha256 of every file |
| the role file as a citable dataset | a **Zenodo** record (DOI): the role CSV, the dataset README (`release/README.md`, rendered to `README_v<version>.md` and `.pdf`) and the manifest |

## The version rule

`MAJOR.MINOR.PATCH`, one source: `__version__` in `src/turnip/__init__.py` (`pyproject.toml` reads it).

| Bump | When | Example |
|---|---|---|
| MAJOR | the method changes | new cost structure, new definition of a role point |
| MINOR | **any output number can change** | a parameter, a hub, a ferry link, a new input edition, a new class |
| PATCH | results are identical | docs, refactor, webapp, a new column that does not alter existing ones |

Never move or reuse a tag: a mistake in `v1.0.0` becomes `v1.0.1` or `v1.1.0`. Every checkpoint sidecar and `journey_run_stats.json` records `model_version` and the network fingerprint, so `scripts/build_release.py` can refuse a mix of old and new checkpoints.

## Cut a release

1. Change the model, bump `__version__`, add the entry to [CHANGELOG.md](../../CHANGELOG.md), `python -m pytest -q`, commit.
2. Run the full run (long; you start it, [running.md](running.md)). Move the old checkpoints aside first (`--no-resume` appends, it does not empty them):
   ```
   New-Item -ItemType Directory -Force data/raw/old_checkpoints; Move-Item data/raw/journeys_* data/raw/old_checkpoints/
   python scripts/run_pipeline.py --stage journey --legs all --product-class all --workers 4
   python scripts/run_pipeline.py --stage postprocess --legs all --product-class all
   ```
3. Score it: `python scripts/validate_model.py` and `python scripts/validate_reference.py`; put the numbers in the changelog entry; commit the regenerated `data/output/transport_distances_by_class.csv` and the changelog.
4. `python scripts/build_release.py --version 1.1.0 --doi 10.5281/zenodo.<n>` verifies and writes `data/release/v1.1.0/`, including the dataset README (Markdown, and a PDF when pandoc and Chrome/Edge are found). It fails, naming the cause, on a dirty tree, an incomplete checkpoint, a checkpoint written by another model version, or a fingerprint that is not the current one. A resumed run keeps the old sidecars, so after a version bump the checkpoints must be rebuilt (step 2), even if only postprocess changed. Reserve the DOI on Zenodo first (step 6); without `--doi` the README says "to be assigned".
5. Tag and publish (outward-facing, so by hand):
   ```
   git tag -a v1.1.0 -m "TURNIP v1.1.0"
   git push origin main v1.1.0
   gh release create v1.1.0 data/release/v1.1.0/transport_distances_by_class_v1.1.0.csv.gz data/release/v1.1.0/*.zip data/release/v1.1.0/README_v1.1.0.* data/release/v1.1.0/MANIFEST.json --title "TURNIP v1.1.0" --notes-file <notes>
   ```
   Never upload `private/`; copy it to ILVO storage under the version name.
6. **Publish on Zenodo** (by hand): New upload -> Dataset; reserve the DOI first and rebuild with `--doi` (step 4). Upload `transport_distances_by_role_v<version>.csv.gz`, `README_v<version>.pdf`, `README_v<version>.md` and `MANIFEST.json`, and fill the form from [release/zenodo_metadata.md](../../release/zenodo_metadata.md). For the next version use "New version" on the same record, so all versions share one concept DOI.

## Recalculate an old version

Use a second working copy of the tag, so `main` stays as it is:

```
git worktree add ../transport-v1.0.0 v1.0.0
cd ../transport-v1.0.0
python -m venv .venv && .venv/Scripts/activate
pip install -r requirements-lock.txt && pip install -e .
```

Then put the inputs where the tag expects them: unzip `inputs_v1.0.0.zip` into `data/external/` and, to skip the 10-12 minute graph build and every download, copy `private/combined_graph_cache.pkl` to `data/raw/combined_graph_cache.pkl` (and the waterway geojson into `data/external/extracted/`). Without the private bundle the graph is rebuilt from `scgraph` and HydroRIVERS v1.0 (fixed editions), which is slower and depends on those downloads still existing.

Run the same command as the release, or a few origins only, and check against the released file:

```
python scripts/compare_outputs.py transport_distances_by_class_v1.0.0.csv.gz data/output/transport_distances_by_class.csv
```

It exits 0 when no km, cost or mode sequence differs beyond the tolerance. The same command between two versions is how you see what a change did.

## History sweep before the repository goes public

Gitignoring a file does not remove it from earlier commits. Sweep of all 37 commits (2026-10-13):

| Finding | Where in history | Severity |
|---|---|---|
| Reference distances transcribed from PEFCR Feed / FeedPrint / AFP7, and the per-lane report derived from them | `data/validation/reference_distances.csv`, `reference_last_report.csv`; commits `ff683bd`, `c82261f` | licence not confirmed (AFP7), now untracked |
| Ecobalyse transport distances and the diff report against them | `data/external/transports.json`, `data/raw/ecobalyse_diff_report.csv`; added in `ecc8dc9`, removed in `442f49f` | low: the Ecobalyse repositories list an MIT licence, the file itself is unconfirmed |
| Local path with the Windows user name in the lock file | `requirements-lock.txt`, every commit (the `-e c:\users\...` line; removed in the working tree) | personal detail, and it breaks `pip install -r` elsewhere |
| Author metadata: the ILVO e-mail address in all commits, a laptop host name in one (`2d6d970`) | commit headers | personal detail that becomes public with the repository |
| Old result CSVs, up to 44 MB each | `data/output/*` | size only (pack is 76 MiB), not a licence issue |
| Secrets, tokens, e-mail addresses in files; PDFs, spreadsheets, zips or rasters | none found | clean |

**Done (2026-10-13, before `v1.0.0` was tagged):** the history was rewritten and force-pushed. The four paths, the lock-file path and the host-name commit are not in any reachable commit (checked 2026-12-01 with `git grep` over `git rev-list --all`). The old commits survive only as unreachable objects in older local clones; a push never sends them. If they were ever pushed to GitHub, ask GitHub support to purge cached views before going public. Commits authored as `alexanderpeeters` are merged under one name by `.mailmap` (no rewrite).

## Open before the repository goes public

- Confirm the copyright holder in `CITATION.cff` and the README (done: Alexander Peeters, ILVO), and the open items in [data-licences](../reference/data-licences.md).
- History cleanup: done (above).
