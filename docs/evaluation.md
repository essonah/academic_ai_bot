# Evaluating the assistant

`app/evaluate.py` runs every question in `eval/questions.csv` through the assistant and scores the results. Run it after any change to the documents, models, chunking, `TOP_K` or prompt, and compare the score with earlier runs to see whether the change helped.

## Running it

Build the index first (`python -m app.index`), then:

```
python -m app.evaluate                  # every question
python -m app.evaluate --type easy      # one question type only
python -m app.evaluate --limit 5        # the first 5 questions (a quick check)
python -m app.evaluate --k 8            # retrieve 8 chunks instead of 5
python -m app.evaluate --no-judge       # retrieval and citation scores only; no AI grading
```

`--no-judge` is faster and, with OpenAI, cheaper. Use it while tuning retrieval.

## The question file

`eval/questions.csv` has one row per question:

| Column | What goes in it |
|---|---|
| `question` | Worded the way a faculty or staff member would ask it |
| `expected_answer` | The correct answer, written from the document |
| `expected_source` | Where the answer is, e.g. `Faculty Guide.pdf p. 17` (format below) |
| `type` | One of the five types below |
| `verified` | Mark once someone has checked the expected answer against the document. Not used by the script. |

### `expected_source` format

- One page: `Faculty Guide.pdf p. 17`
- Several pages: separate with `;`. A page with no file name belongs to the last file named: `Faculty Guide.pdf p. 9; p. 14`
- A range, where any page in it counts: `Final-Student-Handbook-2026-2027.pdf p. 28-29`
- Several documents: `A.pdf p. 22; B.pdf p. 1`
- Leave it empty for `not-in-documents` questions.

The file name must match the PDF exactly.

### Question types

| Type | Tests | How the answer is graded |
|---|---|---|
| `easy` | A single fact on one page | AI judge |
| `multi-page` | An answer spread over several pages of one document | AI judge |
| `multi-document` | An answer that needs two or more documents | AI judge |
| `exact-wording` | Quoting text word for word (e.g. required syllabus statements). Put the exact quote in double quotes in `expected_answer`. | AI judge, plus a `verbatim` check that the quoted text appears in the answer |
| `not-in-documents` | Questions the documents can't answer, to check the assistant doesn't make something up | By code: correct only if the answer is the exact "I couldn't find this" reply |

The current file has 37 questions: 19 easy, 6 multi-page, 5 exact-wording, 4 not-in-documents, 3 multi-document. None are marked verified yet.

## The scores

Each question gets:

| Score | Meaning | What a low score points to |
|---|---|---|
| `hit` | At least one expected page was among the retrieved chunks | Retrieval: chunking, embedding model, `TOP_K` |
| `all` | Every expected page or document was retrieved | Retrieval, especially for multi-page and multi-document questions |
| `cited` | The answer cited at least one expected page | The model ignoring or misusing the excerpts |
| `correct` / `partial` | The AI judge's grade against `expected_answer` | Generation: the model or the prompt (if retrieval was fine) |
| `verbatim` | (`exact-wording` only) The quote appears word for word | The model paraphrasing instead of quoting |

**Read retrieval first.** If `hit` is low, the right text never reached the model, so no prompt change will fix it. If `hit` is high but `correct` is low, look at the model or prompt.

An answer that says "I couldn't find this" for a question that *is* in the documents is always marked incorrect, without asking the judge.

### The AI judge

The judge is a language model that compares each answer with `expected_answer` and replies `correct`, `partial` or `incorrect`, with a one-line reason. It uses `JUDGE_MODEL` from `.env`, which defaults to the generation model.

With Ollama, the default judge is the same small `llama3.2` that wrote the answers, so its grades are less reliable. For results you'll report, set `JUDGE_MODEL` to a stronger model. Read the `reason` column for any grade that looks wrong.

## Output

The terminal shows one line per question (`OK`, `PART`, `FAIL`, plus `retrieval:MISS` when no expected page was retrieved), then a summary table by type:

```
type                n    hit   all  cited  correct  partial  verbatim
---------------------------------------------------------------------
easy               19    79%   74%    79%      74%      11%         -
---------------------------------------------------------------------
ALL                19    79%   74%    79%      74%      11%         -
```

Each run also saves two files to `eval/results/`, named by date and time:

- `run-YYYYMMDD-HHMMSS.txt`: the settings (k, embedding, generation and judge models, question type, count) and the summary table.
- `run-YYYYMMDD-HHMMSS.csv`: every question with its answer, retrieved and cited pages, scores and the judge's reason. Open this to see *why* questions failed.

## Results so far

| Run | Setup | Questions | hit | all | cited | correct | partial |
|---|---|---|---|---|---|---|---|
| `run-20261111-005513` | OpenAI: `text-embedding-3-small`, `gpt-4o-mini` (judge `gpt-4o-mini`), k=5 | 19 easy | 79% | 74% | 79% | 74% | 11% |

There is no full run with Ollama yet, nor a run of the other question types.

## Comparing changes fairly

- Change **one thing at a time** (model, `TOP_K`, chunk size, prompt) and run the same questions before and after.
- Keep the judge model the same across runs you compare.
- Rebuild the index after changing the embedding model or chunk settings, before evaluating.
- With a small question set, a difference of one or two questions (5 to 10 percentage points) may be noise. Look at which questions changed in the CSV, not just the totals.
