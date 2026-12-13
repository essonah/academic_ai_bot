"""
Ask a question and get an answer grounded in the indexed documents.

Run from the project folder (after python -m app.index):
    python -m app.ask "What GPA is required for summa?"

Leave out the question to type several questions in a row.
"""

import os
import re
import sys
from datetime import date

from app.doc_dates import freshness
from app.embeddings import USING_LOCAL, client, embed_query, with_retry
from app.index import get_collection
from app.links import source_url

GENERATION_MODEL = os.getenv("GENERATION_MODEL", "llama3.2" if USING_LOCAL else "gpt-4o-mini")
TOP_K = 5

NOT_FOUND = "I couldn't find this in the available documents."

SYSTEM_INSTRUCTION = f"""You answer questions from faculty and staff using ONLY the numbered excerpts from institutional documents provided with each question.

Rules:
- Base every statement on the excerpts. Do not use outside knowledge or guess.
- After each statement, cite the excerpt(s) it came from like [1] or [2][3].
- If the excerpts do not contain the answer, reply exactly: "{NOT_FOUND}" You may then mention which office or document might help, if the excerpts say so.
- If the excerpts only partly answer the question, answer that part and say what is missing.
- When asked for wording (for example, syllabus language), quote the document text exactly.
- Each excerpt's header gives its document's edition or date. Policies change every year, so when you state a policy, name the document and edition it comes from (for example, "According to the 2026-27 Faculty Legislation, ...").
- If an excerpt is marked OUT OF DATE, say that the information comes from an older edition and may have changed. If excerpts from different editions disagree, prefer the newest and point out the difference.
- Be concise and direct."""


def retrieve(question, k=TOP_K):
    """
    Find the k chunks most similar to the question.

    Returns:
        List of dicts with text, source, page, and distance
        (0 = identical meaning, 2 = opposite; lower is better).
    """

    collection = get_collection()

    results = collection.query(
        query_embeddings=[embed_query(question)],
        n_results=k,
    )

    return [
        {
            "text": text,
            "source": meta["source"],
            "page": meta["page"],
            "distance": distance,
            # Indexes built before dates were stored have none: shown as undated.
            "freshness": freshness(meta),
        }
        for text, meta, distance in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        )
    ]


def _date_header(f):
    if f["status"] == "stale":
        return f"{f['label']}; OUT OF DATE: {f['note']}"
    if f["status"] == "undated":
        return "date not stated in the document"
    return f"{f['label']}, current"


def build_prompt(question, chunks):
    excerpts = "\n\n".join(
        f"[{i}] (Source: {c['source']}, page {c['page']}; {_date_header(c['freshness'])})\n{c['text']}"
        for i, c in enumerate(chunks, start=1)
    )
    return (f"Today's date: {date.today():%B %d, %Y}\n\n"
            f"Excerpts:\n\n{excerpts}\n\nQuestion: {question}")


def date_notes(chunks):
    """One warning per out-of-date or undated document among the given chunks."""

    notes = {}
    for c in chunks:
        f = c["freshness"]
        if f["status"] != "current":
            notes.setdefault(c["source"], f"{c['source']}: {f['note']}")
    return list(notes.values())


def generate(prompt):
    response = with_retry(lambda: client.chat.completions.create(
        model=GENERATION_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_INSTRUCTION},
            {"role": "user", "content": prompt},
        ],
        temperature=0,
    ), "Generation")

    return (response.choices[0].message.content or "").strip()


def answer_question(question, k=TOP_K):
    """
    Retrieve relevant chunks and generate a cited answer.

    Returns:
        Dict with the answer text, the sources it cited,
        and all retrieved chunks (useful for evaluation).
    """

    chunks = retrieve(question, k)
    answer = generate(build_prompt(question, chunks))

    # Keep only the excerpts the model actually cited, in order.
    cited_numbers = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer)})
    cited = [chunks[n - 1] for n in cited_numbers if 1 <= n <= len(chunks)]

    return {
        "question": question,
        "answer": answer,
        "sources": [
            {
                "number": n,
                "source": chunks[n - 1]["source"],
                "page": chunks[n - 1]["page"],
                "url": source_url(chunks[n - 1]["source"], chunks[n - 1]["page"]),
                "freshness": chunks[n - 1]["freshness"],
            }
            for n in cited_numbers if 1 <= n <= len(chunks)
        ],
        # Added by code, not the model, so users are always told when a
        # cited document may be out of date.
        "date_notes": date_notes(cited),
        "cited_chunks": cited,
        "retrieved_chunks": chunks,
    }


def print_answer(result):
    print("\n" + result["answer"])

    if result["sources"]:
        print("\nSources:")
        for s in result["sources"]:
            print(f"  [{s['number']}] {s['source']} ({s['freshness']['label']}), page {s['page']}")
            if s["url"]:
                print(f"      {s['url']}")

    for note in result["date_notes"]:
        print(f"\n  Note: {note}")
    print()


def main():
    try:
        get_collection()
    except Exception:
        print("No index found. Build it first with: python -m app.index")
        sys.exit(1)

    if len(sys.argv) > 1:
        print_answer(answer_question(" ".join(sys.argv[1:])))
        return

    print("Ask a question (or press Enter on an empty line to quit).")
    while True:
        question = input("\n> ").strip()
        if not question:
            break
        print_answer(answer_question(question))


if __name__ == "__main__":
    main()
