"""Bundle a finished run into a release folder (docs/guides/releasing.md).

    python scripts/build_release.py --version 1.0.0

No routing happens here: it verifies that the checkpoints and the two result CSVs on disk belong
to the current code, parameters and network, then writes data/release/v<version>/:

    transport_distances_by_class_v<version>.csv.gz   public
    transport_distances_by_role_v<version>.csv.gz    public
    README_v<version>.md / .pdf                      dataset README for Zenodo (from release/README.md)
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
import re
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
    parser.add_argument("--doi", default=None, help="Zenodo DOI (reserve it first) for the dataset README")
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
        check_checkpoint(config.CLASS_ROLE_JOURNEYS_PAIRS_JSONL[cls], journey.expected_role_pair_count(n),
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
    produced += write_dataset_readme(out, v, args.doi, summaries["role"]["rows"], out / f"transport_distances_by_role_v{v}.csv.gz")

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


README_TEMPLATE = REPO / "release" / "README.md"


def fill_readme(template, fields):
    """Replaces every {{name}} in the template; refuses a field left unfilled."""
    text = template
    for name, value in fields.items():
        text = text.replace("{{" + name + "}}", str(value))
    leftover = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)))
    if leftover:
        raise ValueError(f"README template fields not filled: {leftover}")
    return text


def write_dataset_readme(out, version, doi, role_rows, role_csv):
    """README_v<version>.md from release/README.md, and a PDF of it when pandoc and a
    Chromium browser are found (else a warning: render it by hand). Returns the files written."""
    import datetime

    today = datetime.date.today()
    if not doi:
        print("WARNING: no --doi given; the README says 'to be assigned'. Reserve the DOI on Zenodo and rebuild.",
              flush=True)
    text = fill_readme(README_TEMPLATE.read_text(encoding="utf-8"), {
        "version": version, "date": today.isoformat(), "year": today.year,
        "doi": f"https://doi.org/{doi}" if doi else "to be assigned",
        "role_rows": f"{role_rows:,}", "csv_name": role_csv.name, "csv_sha256": sha256(role_csv),
        "commit": git("rev-parse", "--short", "HEAD"),
    })
    md = out / f"README_v{version}.md"
    md.write_text(text, encoding="utf-8")
    written = [md]
    pdf = render_pdf(md, out / f"README_v{version}.pdf")
    if pdf:
        written.append(pdf)
    return written


README_CSS = """
@page { size: A4; margin: 14mm 15mm; }
body { font-family: Calibri, Arial, sans-serif; font-size: 9.2pt; line-height: 1.3; max-width: none; margin: 0; }
h1 { font-size: 13.5pt; margin: 0 0 4pt; } h2 { font-size: 11.5pt; margin: 8pt 0 3pt; }
p, ul { margin: 3pt 0; } li { margin: 0; }
table { border-collapse: collapse; margin: 3pt 0; font-size: 8.6pt; }
th, td { border: 1px solid #bbb; padding: 1.5pt 5pt; text-align: left; vertical-align: top; }
pre { font-size: 7.8pt; background: #f4f4f4; padding: 3pt 5pt; margin: 3pt 0; white-space: pre-wrap; }
code { font-size: 8.4pt; } header#title-block-header p { display: none; }
.pagebreak { break-before: page; }
"""


def render_pdf(md, pdf):
    """md -> standalone HTML (pandoc) -> PDF (headless Chrome or Edge). None when a tool is missing."""
    pandoc = shutil.which("pandoc")
    browsers = [shutil.which(b) for b in ("chrome", "msedge", "chromium", "google-chrome")]
    browsers += [p for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                             r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe") if Path(p).exists()]
    browser = next((b for b in browsers if b), None)
    if not pandoc or not browser:
        print(f"WARNING: PDF not rendered (pandoc: {bool(pandoc)}, browser: {bool(browser)}); render {md.name} by hand.",
              flush=True)
        return None
    html = pdf.with_suffix(".html")
    css = pdf.with_name("readme.css")
    css.write_text(README_CSS, encoding="utf-8")
    source = md.read_text(encoding="utf-8").replace("\\newpage", '<div class="pagebreak"></div>')
    subprocess.run([pandoc, "-f", "markdown", "-t", "html5", "-s", "--css", css.name, "-o", str(html)],
                   input=source, text=True, encoding="utf-8", check=True, cwd=pdf.parent)
    subprocess.run([browser, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf}", html.resolve().as_uri()], check=True, capture_output=True)
    html.unlink()
    css.unlink()
    return pdf


def journey_role_pairs():
    """The ordered role pairs of the output (the computed legs plus P->C) - from postprocess."""
    from transport import postprocess

    return postprocess.ROLE_OUTPUT_LEGS


if __name__ == "__main__":
    main()
