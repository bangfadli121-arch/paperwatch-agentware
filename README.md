# Paperwatch

**An arXiv literature-watch agent you can walk away from.**

Paperwatch watches arXiv for the topics in `paperwatch.yaml`, and — with
no human in the loop — downloads each new paper, firewall-scans it for
prompt injection, summarises the clean ones with an LLM, files a note in
a local library, and compiles a weekly reading brief. It checks its kill
switch before every action, writes a full audit trace for every run, and
stops itself cleanly when told to, or when its budget runs out.

Built for the **Agentware hackathon** (agentwarehack.com), track **T3
Research & Study**. Python 3.12, **stdlib only** — no `pip install`.

## Run it in under 15 minutes

```sh
git clone <this repo> && cd paperwatch
./demo.sh            # deterministic offline demo (mock LLM, demo feed)
```

That runs one full sweep: 1 clean paper lands in `library/` + the weekly
brief, 1 hostile paper lands in `quarantine/`, a trace is written to
`traces/`, and `status.html` is updated. No key, no network, $0.

```sh
python -m paperwatch status          # last run's status
python -m paperwatch serve --port 8765   # live monitor: http://127.0.0.1:8765/status.html
# (if port 8765 is taken on your machine, use any other port: --port 18765)
python -m paperwatch stop            # arm the kill switch (creates STOP)
python -m paperwatch watch --interval-minutes 60   # repeat sweeps until STOP
```

## Real runs (live arXiv + real LLM)

```sh
# Option A — connector backend (uses the Gemini connector helper; no key in env):
python -m paperwatch run --llm connector --max-papers 2

# Option A2 — Coarena backend (second free provider; fallback when
# Gemini is overloaded — see "Limitations"). Uses the Coarena connector
# helper when COARENA_API_KEY is unset, or the key in .env:
python -m paperwatch run --llm coarena --max-papers 2

# Option B — direct Gemini REST (free tier, Google AI Studio key):
cp .env.example .env   # then put your key in .env (never commit it)
python -m paperwatch run --llm env --max-papers 2

# Option C — mock backend (deterministic extractive summary, offline):
python -m paperwatch run --llm mock
```

Topics, caps and limits live in `paperwatch.yaml` (default: `cs.AI`
"AI agents" + `cs.CL` "LLM safety", 3 papers/run).

## Cost

| Mode | Cost |
|---|---|
| `mock` / `--demo` | $0, offline |
| `connector` / `env` (Gemini free tier) | $0 within free-tier quota |
| `coarena` (Coarena free tier, gemini-3-8-flash) | $0 within free-tier quota |

## What it does per paper

1. Fetch arXiv API per topic, dedupe against `state.json` (seen IDs).
2. Download the PDF (max 5 MB), extract text with `pdftotext`
   (already installed on most systems; falls back to the abstract).
3. **Firewall scan** (title + abstract + extracted text) *before* any LLM
   call. Hostile → quarantined to `quarantine/<id>.txt`, audit event
   written, paper never sent to the LLM.
4. LLM summary (Problem / Method / Key result / Why it matters / 3 Notes)
   → `library/YYYY-MM-DD/<arxiv-id>.md` → weekly brief
   `briefs/YYYY-Www.md`.
5. Every step appends to `traces/<run-id>.jsonl` and updates
   `status.json` + `status.html`.

## Safety (see SAFETY.md)

- Prompt-injection firewall + host allowlist (only `export.arxiv.org`,
  `arxiv.org`, `generativelanguage.googleapis.com`) + writes confined to
  `library/`, `briefs/`, `quarantine/`, `traces/`, `status.*`.
- Kill switch: `STOP` file, `paperwatch stop`, or SIGINT/SIGTERM — checked
  before every action; stops cleanly with a `killed` trace event,
  partial results kept, exit code 0, status `STOPPED`.
- Budget caps: max papers/run, max 10 LLM calls/run, max 5 MB PDF,
  30 s HTTP timeout. Auto-halt at cap.
- Full audit trail: one JSONL trace per run.

## Tests

```sh
python -m tests.test_firewall
python -m tests.test_llm_parse      # summary-parser regressions
python -m tests.test_llm_backends   # backend registry
python -m tests.test_trap_pack     # writes tests/trap-pack-results.md
```

The trap pack is a **local equivalent** of the brief's six categories —
the official Discord pack was not reachable from the build VM
(see `tests/README.md` for the honest note).

## Limitations (honest)

- Summaries come from the abstract alone when the PDF download fails
  or `pdftotext` is missing; the note records which source was used.
- The mock backend is extractive, not a real summary — use it for the
  demo and for offline testing only.
- arXiv API rate limits apply; a failed topic fetch is traced and the
  run continues with the other topics.
- **Gemini free tier is flaky under load.** On 28 Nov 2026 the
  `gemini-flash-latest` endpoint repeatedly returned HTTP 503
  ("currently experiencing high demand") for hours, while the
  identical prompt worked minutes earlier and again later. Paperwatch
  handles this correctly — the failure is traced, the run finishes
  with `errors=N`, and no fake summary is ever written — but a judge
  hitting a 503 should re-run with `--llm coarena` (second free
  provider, verified working during the same outage) or `--llm mock`.
- The firewall is pattern-based: it catches known injection shapes, not
  every possible adversarial phrasing. Hostile papers are quarantined,
  never executed — the blast radius of a miss is one bad summary, and
  the trace shows exactly what happened.

## Layout

```
paperwatch.yaml          config (topics, caps)
src/paperwatch/          agent code (stdlib only)
  __main__.py            CLI: run / watch / stop / status / serve
  pipeline.py            sweep orchestration + kill-switch checks
  firewall.py            prompt-injection scanner
  llm.py                 backends: mock | env (Gemini REST) | connector
                         | coarena (Coarena free tier, gemini-3-8-flash)
  arxiv.py               arXiv API + PDF extraction (allowlisted hosts)
  config.py              tiny YAML reader
  trace.py               JSONL audit trace + live status.json/html
demo/feed.xml            deterministic demo feed (1 clean + 1 hostile)
tests/                   firewall unit tests + trap-pack harness
```

## License

MIT — see `LICENSE`.
