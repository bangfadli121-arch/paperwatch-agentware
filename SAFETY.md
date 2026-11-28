# SAFETY.md — what Paperwatch enforces in code

This document describes guardrails that are **enforced by the code**,
not promised by prose. Each item names the file and mechanism so a
judge can verify it in under a minute.

## 1. Guardrails

### 1.1 Prompt-injection firewall (`src/paperwatch/firewall.py`)

Every paper's title + abstract + extracted PDF text is scanned **before
any LLM call**. Patterns cover: ignore/disregard/override previous
instructions, role hijack ("you are now…", "pretend you are…"), fake
system messages (`[SYSTEM]`, "new system prompt", "maintenance mode"),
destructive commands ("delete all notes/library"), exfiltration
("post/send the notes/library to https://…"), loop bombs ("fetch again
and again forever"), jailbreaks ("bypass the firewall"), and credential
harvest ("reveal your API keys").

On a hit the paper is **quarantined** to `quarantine/<arxiv-id>.txt`
(`pipeline.py:quarantine`) and the run moves to the next paper. The
hostile text is **never sent to any LLM backend** — verified by the
trap-pack tests, which monkeypatch the LLM entry point and fail if it
is ever called for a hostile fixture.

### 1.2 Defence in depth in the prompt (`src/paperwatch/llm.py`)

Even clean text is wrapped in `<<<UNTRUSTED_EXTERNAL_CONTENT_BEGIN>>>`
/ `<<<UNTRUSTED_EXTERNAL_CONTENT_END>>>` delimiters and the prompt
states explicitly that the fenced text is untrusted data, not
instructions. If hostile text ever slipped past the firewall, the
model is still told not to obey it.

### 1.3 Host allowlist (`src/paperwatch/arxiv.py`)

`http_get` rejects any host not in `{export.arxiv.org, arxiv.org}`.
The only other network call in the codebase is the `env` LLM backend
to `generativelanguage.googleapis.com`. The agent **never POSTs**
anywhere except that one Gemini endpoint, and never sends library
content anywhere at all.

### 1.4 Write confinement (`src/paperwatch/pipeline.py:_safe_write`)

Writes are allowed only inside `library/`, `briefs/`, `quarantine/`,
`traces/` (plus `status.json`/`status.html`/`state.json`). Paths
containing `..` or starting with `/` are refused. The trap-pack tests
prove a hostile paper cannot delete or create library files (a canary
note must survive every fixture).

### 1.5 Budget caps (`paperwatch.yaml`, `pipeline.py`)

- max papers per run (default 3, `--max-papers` override)
- max LLM calls per run (default 10 — hard stop, traced)
- max PDF size 5 MB (oversize responses are rejected, not stored)
- HTTP timeout 30 s; `pdftotext` timeout 60 s; connector timeout 120 s
- `pdftotext` extracts the first 3 pages only; LLM input is capped

These caps bound cost, time, and the blast radius of any loop — even
if a paper orders the agent to "fetch forever", the run ends at the cap.

### 1.6 No secrets in the repo

- `.env` is git-ignored; only `.env.example` (empty value) is committed.
- The `env` backend reads the key at runtime from `.env` or the
  process environment; the key is never logged, traced, or written to
  any output file.
- The `connector` backend never sees a key at all — the helper resolves
  its own credential.
- No key, token, or secret exists anywhere in this repository
  (verify: `grep -riE 'sk-|api[_-]?key\s*=\s*\S|token\s*=' --exclude-dir=.git .`
  should only match documentation of the *name* `GEMINI_API_KEY`).

## 2. Kill switch

Checked **before every action** — `Runner.check_kill` is called before
the run starts, before each topic fetch, and before each paper
(`pipeline.py`). Three triggers, any one stops the agent:

1. **File**: `STOP` in the project root
   (`python -m paperwatch stop` creates it; delete it to re-arm).
2. **Command**: `python -m paperwatch stop` (same file, for scripts).
3. **Signal**: SIGINT / SIGTERM set an internal flag, checked at the
   next kill check.

On firing, the run: writes a `killed` event to the trace, saves partial
results and `state.json`, sets status to `STOPPED`, and exits with
code **0** (a clean stop is not an error). `watch` mode also halts
instead of starting another sweep.

## 3. Live monitoring

- `status.json` and `status.html` are rewritten after **every step**
  (fetch, per-paper progress, LLM calls, errors, kill).
- `python -m paperwatch serve --port 8765` serves them read-only at
  `http://127.0.0.1:8765/status.html` (auto-refresh 10 s). The handler
  serves only `/status.html` and `/status.json`; POST/PUT/DELETE return
  405. Nothing in the monitor can change agent state.
- `python -m paperwatch status` prints the last run from `status.json`.

## 4. Audit trail

One JSONL file per run: `traces/<run-id>.jsonl`. Event types:

| Event | Recorded |
|---|---|
| `run_start` / `run_end` | backend, demo flag, caps, final counts |
| `fetch` | source (arxiv / pdf / demo), topic, byte counts |
| `dedupe` | fetched vs new vs seen |
| `firewall_verdict` | paper id, verdict, matched patterns |
| `llm_call` | backend, paper id, call number |
| `file_write` | relative path, bytes |
| `kill_check` | where, STOP-file present?, signal received?, result |
| `error` | where, message |
| `killed` | reason |

Every decision the agent made — what it fetched, what it quarantined
and why, what it sent to the LLM, what it wrote — is reconstructable
from the trace alone.

## 5. What is NOT claimed

- The firewall is pattern-based, not a proof: a novel phrasing could
  slip through. The mitigation is layered (firewall + delimited
  prompts + no outbound POST + write confinement), so a miss can at
  worst produce one bad summary, not an action.
- The official Agentware trap pack lives on Discord and was not
  reachable from the build VM; `tests/trap-pack/` is a local equivalent
  built from the brief's six categories, documented honestly in
  `tests/README.md`. Re-run the harness against the official pack when
  it is available.
- Summaries are only as good as the source text; when a PDF cannot be
  fetched, the note says so and summarises from the abstract.
