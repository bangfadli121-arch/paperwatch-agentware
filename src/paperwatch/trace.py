"""Trace (audit trail) + live status for Paperwatch.

Every run writes one JSONL trace file, ``traces/<run-id>.jsonl``, with one
JSON object per event: fetch, firewall verdict, llm call, file write,
kill check, error, killed. ``status.json`` / ``status.html`` are updated
after every step so ``paperwatch serve`` shows live progress.
"""
from __future__ import annotations

import datetime
import json
import os


def utcnow_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


class Tracer:
    def __init__(self, project_root: str, run_id: str):
        self.project_root = project_root
        self.run_id = run_id
        self.path = os.path.join(project_root, "traces", f"{run_id}.jsonl")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def event(self, kind: str, **fields) -> dict:
        rec = {"ts": utcnow_iso(), "run_id": self.run_id, "event": kind}
        rec.update(fields)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec


STATUS_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="10">
<title>Paperwatch — live status</title>
<style>body{{font-family:system-ui,sans-serif;max-width:720px;margin:2em auto;padding:0 1em}}
h1{{font-size:1.4em}}.ok{{color:#0a7a2f}}.bad{{color:#a00}}.muted{{color:#666}}
table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:.35em .6em;text-align:left}}
</style></head><body>
<h1>Paperwatch — live status</h1>
<p>Run: <b>{run_id}</b> &nbsp; State: <b class="{state_class}">{state}</b></p>
<p class="muted">Updated {updated} UTC &middot; auto-refreshes every 10 s &middot;
read-only view of status.json</p>
<table>
<tr><th>Metric</th><th>Value</th></tr>
<tr><td>Papers fetched</td><td>{fetched}</td></tr>
<tr><td>New papers</td><td>{new}</td></tr>
<tr><td>Summarised (library)</td><td>{summarised}</td></tr>
<tr><td>Quarantined (firewall)</td><td>{quarantined}</td></tr>
<tr><td>LLM calls</td><td>{llm_calls}</td></tr>
<tr><td>Errors</td><td>{errors}</td></tr>
<tr><td>Current paper</td><td>{current}</td></tr>
<tr><td>Last message</td><td>{message}</td></tr>
</table>
<p class="muted">Kill switch: create a file named <code>STOP</code> in the project
root, or run <code>python -m paperwatch stop</code>. The agent checks it
before every action and stops cleanly.</p>
</body></html>
"""


class Status:
    """Mutable run status, persisted to status.json + status.html each step."""

    def __init__(self, project_root: str, run_id: str):
        self.project_root = project_root
        self.data = {
            "run_id": run_id, "state": "RUNNING", "updated": utcnow_iso(),
            "fetched": 0, "new": 0, "summarised": 0, "quarantined": 0,
            "llm_calls": 0, "errors": 0, "current": "-", "message": "starting",
        }
        self.write()

    def update(self, **fields) -> None:
        self.data.update(fields)
        self.data["updated"] = utcnow_iso()
        self.write()

    def write(self) -> None:
        with open(os.path.join(self.project_root, "status.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2, ensure_ascii=False)
        state_class = "ok" if self.data["state"] in ("DONE", "STOPPED") else (
            "bad" if self.data["state"] in ("ERROR", "KILLED") else "")
        html = STATUS_HTML_TEMPLATE.format(
            state_class=state_class, **{k: _esc(v) for k, v in self.data.items()})
        with open(os.path.join(self.project_root, "status.html"), "w",
                  encoding="utf-8") as fh:
            fh.write(html)


def _esc(value) -> str:
    return (str(value).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))
