"""Bundle a finished run into a release folder (docs/guides/releasing.md).

    python scripts/build_release.py --version 1.0.0

No routing happens here: it verifies that the checkpoints and the two result CSVs on disk belong
to the current code, parameters and network, then writes data/release/v<version>/:

    transport_distances_by_class_v<version>.csv.gz   public
    transport_distances_by_role_v<version>.csv.gz    public
    inputs_v<version>.zip                            public-domain graph inputs (see data_sources.py)
    MANIFEST.json                                    versions, fingerprints, sha256 of every file, row counts
    private/                                         graph cache and the waterway geojson: NOT uploaded

It refuses (non-zero exit, nothing written) when the git tree has uncommitted changes to tracked
files, the version does not match transport.__version__, a checkpoint is incomplete, or a
checkpoint sidecar lacks, or disagrees with, the current cost / network fingerprint.
"""

import argparse
import csv
import gzip
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import transport  # noqa: E402
from transport import config, country_list, journey  # noqa: E402

REPO = Path(__file__).parents[1]
PUBLIC_INPUTS = (config.WORLD_PORT_INDEX_JSON, config.OURAIRPORTS_CSV, config.UNLOCODE_CSV)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_entry(path):
    path = Path(path)
    return {"name": path.name, "bytes": path.stat().st_size, "sha256": sha256(path)}


def relative_to_repo(path):
    """Repo-relative path for the manifest: it is published, an absolute path would carry the user name."""
    path = Path(path).resolve()
    try:
        return path.relative_to(REPO.resolve()).as_posix()
    except ValueError:
        return path.name


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()


def count_keys(jsonl_path):
    return len(journey._load_existing_keys(jsonl_path))


def check_checkpoint(jsonl_path, expected_pairs, cost_factors, network, errors):
    label = Path(jsonl_path).name
    if not Path(jsonl_path).exists():
        errors.append(f"{label}: missing")
        return
    done = count_keys(jsonl_path)
    if done != expected_pairs:
        errors.append(f"{label}: {done} pairs checkpointed, expected {expected_pairs}")
    meta_path = journey.checkpoint_meta_path(jsonl_path)
    if not meta_path.exists():
        errors.append(f"{label}: no {meta_path.name} sidecar (built before provenance was recorded: rerun it)")
        return
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("cost_fingerprint") != journey.cost_factors_fingerprint(cost_factors):
        errors.append(f"{label}: cost fingerprint {meta.get('cost_fingerprint')} != current "
                      f"{journey.cost_factors_fingerprint(cost_factors)}")
    if meta.get("network_fingerprint") != network:
        errors.append(f"{label}: network fingerprint missing or different from the current graph inputs")
    if meta.get("model_version") != transport.__version__:
        errors.append(f"{label}: built by model version {meta.get('model_version')}, code is {transport.__version__}")


def summarize_csv(path, class_column="product_class"):
    """(rows, {class: rows}, {class: no_path_rows}) streamed - the role file has ~1.45 M rows."""
    rows, per_class, undecidable = 0, {}, {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows += 1
            c = r[class_column]
            per_class[c] = per_class.get(c, 0) + 1
            if r["journey_undecidable_reason"]:
                undecidable[c] = undecidable.get(c, 0) + 1
    return rows, per_class, undecidable


def gzip_copy(src, dst):
    with open(src, "rb") as fin, gzip.GzipFile(dst, "wb", mtime=0) as fout:  # mtime=0: same bytes for same input
        shutil.copyfileobj(fin, fout, 1 << 20)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True, help="e.g. 1.0.0 - must equal transport.__version__")
    parser.add_argument("--out-dir", default=None, help="default data/release/v<version>")
    args = parser.parse_args()
    errors = []

    if args.version != transport.__version__:
        errors.append(f"--version {args.version} but transport.__version__ is {transport.__version__}")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    if dirty:
        errors.append("uncommitted changes to tracked files (commit first, the manifest records the commit):\n"
                      + "\n".join("    " + line for line in dirty.splitlines()[:15]))

    n = len(country_list.load_countries())
    network = journey._network_fingerprint()
    for cls, cost_factors in config.PRODUCT_CLASSES.items():
        check_checkpoint(config.CLASS_JOURNEYS_PAIRS_JSONL[cls], n * (n - 1) // 2, cost_factors, network, errors)
        check_checkpoint(config.CLASS_ROLE_JOURNEYS_PAIRS_JSONL[cls], len(config.ROLE_LEGS) * n * (n - 1),
                         cost_factors, network, errors)

    outputs = {"class": config.OUTPUT_CLASS_CSV, "role": config.OUTPUT_ROLE_CSV}
    n_classes = len(config.PRODUCT_CLASSES)
    expected_rows = {"class": n_classes * n * n, "role": n_classes * len(journey_role_pairs()) * n * n}
    summaries = {}
    for kind, path in outputs.items():
        if not path.exists():
            errors.append(f"{path.name}: missing - run --stage postprocess --legs all --product-class all")
            continue
        rows, per_class, undecidable = summarize_csv(path)
        summaries[kind] = {"rows": rows, "rows_per_class": per_class, "undecidable_rows_per_class": undecidable}
        if rows != expected_rows[kind]:
            errors.append(f"{path.name}: {rows} rows, expected {expected_rows[kind]}")
    for path in PUBLIC_INPUTS:
        if not path.exists():
            errors.append(f"input missing: {path} (python scripts/fetch_data.py)")
    if not config.COMBINED_GRAPH_CACHE_PKL.exists():
        errors.append(f"{config.COMBINED_GRAPH_CACHE_PKL.name}: missing - run any journey stage once")

    if errors:
        print("release NOT built:\n  - " + "\n  - ".join(errors), flush=True)
        sys.exit(1)

    out = Path(args.out_dir) if args.out_dir else config.DATA_DIR / "release" / f"v{args.version}"
    private = out / "private"
    private.mkdir(parents=True, exist_ok=True)
    v = args.version
    produced = []
    for kind, path in outputs.items():
        dst = out / f"transport_distances_by_{kind}_v{v}.csv.gz"
        print(f"compressing {path.name} -> {dst.name}", flush=True)
        gzip_copy(path, dst)
        produced.append(dst)
    inputs_zip = out / f"inputs_v{v}.zip"
    with zipfile.ZipFile(inputs_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for path in PUBLIC_INPUTS:
            z.write(path, path.name)
    produced.append(inputs_zip)

    # the waterway geojson's file name carries the whitelist hash (waterway.selection_fingerprint)
    waterway_hash = str(network["waterway"]).split(":")[-1]
    private_files = [config.COMBINED_GRAPH_CACHE_PKL]
    private_files += sorted(config.EXTRACTED_DIR.glob(f"hydrorivers_navigable_{waterway_hash}.geojson"))
    private_entries = []
    for path in private_files:
        dst = private / path.name
        shutil.copy2(path, dst)
        private_entries.append(file_entry(dst))

    manifest = {
        "model_version": v,
        "git_commit": git("rev-parse", "HEAD"),
        "git_tag_expected": f"v{v}",
        "params_fingerprint": config.DEFAULT_COST_PARAMS.fingerprint(),
        "params_file": relative_to_repo(config.COST_PARAMS_FILE or config.COST_PARAMETERS_CSV),
        "cost_fingerprints": {c: journey.cost_factors_fingerprint(f) for c, f in config.PRODUCT_CLASSES.items()},
        "network_fingerprint": network,
        "python_version": platform.python_version(),
        "scgraph_version": journey.run_provenance()["scgraph_version"],
        "countries": n,
        "results": {kind: summaries[kind] for kind in summaries},
        "public_files": [file_entry(p) for p in produced],
        "public_inputs": {p.name: sha256(p) for p in PUBLIC_INPUTS},
        "private_files": private_entries,
        "licences": {"code": "EUPL-1.2", "results": "CC BY 4.0"},
    }
    manifest_path = out / "MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"release v{v} written to {out}\n  upload: everything in that folder except private/ (and MANIFEST.json)\n"
          f"  keep:   {private} on ILVO storage", flush=True)


def journey_role_pairs():
    """The ordered role pairs of the output (the computed legs plus P->C) - from postprocess."""
    from transport import postprocess

    return postprocess.ROLE_OUTPUT_LEGS


if __name__ == "__main__":
    main()
