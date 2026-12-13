# How the assistant works

This explains what happens between adding a PDF to `data/docs/` and getting a cited answer back. It is for anyone reading or changing the code.

The pipeline has two stages:

1. **Indexing** (`python -m app.index`), run whenever the documents change. It turns every document into searchable vectors and saves them in `index/`.
2. **Answering** (`app/ask.py`), run for every question. It finds the most relevant passages and asks a language model to answer from them alone, with citations.

```
INDEXING (python -m app.index)

data/docs/*.pdf ──► ingest.py ──► chunker.py ──► embeddings.py ──► ChromaDB (index/)
                    pages +       1000-char       one vector         vectors + text +
                    dates         chunks          per chunk          source/page/date

ANSWERING (answer_question)

question ──► embed ──► 5 nearest chunks ──► prompt ──► LLM ──► answer with [1][2]
                       from ChromaDB        (excerpts            │
                                            + dates)             ▼
                                                     sources, page links, date warnings
                                                     (added by code, not the model)
```

---

## Stage 1: Indexing

Entry point: `build_index()` in `app/index.py`.

### 1. Extract text (`app/ingest.py`)

`load_documents()` finds every `.pdf` under `data/docs/` (including subfolders) and `extract_pdf()` reads it page by page with `pypdf`. Each page becomes:

```python
{"source": "Faculty Guide.pdf", "page": 17, "text": "...",
 "edition": "", "updated": "", "valid_until": "", "date_basis": ""}
```

`clean_text()` collapses runs of whitespace and non-breaking spaces into single spaces. Blank pages (for example, scanned images with no text layer) are skipped.

> Only PDFs are indexed at the moment. `.txt` and `.md` files in `data/docs/` are ignored.

### 2. Find each document's date (`app/doc_dates.py`)

`document_dates()` runs once per document, using its file name and first page. The first match wins:

1. A row for the file in `data/doc_dates.csv` (manual override).
2. An academic year in the file name, e.g. `Faculty-Legislation-2026-27.pdf`.
3. An academic year or an "Updated: July 1, 2026" line on the first page.

The result is copied onto every page of that document. See [Document dates](../README.md#document-dates-and-out-of-date-warnings) in the README for the rules.

### 3. Split into chunks (`app/chunker.py`)

`chunk_documents()` cuts each page into pieces of up to **1,000 characters**, with **200 characters of overlap** so a sentence on a boundary appears whole in at least one chunk. Chunks never span two pages, so every chunk has exactly one page number to cite.

Each chunk ID looks like `Faculty Guide.pdf_page_17_chunk_0`.

### 4. Embed (`app/embeddings.py`, `app/index.py`)

Each chunk's text is turned into a vector (a list of numbers that captures its meaning) by the embedding model: `nomic-embed-text` with Ollama, or `text-embedding-3-small` with OpenAI. Chunks are sent 100 at a time.

`embed_with_cache()` saves every vector to `index/embedding_cache.jsonl` as soon as it is made, keyed by `sha256(model name + chunk text)`. This means:

- An interrupted run (lost connection, out of OpenAI credit) picks up where it stopped.
- Adding one document only embeds that document's chunks.
- Switching embedding models never mixes old and new vectors, because the model name is part of the key.

### 5. Store (`app/index.py`)

The `campus_docs` ChromaDB collection is **deleted and rebuilt from scratch** on every run, so removed or edited documents leave nothing behind. It uses cosine distance. Each item stores the vector, the chunk text, and its `source`, `page`, `edition`, `updated` and `valid_until`.

The run ends by listing every document as `current`, `OUT OF DATE` or `NO DATE`.

---

## Stage 2: Answering

Entry point: `answer_question(question)` in `app/ask.py`. The terminal (`app/ask.py`), the demo page (`app/demo.py`) and Google Chat (`app/server.py`) all call this same function.

### 1. Retrieve

`retrieve()` embeds the question with the same embedding model and asks ChromaDB for the **5 closest chunks** (`TOP_K = 5`). Each comes back with a distance: 0 means the same meaning, higher is less related. It also works out each chunk's `freshness()` for today's date: `current`, `stale` or `undated`.

### 2. Build the prompt

`build_prompt()` numbers the chunks and gives each one a header with its source, page and date status:

```
Today's date: December 07, 2026

Excerpts:

[1] (Source: Faculty Guide.pdf, page 17; date not stated in the document)
Course materials lists ... are due in Self Service no later than July 1 ...

[2] (Source: Faculty-Legislation-2026-27.pdf, page 12; 2026-27 edition, current)
...

Question: When are my textbook lists due?
```

### 3. Generate

`generate()` sends this to the generation model (`llama3.2` with Ollama, `gpt-4o-mini` with OpenAI) at temperature 0, with the rules in `SYSTEM_INSTRUCTION`:

- Use only the excerpts; never outside knowledge.
- Cite every statement as `[1]`, `[2][3]`.
- If the answer isn't there, reply exactly: *"I couldn't find this in the available documents."*
- Quote exact wording when asked for it (e.g. syllabus language).
- Name the document and edition a policy comes from, and flag out-of-date sources.

### 4. Attach sources and warnings (code, not the model)

After the model replies, `answer_question()`:

- reads the `[n]` markers in the answer and keeps only the chunks that were actually cited;
- builds a link to each cited page with `source_url()` (`app/links.py`), if a document host is configured;
- adds a warning for each cited document that is out of date or undated (`date_notes()`).

Warnings are added by code on purpose, so users are always told about an old source even if the model forgets to mention it.

It returns:

```python
{
  "question": "...",
  "answer": "... [1]",
  "sources": [{"number": 1, "source": "Faculty Guide.pdf", "page": 17,
               "url": "...#page=17" or None, "freshness": {...}}],
  "date_notes": ["Faculty Guide.pdf: This document doesn't state a date, ..."],
  "cited_chunks": [...],      # chunks the answer cited
  "retrieved_chunks": [...],  # all 5 retrieved, with distances
}
```

---

## The three front ends

| | `app/ask.py` | `app/demo.py` | `app/server.py` |
|---|---|---|---|
| Run with | `python -m app.ask "question"` | `python -m app.demo` | gunicorn on Cloud Run |
| For | Development and testing | Showing the assistant to people locally | Google Chat users |
| Shows | Answer, sources, warnings | Answer, sources, all 5 retrieved chunks with distances, response time | Answer, linked sources, ⚠️ warnings |
| Sign-in | — | **None. Local only; don't deploy.** | Verifies every request is signed by Google Chat |
| PDF links | `DOCS_BASE_URL` / `doc_links.csv` | Same, or serves `data/docs/` itself at `/docs/` | `DOCS_BASE_URL` / `doc_links.csv` |

See [Deploying to Google Chat](deploying-to-google-chat.md) for the server.

---

## Module reference

| File | Responsibility | Key names |
|---|---|---|
| `app/ingest.py` | PDF text extraction | `load_documents()`, `extract_pdf()`, `clean_text()` |
| `app/doc_dates.py` | Document dates and staleness | `document_dates()`, `freshness()` |
| `app/chunker.py` | Splitting pages into chunks | `chunk_documents(chunk_size=1000, overlap=200)` |
| `app/embeddings.py` | Model client (Ollama or OpenAI), retries, embedding | `client`, `USING_LOCAL`, `EMBEDDING_MODEL`, `with_retry()`, `embed_documents()`, `embed_query()` |
| `app/index.py` | Building and opening the vector store | `build_index()`, `get_collection()`, `embed_with_cache()` |
| `app/ask.py` | Retrieval, prompting, generation | `answer_question()`, `retrieve()`, `TOP_K`, `GENERATION_MODEL`, `SYSTEM_INSTRUCTION` |
| `app/links.py` | Citation links to PDF pages | `source_url()` |
| `app/evaluate.py` | Scoring against `eval/questions.csv` | see [Evaluation](evaluation.md) |
| `app/demo.py` + `app/templates/demo.html` | Local browser demo | |
| `app/server.py` | Google Chat endpoint | `on_event()`, `verify_request()`, `format_reply()` |
| `check_setup.py` | Environment check | |
| `test_ingestion.py` | Prints page and chunk counts and the first chunk, without calling any model | |

### Error handling and retries

All model calls go through `with_retry()`, which tries up to 5 times:

- **Connection errors:** retried with a growing wait. With Ollama, the last failure prints "Is Ollama running?".
- **429 (rate limit):** waits 20 seconds and retries, except `insufficient_quota` (no OpenAI credit), which stops immediately.
- **500, 502, 503:** retried with a growing wait.
- **Anything else** (401, 404, ...): raised straight away.

---

## Things to know before changing it

- **Changing the embedding model, chunk size or overlap needs a rebuild:** `python -m app.index`.
- **Changing the generation model, `TOP_K` or the prompt does not.** Re-run the evaluation instead.
- `TOP_K` can be tried without editing code: `python -m app.evaluate --k 8`.
- The chunker splits on character count, not sentences, so chunks can start or end mid-word. The overlap keeps this from losing information.
- `nomic-embed-text` retrieves better with `search_document: ` / `search_query: ` prefixes, which aren't added yet. See [Switching to Ollama](switching-to-ollama.md#limitations-and-open-questions).
