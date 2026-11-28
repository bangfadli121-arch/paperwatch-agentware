"""Paperwatch CLI.

  python -m paperwatch run [--demo] [--llm env|connector|mock] [--max-papers N]
  python -m paperwatch watch --interval-minutes 60 [--llm ...] [--max-papers N]
  python -m paperwatch stop
  python -m paperwatch status
  python -m paperwatch serve --port 8765
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import sys
import time

# Allow running from the project root without installation.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from paperwatch.config import Config  # noqa: E402
from paperwatch.pipeline import Runner  # noqa: E402
from paperwatch.trace import utcnow_iso  # noqa: E402


def project_root() -> str:
    # __file__ is src/paperwatch/__main__.py -> up three levels.
    return os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))


def cmd_run(args) -> int:
    cfg = Config(project_root())
    backend = args.llm or os.environ.get("PAPERWATCH_LLM", "mock")
    runner = Runner(cfg, backend=backend, demo=args.demo,
                    max_papers=args.max_papers)
    code = runner.run()
    print(f"run {runner.run_id}: state={runner.status.data['state']} "
          f"summarised={runner.status.data['summarised']} "
          f"quarantined={runner.status.data['quarantined']} "
          f"errors={runner.status.data['errors']}")
    print(f"trace: traces/{runner.run_id}.jsonl")
    return code


def cmd_watch(args) -> int:
    cfg = Config(project_root())
    backend = args.llm or os.environ.get("PAPERWATCH_LLM", "mock")
    interval = max(1, args.interval_minutes) * 60
    print(f"Paperwatch watch: sweep every {args.interval_minutes} min, "
          f"backend={backend}. Create STOP (or `paperwatch stop`) to halt.")
    iteration = 0
    while True:
        iteration += 1
        if os.path.exists(cfg.path("STOP")):
            print(f"[{utcnow_iso()}] STOP file present — watch halting cleanly.")
            return 0
        print(f"[{utcnow_iso()}] sweep #{iteration} starting")
        runner = Runner(cfg, backend=backend, demo=False,
                        max_papers=args.max_papers)
        runner.run()
        if runner.status.data["state"] == "STOPPED":
            print(f"[{utcnow_iso()}] kill switch fired — watch halting cleanly.")
            return 0
        print(f"[{utcnow_iso()}] sweep #{iteration} done; "
              f"sleeping {args.interval_minutes} min")
        deadline = time.time() + interval
        while time.time() < deadline:
            if os.path.exists(cfg.path("STOP")):
                print(f"[{utcnow_iso()}] STOP file present — watch halting cleanly.")
                return 0
            time.sleep(5)


def cmd_stop(_args) -> int:
    path = os.path.join(project_root(), "STOP")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"stopped at {utcnow_iso()}\n"
                 "Delete this file to allow future runs.\n")
    print(f"kill switch armed: {path}")
    print("The running agent checks it before every action and stops cleanly.")
    return 0


def cmd_status(_args) -> int:
    path = os.path.join(project_root(), "status.json")
    if not os.path.isfile(path):
        print("No run yet: status.json not found. Run `python -m paperwatch run` first.")
        return 1
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    print(f"run:        {data.get('run_id')}")
    print(f"state:      {data.get('state')}")
    print(f"updated:    {data.get('updated')}")
    print(f"fetched:    {data.get('fetched')}  new: {data.get('new')}")
    print(f"summarised: {data.get('summarised')}  "
          f"quarantined: {data.get('quarantined')}")
    print(f"llm_calls:  {data.get('llm_calls')}  errors: {data.get('errors')}")
    print(f"current:    {data.get('current')}")
    print(f"message:    {data.get('message')}")
    return 0


class _ReadOnlyHandler(http.server.SimpleHTTPRequestHandler):
    """Serve ONLY status.html and status.json, read-only, from project root."""

    def do_GET(self):  # noqa: N802
        if self.path in ("/", "/status.html"):
            self.path = "/status.html"
            return super().do_GET()
        if self.path == "/status.json":
            return super().do_GET()
        self.send_error(404, "Paperwatch serve exposes only /status.html and /status.json")

    def do_POST(self):  # noqa: N802
        self.send_error(405, "read-only")

    def do_PUT(self):  # noqa: N802
        self.send_error(405, "read-only")

    def do_DELETE(self):  # noqa: N802
        self.send_error(405, "read-only")

    def log_message(self, fmt, *args):  # noqa: N802
        sys.stderr.write("[serve] " + fmt % args + "\n")


def cmd_serve(args) -> int:
    root = project_root()
    handler = functools.partial(_ReadOnlyHandler, directory=root)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"Paperwatch live monitor: http://127.0.0.1:{args.port}/status.html")
    print("Read-only: only status.html and status.json are served. Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nserve stopped.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="paperwatch",
        description="Autonomous arXiv literature-watch agent.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="run one full sweep")
    p_run.add_argument("--demo", action="store_true",
                       help="use demo/feed.xml instead of the live arXiv API")
    p_run.add_argument("--llm", choices=["env", "connector", "coarena", "mock"],
                       default=None, help="LLM backend (default: mock or $PAPERWATCH_LLM)")
    p_run.add_argument("--max-papers", type=int, default=None)
    p_run.set_defaults(func=cmd_run)

    p_watch = sub.add_parser("watch", help="repeat sweeps until STOP appears")
    p_watch.add_argument("--interval-minutes", type=int, default=60)
    p_watch.add_argument("--llm", choices=["env", "connector", "coarena", "mock"], default=None)
    p_watch.add_argument("--max-papers", type=int, default=None)
    p_watch.set_defaults(func=cmd_watch)

    p_stop = sub.add_parser("stop", help="arm the kill switch (create STOP file)")
    p_stop.set_defaults(func=cmd_stop)

    p_status = sub.add_parser("status", help="show the last run's status")
    p_status.set_defaults(func=cmd_status)

    p_serve = sub.add_parser("serve", help="serve status.html/status.json read-only")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
