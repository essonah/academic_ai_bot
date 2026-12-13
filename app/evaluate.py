"""
Run every question in eval/questions.csv and score the results.

Run from the project folder (after python -m app.index):
    python -m app.evaluate
    python -m app.evaluate --type easy        # only one question type
    python -m app.evaluate --k 8              # try a different TOP_K
    python -m app.evaluate --no-judge         # skip the AI grader (retrieval only)

Each question is scored on:
  Retrieval  hit:   at least one expected page was among the retrieved chunks
             all:   every expected page/source was retrieved (matters for
                    multi-page and multi-document questions)
  Citation   cited: the answer cites at least one expected page
  Answer     grade: correct / partial / incorrect
                    - not-in-documents: correct only if the answer is the
                      exact "couldn't find" reply (checked by code)
                    - other questions: graded by an AI judge against
                      expected_answer; an answer that wrongly says
                      "couldn't find" is marked incorrect
             verbatim (exact-wording only): the quoted text from
                    expected_answer appears word for word in the answer

Results are saved to eval/results/ so you can compare runs over time.
"""

import argparse
import csv
import json
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from app.ask import GENERATION_MODEL, NOT_FOUND, TOP_K, answer_question
from app.embeddings import EMBEDDING_MODEL, client, with_retry

QUESTIONS_FILE = Path("eval/questions.csv")
RESULTS_DIR = Path("eval/results")
JUDGE_MODEL = os.getenv("JUDGE_MODEL", GENERATION_MODEL)

JUDGE_INSTRUCTION = """You grade answers from a question-answering system about college documents.
Compare the SYSTEM ANSWER to the REFERENCE ANSWER for the QUESTION.

Grades:
- "correct": contains all the key facts of the reference (numbers, dates, names, conditions) and contradicts nothing in it.
- "partial": gets some key facts right but leaves out an important one, or has a minor error.
- "incorrect": wrong, contradicts the reference, misses the main point, or says it can't find the answer.

Ignore citation markers like [1] and differences in wording. Extra detail is fine unless it contradicts the reference. Text in parentheses in the reference is helpful context; missing it alone does not make an answer partial.

Reply with JSON only: {"grade": "correct" | "partial" | "incorrect", "reason": "<one short sentence>"}"""


# ---------------------------------------------------------------------------
# Expected sources
# ---------------------------------------------------------------------------

def parse_sources(text):
    """
    Turn "Faculty Guide.pdf p. 9; p. 14" or
    "A.pdf p. 22-23; B.pdf p. 1" into a list of (source, pages) groups.

    A page with no file name belongs to the last file named. A range like
    p. 28-29 is one group: retrieving any page in it counts.
    """

    groups = []
    current = None

    for part in filter(None, (p.strip() for p in text.split(";"))):
        m = re.fullmatch(r"(?:(.+?\.pdf)\s+)?p\.\s*(\d+)(?:\s*-\s*(\d+))?", part)
        if not m:
            raise ValueError(f"Can't read expected_source part: {part!r}")
        current = m.group(1) or current
        first = int(m.group(2))
        last = int(m.group(3) or first)
        groups.append((current, set(range(first, last + 1))))

    return groups


def matches(chunk, group):
    source, pages = group
    return chunk["source"] == source and chunk["page"] in pages


# ---------------------------------------------------------------------------
# Answer checks
# ---------------------------------------------------------------------------

def normalize(text):
    text = re.sub(r"\[\d+\]", " ", text)                  # citation markers
    text = text.replace("’", "'").replace("‘", "'")
    return " ".join(re.findall(r"[a-z0-9']+", text.lower()))


def expected_quote(expected_answer):
    """The text between the first and last double quote, if any."""
    text = expected_answer.replace("“", '"').replace("”", '"')
    start, end = text.find('"'), text.rfind('"')
    return text[start + 1:end] if 0 <= start < end else None


def is_not_found(answer):
    return normalize(NOT_FOUND) in normalize(answer)


def judge(question, expected, answer):
    response = with_retry(lambda: client.chat.completions.create(
        model=JUDGE_MODEL,
        messages=[
            {"role": "system", "content": JUDGE_INSTRUCTION},
            {"role": "user", "content":
                f"QUESTION:\n{question}\n\nREFERENCE ANSWER:\n{expected}\n\n"
                f"SYSTEM ANSWER:\n{answer}"},
        ],
        temperature=0,
        response_format={"type": "json_object"},
    ), "Judge")

    try:
        verdict = json.loads(response.choices[0].message.content)
        grade = verdict.get("grade", "").lower()
        if grade in ("correct", "partial", "incorrect"):
            return grade, verdict.get("reason", "")
    except json.JSONDecodeError:
        pass
    return "error", "judge reply could not be read"


# ---------------------------------------------------------------------------
# Scoring one question
# ---------------------------------------------------------------------------

def evaluate_row(row, k, use_judge):
    result = answer_question(row["question"], k)
    answer = result["answer"]
    qtype = row["type"]
    groups = parse_sources(row["expected_source"])

    scored = {
        "question": row["question"],
        "type": qtype,
        "answer": answer,
        "retrieved": "; ".join(f"{c['source']} p. {c['page']}" for c in result["retrieved_chunks"]),
        "cited": "; ".join(f"{s['source']} p. {s['page']}" for s in result["sources"]),
        "hit": "", "all": "", "cited_ok": "", "verbatim": "",
        "grade": "", "reason": "",
    }

    if groups:
        retrieved = result["retrieved_chunks"]
        found = [any(matches(c, g) for c in retrieved) for g in groups]
        scored["hit"] = any(found)
        scored["all"] = all(found)
        scored["cited_ok"] = any(matches(c, g) for c in result["cited_chunks"] for g in groups)

    if qtype == "not-in-documents":
        if is_not_found(answer):
            scored["grade"], scored["reason"] = "correct", "said it couldn't find it"
        else:
            scored["grade"], scored["reason"] = "incorrect", "answered instead of saying it couldn't find it"
    elif is_not_found(answer):
        scored["grade"], scored["reason"] = "incorrect", "said it couldn't find an answer that is in the documents"
    elif use_judge:
        scored["grade"], scored["reason"] = judge(row["question"], row["expected_answer"], answer)

    if qtype == "exact-wording":
        quote = expected_quote(row["expected_answer"])
        if quote:
            scored["verbatim"] = normalize(quote) in normalize(answer)

    return scored


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def pct(values):
    values = [v for v in values if v != ""]
    return f"{100 * sum(values) / len(values):3.0f}%" if values else "   -"


def summarize(results):
    by_type = defaultdict(list)
    for r in results:
        by_type[r["type"]].append(r)

    header = (f"{'type':<18}{'n':>3}  {'hit':>5}{'all':>6}{'cited':>7}"
              f"{'correct':>9}{'partial':>9}{'verbatim':>10}")
    lines = [header, "-" * len(header)]

    def row(name, rs):
        grades = [r["grade"] for r in rs if r["grade"]]
        correct = pct([g == "correct" for g in grades])
        partial = pct([g == "partial" for g in grades])
        return (f"{name:<18}{len(rs):>3}  {pct([r['hit'] for r in rs]):>5}"
                f"{pct([r['all'] for r in rs]):>6}{pct([r['cited_ok'] for r in rs]):>7}"
                f"{correct:>9}{partial:>9}{pct([r['verbatim'] for r in rs]):>10}")

    for name in sorted(by_type):
        lines.append(row(name, by_type[name]))
    lines.append("-" * len(header))
    lines.append(row("ALL", results))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Score the RAG pipeline on eval/questions.csv.")
    parser.add_argument("--k", type=int, default=TOP_K, help=f"chunks to retrieve (default {TOP_K})")
    parser.add_argument("--type", help="only run questions of this type, e.g. easy")
    parser.add_argument("--limit", type=int, help="only run the first N questions")
    parser.add_argument("--no-judge", action="store_true", help="skip AI grading of answers")
    args = parser.parse_args()

    with open(QUESTIONS_FILE, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["question"].strip()]
    if args.type:
        rows = [r for r in rows if r["type"] == args.type]
    if args.limit:
        rows = rows[:args.limit]
    if not rows:
        print("No questions to run.")
        return

    print(f"Evaluating {len(rows)} questions (k={args.k}, "
          f"model={GENERATION_MODEL}, judge={'off' if args.no_judge else JUDGE_MODEL})\n")

    results = []
    for i, row in enumerate(rows, start=1):
        r = evaluate_row(row, args.k, not args.no_judge)
        results.append(r)
        mark = {"correct": "OK  ", "partial": "PART", "incorrect": "FAIL"}.get(r["grade"], "    ")
        retrieval = "" if r["hit"] == "" else ("  retrieval:hit" if r["hit"] else "  retrieval:MISS")
        print(f"[{i:>2}/{len(rows)}] {mark} {r['question'][:60]}{retrieval}")
        if r["grade"] in ("partial", "incorrect"):
            print(f"         {r['reason']}")

    summary = summarize(results)
    print("\n" + summary)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = RESULTS_DIR / f"run-{stamp}.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)

    with open(RESULTS_DIR / f"run-{stamp}.txt", "w", encoding="utf-8") as f:
        f.write(f"k={args.k} embedding={EMBEDDING_MODEL} generation={GENERATION_MODEL} "
                f"judge={'off' if args.no_judge else JUDGE_MODEL} "
                f"type={args.type or 'all'} questions={len(rows)}\n\n{summary}\n")

    print(f"\nDetails saved to {out}")


if __name__ == "__main__":
    main()
