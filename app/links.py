"""
Build a link to the exact PDF page a citation points at.

Two ways to say where the PDFs live (either, or both):

1. DOCS_BASE_URL in .env: one folder/site that serves every PDF by file name.
       DOCS_BASE_URL=https://example.edu/campus-docs/
   gives  https://example.edu/campus-docs/Faculty%20Guide.pdf#page=17

2. data/doc_links.csv: one URL per file, for hosts where each file has its
   own address (Google Drive, SharePoint, ...). Columns: source,url
       source,url
       Faculty Guide.pdf,https://drive.google.com/file/d/FILE_ID/view
   This wins over DOCS_BASE_URL for the files it lists.

"#page=N" is added to every link. Browser PDF viewers (Chrome, Edge,
Firefox, Safari) jump to that page; Google Drive's preview opens the file
but may ignore the page number.

With neither set, source_url() returns None and citations stay plain text
(the local demo page falls back to serving the PDFs itself).
"""

import csv
import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

load_dotenv()

LINKS_FILE = Path(os.getenv("DOC_LINKS_FILE", "data/doc_links.csv"))
DOCS_BASE_URL = os.getenv("DOCS_BASE_URL", "").strip()


@lru_cache(maxsize=1)
def _file_links():
    if not LINKS_FILE.exists():
        return {}
    with open(LINKS_FILE, newline="", encoding="utf-8-sig") as f:
        return {
            row["source"].strip(): row["url"].strip()
            for row in csv.DictReader(f)
            if (row.get("source") or "").strip() and (row.get("url") or "").strip()
        }


def with_page(url, page):
    """Add #page=N, unless the URL already has its own #fragment."""
    return url if "#" in url else f"{url}#page={page}"


def source_url(source, page, base_url=None):
    """
    URL of `page` in the PDF named `source`, or None if no host is configured.

    base_url overrides DOCS_BASE_URL (the demo page uses this to point at
    its own copy of the PDFs).
    """

    url = _file_links().get(source)
    if not url:
        base = base_url or DOCS_BASE_URL
        if not base:
            return None
        url = base.rstrip("/") + "/" + quote(source)
    return with_page(url, page)
