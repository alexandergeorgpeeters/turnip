"""Download the inputs the routing graph is built from (docs/guides/setup.md).

Fetches what is missing into data/external/ - the World Port Index, OurAirports,
UN/LOCODE and HydroRIVERS (~570 MB in all, HydroRIVERS is nearly all of it) - and skips
anything already there. Road, rail and sea networks are not downloaded here: scgraph
fetches those itself. Each file is written to a .part file and renamed when complete,
so an interrupted run never leaves a truncated input behind.

Usage: python scripts/fetch_data.py [--check] [--only "World Port Index,OurAirports"]
"""

import argparse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transport import data_sources  # noqa: E402

CHUNK = 1 << 20
USER_AGENT = "transport-model-fetch/1.0 (+https://github.com/)"


def download(url, path, progress=None, opener=urllib.request.urlopen):
    """Stream url to path via path + '.part'; returns the byte count. Raises if the
    server reports a length and fewer bytes arrive."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    written = 0
    with opener(request) as response, open(part, "wb") as out:
        expected = int(response.headers.get("Content-Length") or 0)
        while chunk := response.read(CHUNK):
            out.write(chunk)
            written += len(chunk)
            if progress:
                progress(len(chunk), expected)
    if expected and written != expected:
        part.unlink(missing_ok=True)
        raise IOError(f"{url}: got {written} of {expected} bytes")
    part.replace(path)
    return written


def _bar(name):
    from tqdm import tqdm

    bar = tqdm(unit="B", unit_scale=True, desc=name)

    def update(n, total):
        bar.total = total or None
        bar.update(n)

    return bar, update


def main(check_only, only):
    sources = data_sources.journey_inputs()
    if only:
        wanted = {n.strip().lower() for n in only.split(",")}
        unknown = wanted - {s.name.lower() for s in sources}
        if unknown:
            sys.exit(f"unknown input(s): {', '.join(sorted(unknown))}; choose from: {', '.join(s.name for s in sources)}")
        sources = tuple(s for s in sources if s.name.lower() in wanted)
    todo = [s for s in sources if not s.present()]
    for s in sources:
        print(f"{'have   ' if s.present() else 'missing'}  {s.name:18s} ~{s.size_mb:>3} MB  {s.licence}  ({s.homepage})", flush=True)
    if check_only or not todo:
        print("Nothing to download." if not todo else f"{len(todo)} input(s) missing; run without --check to fetch them.")
        return 1 if (check_only and todo) else 0
    print(f"\nDownloading {len(todo)} input(s), ~{sum(s.size_mb for s in todo)} MB, into {todo[0].path.parent}\n", flush=True)
    failed = []
    for s in todo:
        bar, progress = _bar(s.name)
        try:
            download(s.url, s.path, progress)
        except Exception as error:  # noqa: BLE001 - report every failure, then list what to fetch by hand
            failed.append((s, error))
        finally:
            bar.close()
    for s, error in failed:
        print(f"FAILED {s.name}: {error}\n  fetch it by hand from {s.homepage} and save as {s.path}", file=sys.stderr)
    if not failed:
        print("\nDone. Attribution: see the footer of the webapp or docs/guides/setup.md.")
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download the routing graph's inputs")
    parser.add_argument("--check", action="store_true", help="only report what is missing (exit 1 if anything is)")
    parser.add_argument("--only", default=None, help="comma-separated input names")
    args = parser.parse_args()
    sys.exit(main(args.check, args.only))
