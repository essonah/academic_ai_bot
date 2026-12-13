"""
A small web page for trying the assistant in a browser and showing it to others.

Run from the project folder (after python -m app.index):
    python -m app.demo

Then open http://localhost:8000 in your browser.

This is separate from app/server.py (the Google Chat endpoint) and is meant
for local demos only: it has no sign-in, so don't deploy it publicly.
"""

import csv
import os
import time
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

from app.ask import GENERATION_MODEL, answer_question
from app.embeddings import EMBEDDING_MODEL
from app.index import get_collection
from app.links import DOCS_BASE_URL, source_url

app = Flask(__name__)

QUESTIONS_FILE = Path("eval/questions.csv")
DOCS_DIR = Path("data/docs").resolve()

# Without a configured host, link citations to our own copy of the PDFs.
LOCAL_DOCS_URL = None if DOCS_BASE_URL else "/docs"


def example_questions(limit=6):
    """A few questions from the evaluation set to click on."""

    if not QUESTIONS_FILE.exists():
        return []
    with open(QUESTIONS_FILE, newline="") as f:
        return [row["question"] for row in csv.DictReader(f) if row.get("question")][:limit]


@app.get("/")
def page():
    collection = get_collection()
    return render_template(
        "demo.html",
        examples=example_questions(),
        chunk_count=collection.count(),
        generation_model=GENERATION_MODEL,
        embedding_model=EMBEDDING_MODEL,
    )


@app.post("/api/ask")
def ask():
    question = (request.get_json(silent=True) or {}).get("question", "").strip()
    if not question:
        return jsonify({"error": "Please type a question."}), 400

    start = time.perf_counter()
    try:
        result = answer_question(question)
    except Exception as e:
        app.logger.exception("Failed to answer: %s", question)
        return jsonify({"error": f"Something went wrong: {e}"}), 500

    for item in result["sources"] + result["retrieved_chunks"] + result["cited_chunks"]:
        item["url"] = source_url(item["source"], item["page"], base_url=LOCAL_DOCS_URL)

    result["seconds"] = round(time.perf_counter() - start, 1)
    return jsonify(result)


@app.get("/docs/<path:name>")
def doc(name):
    """Serve a source PDF so citation links (…/File.pdf#page=17) open locally."""
    # Citations store only the file name, but PDFs may sit in subfolders.
    match = next((p for p in DOCS_DIR.rglob("*.pdf") if p.name == name), None)
    if match is None:
        return "Document not found", 404
    return send_from_directory(match.parent, match.name, mimetype="application/pdf")


if __name__ == "__main__":
    try:
        get_collection()
    except Exception:
        raise SystemExit("No index found. Build it first with: python -m app.index")
    # Not 5000: macOS uses that port for AirPlay.
    port = int(os.getenv("DEMO_PORT", "8000"))
    print(f"\nOpen http://localhost:{port} in your browser.\n")
    app.run(port=port, debug=False)
