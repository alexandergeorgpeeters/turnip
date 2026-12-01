# Running the pipeline

> **What this is:** the commands for every stage, resuming, progress, runtime and memory expectations.
> **Read this when:** you launch or resume a run, or need to know whether a change requires deleting a cache.

## Commands

```
python scripts/run_pipeline.py --stage all
```

Or stage by stage (each stage is also runnable as `python -m transport.<module>`):

```
python scripts/run_pipeline.py --stage country_list
python scripts/run_pipeline.py --stage journey       # resumable; see "Runtime and memory" below
python scripts/run_pipeline.py --stage journey --workers 4  # optional, parallel by origin country
python scripts/run_pipeline.py --stage postprocess
```

Role-specific legs (method: [../explanation/role-legs.md](../explanation/role-legs.md)):

```
python scripts/run_pipeline.py --stage points                            # rasters -> the two small CSVs (~5 min; needs requirements-raster.txt)
python scripts/run_pipeline.py --stage journey --legs roles --workers 2  # one class (the default): 210,945 journeys, live tqdm bar
python scripts/run_pipeline.py --stage journey --legs roles --product-class all --workers 4   # all 6 classes: 6 x 210,945 journeys
python scripts/run_pipeline.py --stage postprocess --legs roles --product-class all          # -> data/output/transport_distances_by_role.csv (all classes appended)
python scripts/check_journey_progress.py --legs roles                    # progress from a second terminal
python scripts/plot_role_points_figure.py [--preset in_br_ng]            # docs/figures/role_points_*.png (+ .svg)
python scripts/plot_product_journey_figure.py --journey all             # docs/figures/*_journey_*.png (+ .svg)
python scripts/plot_product_class_comparison_figure.py --pair all        # docs/figures/product_classes_*.png (+ .svg)
```

Per-crop cultivation (optional, big - see [../explanation/role-legs.md](../explanation/role-legs.md) for the sizes and the
estimate; one cultivation point per country **and crop** instead of one
all-crops point, so every cultivation-origin leg is routed per crop):

```
python scripts/spike_cultivation_by_crop_diagnostic.py                   # minutes: how many (country, crop) pairs are real vs centroid fallback
python scripts/compute_cultivation_by_crop.py                            # hours: 173 crops x 246 countries -> cultivation_points_by_crop.csv (+ within-country table)
python scripts/run_pipeline.py --stage journey --legs roles --cultivation by-crop --crops coffee --workers 4   # smoke test, one crop
python scripts/run_pipeline.py --stage journey --legs roles --cultivation by-crop --workers 8                  # all crops - sharded per origin country, resumable
python scripts/run_pipeline.py --stage postprocess --legs roles --cultivation by-crop   # -> data/output/transport_distances_by_role_crop/<crop>.csv
python scripts/check_journey_progress.py --legs roles --cultivation by-crop            # checkpointed pairs per run, from a second terminal
```

Product classes (see [../explanation/generalized-cost.md](../explanation/generalized-cost.md)) — all 6 `PRODUCT_CLASSES` share the
SAME real-km combined graph; each class's generalized cost factors are
applied to it in memory (seconds), so there's no extra multi-minute build
per class, just the one shared ~10-12 min cold build the first time you run
anything at all:

```
python scripts/spike_product_class_check.py                                 # builds all 6 graphs, compares routing on a few real pairs
python scripts/run_pipeline.py --stage journey --product-class all --workers 8   # all 6 classes, live tqdm bar per class
python scripts/run_pipeline.py --stage postprocess --product-class all           # -> data/output/transport_distances_by_class.csv
```

**The v1.0 run** (centroid legs and role legs, all six classes, so everything in one go; the release steps are in [releasing.md](releasing.md)):

```
New-Item -ItemType Directory -Force data/raw/old_checkpoints; Move-Item data/raw/journeys_* data/raw/old_checkpoints/   # PowerShell: old checkpoints aside
python scripts/run_pipeline.py --stage journey --legs all --product-class all --workers 4
python scripts/run_pipeline.py --stage postprocess --legs all --product-class all
```

(`--no-resume` does not empty an existing checkpoint, it appends to it, so moving the old files aside is the clean start; an interrupted run is then resumed by repeating the same command.) A postprocess with `--legs roles` and a single class rewrites `transport_distances_by_role.csv` with only that class: use `--product-class all` for the full file.

`journey` is resumable — it checkpoints every pair to
`data/raw/journeys_pairs_<class>.jsonl` (one file per product class; `journeys_role_pairs_<class>.jsonl` for role legs) as it goes, and skips already-computed pairs
on restart (`--no-resume` to force a clean recompute). The checkpoint's
schema isn't versioned — if `journey.py`'s output shape changes, back
up/remove the checkpoint first rather than resuming into a
mismatched format. **Move the per-class checkpoints aside after any cost-model change** - resuming would keep the old costs and routes. A checkpoint started since this check exists has a sidecar `<checkpoint>.meta.json` with the fingerprint of the cost numbers it was built with, and resuming it with other numbers stops with an error; an older checkpoint has none and only prints a warning.

`--params data/params/candidate_a.csv` runs the pipeline under an alternative cost parameter set (a CSV of the keys it changes, applied over `data/params/cost_parameters.csv`). It writes the same checkpoint and output files as a default run, so move those aside first; the check above refuses to mix the two.

Progress shows live as a `tqdm` bar (pair-level, with ETA, whether running
sequentially or with `--workers`) in whichever terminal you run it in. To
check progress from elsewhere — a second terminal, or after the run has
finished — `python scripts/check_journey_progress.py` reports how many
unique pairs are checkpointed so far and, once a run completes,
`data/raw/journey_run_stats.json` (elapsed time, pairs computed, worker
count, cost and parameter fingerprints) written by `journey.compute_all_journeys` at the end.

## Runtime and memory

The full 30,135-unordered-pair matrix (one product class) originally took **~3 hours serial**. After the
efficiency work (see [../decisions/0001-shared-real-km-graph-cache.md](../decisions/0001-shared-real-km-graph-cache.md)) a full run takes **minutes**: measured
**6.6 min with `--workers 2`** on the current graph (~3.4 min with 8 workers
on the earlier, smaller one). These figures are for one class. The v1.0 run (centroid and role legs, all six classes, 4 workers, 2026-10-13) took about 2 hours in total: 3-14 minutes per class for the centroid matrix (the first includes the cold graph build) and 7-12 minutes per class for the role legs.

Current graph, measured by `scripts/spike_graph_scale_check.py`:

- **Cold graph build**: ~260 s, one-time; cached afterward
  (`data/raw/combined_graph_cache.pkl`, ~78 MB, loads in a few seconds).
  Delete the cache after any change to the port/airport selection or a
  `scgraph` dataset version - it is not auto-invalidated. Changing a
  generalized-cost parameter (`data/params/cost_parameters.csv`)
  does NOT require deleting it - cost factors are applied in memory on top
  of this cached real-km graph, not baked into it.
- **First shortest-path tree per origin**: ~2-3 s (x ~245 origins is what
  scales the full run).
- **Memory per process**: ~1.3-1.4 GB, flat over a run. Each `--workers`
  worker holds its own graph copy: budget `workers x ~1.4 GB` free RAM.

**Run `scripts/spike_graph_scale_check.py` after any change to which
ports/airports enter the graph, before a full run.** Build time and memory
alone are not enough: a single complete air graph over ~5,280 airports built
fine but made every per-origin tree take ~67 s (a ~1.5 h run), which only
showed up in the per-origin timing this script reports.
