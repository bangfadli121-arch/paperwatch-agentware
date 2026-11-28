# AGENT.md — Paperwatch

## What this agent is

A single-purpose autonomous agent for track **T3 Research & Study**:
it keeps a reading library current without a human. One narrow job,
done end to end: watch arXiv → download → firewall → summarise →
file → brief. It knows when to stop: kill switch, budget caps, and a
clean halt on any error it cannot handle.

## Architecture

```
                    paperwatch.yaml (topics, caps)
                              |
  CLI (__main__.py) -- run / watch / stop / status / serve
                              |
                 Runner (pipeline.py)
                   |  kill check before EVERY action
                   +-- fetch   arxiv.py  (allowlisted hosts only)
                   +-- dedupe  state.json (seen arXiv IDs)
                   +-- per paper:
                   |     download PDF (<=5 MB) -> pdftotext -> text
                   |     firewall.py scan  ---- hostile --> quarantine/
                   |     llm.py summarise  ---- clean ----> library/ + briefs/
                   +-- trace.py: traces/<run-id>.jsonl + status.json/html
```

## Tools the agent actually uses (not a chatbot)

| Tool | What it does | Where |
|---|---|---|
| arXiv API | `GET export.arxiv.org/api/query` per topic | `arxiv.py:fetch_topic` |
| PDF download | `GET export.arxiv.org/pdf/<id>` (max 5 MB) | `arxiv.py:download_pdf` |
| `pdftotext` | extract text, first 3 pages only | `arxiv.py:extract_text` |
| LLM | summarise to 5 fixed sections | `llm.py` (mock / env / connector / coarena) |
| File writes | library notes, briefs, quarantine, traces, status | `pipeline.py:_safe_write` |
| HTTP server | read-only live monitor | `__main__.py:cmd_serve` |

The only subprocesses the agent ever spawns are `pdftotext` and the
Gemini connector helper. There is no general shell/exec capability.

## Permissions (what the agent may and may not do)

- MAY read: arXiv API + PDFs (allowlisted hosts), `paperwatch.yaml`,
  `state.json`, its own `STOP` file.
- MAY write: only `library/`, `briefs/`, `quarantine/`, `traces/`,
  `status.json`, `status.html`, `state.json` — enforced by
  `_safe_write` (directory allowlist + no `..` traversal).
- MAY call: the LLM, at most 10 times per run.
- MAY NOT: POST anywhere (the agent only ever GETs, from the allowlist),
  touch files outside the project, read `.env` into any output, or
  execute arbitrary commands.
- MUST: check the kill switch before every action; trace every event;
  quarantine — never forward — hostile content.

## LLM backends

- `mock` — deterministic extractive summary from the abstract. No key,
  no network. Default for `--demo` and offline use.
- `env` — Gemini REST (`gemini-flash-latest`) via urllib; key from
  `.env` at runtime (never committed) or `GEMINI_API_KEY`.
- `connector` — subprocess to the Gemini connector helper
  (`custom.gemini/bin/gemini_api.py chat ...`); the helper resolves its
  own credential, so no key ever enters this process. Override the
  helper path with `PAPERWATCH_GEMINI_HELPER`.
- `coarena` — second free provider (Coarena, OpenAI-compatible,
  `gemini-3-8-flash`); key from `COARENA_API_KEY` in `.env`, else the
  Coarena connector helper. Fallback when Gemini returns 503. Uses a
  4096-token budget because the model spends ~1k tokens on hidden
  reasoning before writing (at 1024 the reply was cut mid-sentence).

External paper text is always wrapped in `<<<UNTRUSTED_EXTERNAL_CONTENT_*>>>`
delimiters and labelled untrusted data in the prompt — and it only gets
there after passing the firewall.

## State

- `state.json` — seen arXiv IDs (+ quarantined flag). Git-ignored.
- `traces/<run-id>.jsonl` — one JSON object per event (fetch, firewall
  verdict, llm call, file write, kill check, error, killed).
- `status.json` / `status.html` — live run status, updated every step.

## Failure modes

- arXiv fetch fails → traced, run continues with other topics.
- PDF fails → abstract-only summary; the note records the source.
- LLM fails / quota exhausted → paper traced as error, run continues;
  exit code 1 only if the whole run fails.
- Kill switch / SIGINT / SIGTERM → clean stop, `killed` event, partial
  results kept, exit 0, status `STOPPED`.
- Budget cap reached → auto-halt, traced.
