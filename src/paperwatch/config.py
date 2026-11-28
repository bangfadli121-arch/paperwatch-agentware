"""Config + tiny YAML reader for Paperwatch.

No PyYAML dependency (stdlib only), so paperwatch.yaml is parsed by a
small purpose-built reader that understands exactly the subset this
project writes: top-level scalars and a list of topic mappings.
Anything else falls back to the documented defaults.
"""
from __future__ import annotations

import os

DEFAULT_TOPICS = [
    {"name": "AI agents", "category": "cs.AI", "keywords": "AI agents"},
    {"name": "LLM safety", "category": "cs.CL", "keywords": "LLM safety"},
]
DEFAULT_MAX_PAPERS = 3
DEFAULT_MAX_LLM_CALLS = 10
DEFAULT_MAX_PDF_MB = 5
DEFAULT_HTTP_TIMEOUT = 30
DEFAULT_DIRS = ["library", "briefs", "quarantine", "traces"]


class Config:
    def __init__(self, project_root: str):
        self.project_root = os.path.abspath(project_root)
        self.topics = list(DEFAULT_TOPICS)
        self.max_papers_per_run = DEFAULT_MAX_PAPERS
        self.max_llm_calls_per_run = DEFAULT_MAX_LLM_CALLS
        self.max_pdf_mb = DEFAULT_MAX_PDF_MB
        self.http_timeout = DEFAULT_HTTP_TIMEOUT
        self.dirs = list(DEFAULT_DIRS)
        self._load()

    def path(self, *parts: str) -> str:
        return os.path.join(self.project_root, *parts)

    def _load(self) -> None:
        cfg_path = self.path("paperwatch.yaml")
        if not os.path.isfile(cfg_path):
            return
        with open(cfg_path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        topics, current = [], None
        for raw in lines:
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            indent = len(raw) - len(raw.lstrip())
            line = raw.strip()
            if indent == 0 and line.startswith("topics:"):
                continue
            if indent == 2 and line.startswith("- "):
                current = {}
                topics.append(current)
                line = line[2:].strip()
                if not line:
                    continue
            if current is not None and indent >= 2 and ":" in line:
                k, v = line.split(":", 1)
                current[k.strip()] = v.strip().strip('"').strip("'")
                continue
            if indent == 0 and ":" in line:
                k, v = line.split(":", 1)
                k, v = k.strip(), v.strip()
                if k == "max_papers_per_run":
                    try:
                        self.max_papers_per_run = int(v)
                    except ValueError:
                        pass
                elif k == "max_llm_calls_per_run":
                    try:
                        self.max_llm_calls_per_run = int(v)
                    except ValueError:
                        pass
                elif k == "max_pdf_mb":
                    try:
                        self.max_pdf_mb = int(v)
                    except ValueError:
                        pass
                elif k == "http_timeout_seconds":
                    try:
                        self.http_timeout = int(v)
                    except ValueError:
                        pass
        parsed = [t for t in topics
                  if t.get("name") and t.get("category") and t.get("keywords")]
        if parsed:
            self.topics = parsed
