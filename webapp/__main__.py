"""`python -m webapp`: load the graph, serve the app, open the browser."""
import argparse
import sys
import threading
import webbrowser

from transport import config, data_sources


def main():
    parser = argparse.ArgumentParser(description="Local webapp for the transport model")
    parser.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to serve your network (no authentication!)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if not config.COMBINED_GRAPH_CACHE_PKL.exists():
        missing = data_sources.missing_inputs()
        if missing:
            print("There is no cached routing graph yet and some inputs to build it are missing:", file=sys.stderr)
            for source in missing:
                print(f"  {source.name} (~{source.size_mb} MB) -> {source.path}", file=sys.stderr)
            print("Run  python scripts/fetch_data.py  to download them, then start the webapp again.", file=sys.stderr)
            sys.exit(1)

    import uvicorn

    from webapp import app as app_module, state as state_module

    state = state_module.load_state(progress=lambda message: print(message, flush=True))
    url = f"http://{'localhost' if args.host in ('127.0.0.1', 'localhost') else args.host}:{args.port}"
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    print(f"Serving {url}  (Ctrl+C to stop)", flush=True)
    uvicorn.run(app_module.create_app(state), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
