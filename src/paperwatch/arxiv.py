"""arXiv fetching + PDF text extraction. Stdlib only.

Network is restricted to an allowlist (see SAFETY.md): only
export.arxiv.org and arxiv.org are ever fetched. Every HTTP call has a
30 s timeout and a size cap.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ALLOWED_HOSTS = {"export.arxiv.org", "arxiv.org"}
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _check_host(url: str) -> None:
    host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    if host not in ALLOWED_HOSTS:
        raise ValueError(f"host not on allowlist: {host}")


def http_get(url: str, timeout: int = 30, max_bytes: int = 5 * 1024 * 1024) -> bytes:
    """GET with host allowlist, timeout and size cap. Returns raw bytes."""
    _check_host(url)
    req = urllib.request.Request(
        url, headers={"User-Agent": "Paperwatch/0.1 (mailto:research-watch)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"response too large (> {max_bytes} bytes): {url}")
    return data


def build_query_url(category: str, keywords: str, max_results: int) -> str:
    q = f'cat:{category} AND all:"{keywords}"'
    params = urllib.parse.urlencode({
        "search_query": q, "start": 0, "max_results": max_results,
        "sortBy": "submittedDate", "sortOrder": "descending",
    })
    return f"http://export.arxiv.org/api/query?{params}"


def parse_feed(xml_bytes: bytes) -> list:
    """Parse an arXiv Atom feed. Raises ValueError on malformed XML."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"malformed arXiv feed XML: {exc}") from exc
    papers = []
    for entry in root.findall("atom:entry", ATOM_NS):
        id_el = entry.find("atom:id", ATOM_NS)
        title_el = entry.find("atom:title", ATOM_NS)
        summary_el = entry.find("atom:summary", ATOM_NS)
        if id_el is None or title_el is None:
            continue
        raw_id = (id_el.text or "").strip()
        arxiv_id = raw_id.rsplit("/", 1)[-1].split("v")[0] \
            if "/abs/" in raw_id else raw_id
        # Strip a trailing version suffix (v1, v2, ...) from the id.
        if "v" in arxiv_id.rsplit(".", 1)[-1] or True:
            base = arxiv_id
            if "v" in base:
                head, _, tail = base.rpartition("v")
                if tail.isdigit():
                    base = head
            arxiv_id = base
        papers.append({
            "id": arxiv_id,
            "title": " ".join((title_el.text or "").split()),
            "abstract": " ".join((summary_el.text or "").split())
                        if summary_el is not None else "",
            "link": f"https://arxiv.org/abs/{arxiv_id}",
        })
    return papers


def fetch_topic(category: str, keywords: str, max_results: int,
                timeout: int = 30) -> list:
    url = build_query_url(category, keywords, max_results)
    data = http_get(url, timeout=timeout, max_bytes=1024 * 1024)
    return parse_feed(data)


def download_pdf(arxiv_id: str, timeout: int = 30,
                 max_bytes: int = 5 * 1024 * 1024) -> bytes:
    url = f"https://export.arxiv.org/pdf/{arxiv_id}"
    return http_get(url, timeout=timeout, max_bytes=max_bytes)


def extract_text(pdf_bytes: bytes, max_chars: int = 12000) -> str:
    """Extract text with pdftotext (the only shell-out besides the LLM
    helper). Falls back to an empty string if pdftotext is unavailable;
    the caller then summarises from the abstract alone."""
    pdftotext = shutil.which("pdftotext")
    if pdftotext is None:
        return ""
    tmp_in = f"/tmp/paperwatch-{os.getpid()}.pdf"
    tmp_out = tmp_in + ".txt"
    try:
        with open(tmp_in, "wb") as fh:
            fh.write(pdf_bytes)
        proc = subprocess.run(
            [pdftotext, "-layout", "-f", "1", "-l", "3", tmp_in, tmp_out],
            capture_output=True, text=True, timeout=60)
        if proc.returncode != 0 or not os.path.isfile(tmp_out):
            return ""
        with open(tmp_out, encoding="utf-8", errors="replace") as fh:
            return fh.read()[:max_chars]
    except (subprocess.TimeoutExpired, OSError):
        return ""
    finally:
        for p in (tmp_in, tmp_out):
            try:
                os.remove(p)
            except OSError:
                pass
