"""
Work out how current each document is, so answers can say which edition
a policy comes from and warn when that edition may be out of date.

At index time, document_dates() reads a document's date from (first match wins):

1. data/doc_dates.csv, if it lists the file. Columns:
       source,edition,updated,valid_until
       Quick Syllabus Guide.pdf,,2026-08-15,
   edition is an academic year like 2026-27; updated and valid_until are
   YYYY-MM-DD. Leave a column empty if it doesn't apply.
2. An academic year in the file name ("Faculty-Legislation-2026-27.pdf").
3. The first page's text: an academic year ("Student Handbook 2026-2027")
   and/or an "Updated: July 1, 2026" / "Last updated September 3, 2026" line.

These are stored in each chunk's metadata (as strings; "" when unknown).

At question time, freshness() decides whether a document is stale *today*:
- An academic-year edition is current until the end of that year
  (June 30 of the second year, see ACADEMIC_YEAR_END), or valid_until if set.
- A document with only an "updated" date is stale once it is older than
  MAX_DOC_AGE_DAYS (default 365), since policies are revised every year.
- A document with no date is reported as undated.
"""

import csv
import os
import re
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

DATES_FILE = Path(os.getenv("DOC_DATES_FILE", "data/doc_dates.csv"))

# Month-day an academic year's documents stop applying (default June 30).
ACADEMIC_YEAR_END = os.getenv("ACADEMIC_YEAR_END", "06-30")
MAX_DOC_AGE_DAYS = int(os.getenv("MAX_DOC_AGE_DAYS", "365"))

# 2026-27, 2026-2027, 2026–27, 2026/27
ACADEMIC_YEAR = re.compile(r"(?<!\d)(20\d\d)\s*[-–/]\s*(20\d\d|\d\d)(?!\d)")

MONTHS = ("January|February|March|April|May|June|July|August|September|"
          "October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec")
UPDATED = re.compile(
    rf"(?:last\s+)?(?:updated|revised)\s*:?\s*(?:on\s+)?((?:{MONTHS})\.?\s+\d{{1,2}},?\s+20\d\d)",
    re.IGNORECASE,
)


def find_academic_year(text):
    """Return "2026-27" for the first academic-year range in text, or ""."""

    for m in ACADEMIC_YEAR.finditer(text or ""):
        start = int(m.group(1))
        end = int(m.group(2)) if len(m.group(2)) == 4 else start // 100 * 100 + int(m.group(2))
        if end == start + 1:
            return f"{start}-{str(end)[2:]}"
    return ""


def _parse_month_date(text):
    text = re.sub(r"\s+", " ", text.replace(".", "").replace(",", "")).strip()
    text = re.sub(r"^Sept\b", "Sep", text, flags=re.IGNORECASE)
    for fmt in ("%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def find_updated_date(text):
    """Return the ISO date of an "Updated: <Month D, YYYY>" line, or ""."""

    for m in UPDATED.finditer(text or ""):
        d = _parse_month_date(m.group(1))
        if d:
            return d.isoformat()
    return ""


@lru_cache(maxsize=1)
def _overrides():
    if not DATES_FILE.exists():
        return {}
    with open(DATES_FILE, newline="", encoding="utf-8-sig") as f:
        return {
            row["source"].strip(): {k: (row.get(k) or "").strip()
                                    for k in ("edition", "updated", "valid_until")}
            for row in csv.DictReader(f)
            if (row.get("source") or "").strip()
        }


def document_dates(source, first_page_text=""):
    """
    Date metadata for one document.

    Returns:
        Dict with edition ("2026-27"), updated and valid_until
        (YYYY-MM-DD), and date_basis (where they came from). "" = unknown.
    """

    if source in _overrides():
        o = _overrides()[source]
        return {
            "edition": find_academic_year(o["edition"]) or o["edition"],
            "updated": o["updated"],
            "valid_until": o["valid_until"],
            "date_basis": str(DATES_FILE),
        }

    edition = find_academic_year(Path(source).stem)
    basis = "file name" if edition else ""
    if not edition:
        edition = find_academic_year(first_page_text)
        basis = "first page" if edition else ""

    updated = find_updated_date(first_page_text)
    if updated and not basis:
        basis = "first page"

    return {"edition": edition, "updated": updated, "valid_until": "", "date_basis": basis}


def _fmt(d):
    return f"{d:%B} {d.day}, {d.year}"


def freshness(meta, today=None):
    """
    How current a document is today.

    Args:
        meta: chunk metadata with edition / updated / valid_until.

    Returns:
        Dict with label ("2026-27 edition", "updated September 3, 2026",
        "date not stated"), status ("current", "stale" or "undated"),
        and note (a sentence explaining a stale or undated document, else "").
    """

    today = today or date.today()
    edition = meta.get("edition") or ""
    updated = date.fromisoformat(meta["updated"]) if meta.get("updated") else None
    valid_until = date.fromisoformat(meta["valid_until"]) if meta.get("valid_until") else None

    if edition and not valid_until:
        try:
            month, day = (int(x) for x in ACADEMIC_YEAR_END.split("-"))
            valid_until = date(int(edition[:4]) + 1, month, day)
        except ValueError:
            pass  # edition isn't a "2026-27" style year; fall back to age below

    if edition:
        label = f"{edition} edition"
    elif updated:
        label = f"updated {_fmt(updated)}"
    else:
        return {"label": "date not stated", "status": "undated",
                "note": "This document doesn't state a date, so it may not reflect current policy."}

    if valid_until:
        if today > valid_until:
            return {"label": label, "status": "stale",
                    "note": f"This is the {label}, which applied through {_fmt(valid_until)}; "
                            "the policy may have changed since. Check the current edition."}
        return {"label": label, "status": "current", "note": ""}

    age = (today - updated).days
    if age > MAX_DOC_AGE_DAYS:
        return {"label": label, "status": "stale",
                "note": f"This document was last {label} (over {age // 30} months ago); "
                        "the policy may have changed since. Check for a newer version."}
    return {"label": label, "status": "current", "note": ""}
