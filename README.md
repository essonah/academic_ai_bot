# Campus RAG Assistant

An assistant that answers faculty and staff questions from institutional documents (faculty guide, student handbook, course catalog and so on). It answers only from those documents, cites the page each fact came from, and warns when a source may be out of date. It runs from the terminal, as a local browser demo, or as a Google Chat app on Google Cloud Run.

It uses retrieval-augmented generation (RAG): documents are split into chunks and indexed by meaning, and for each question the most relevant chunks are given to a language model to answer from. Models run locally with Ollama (free, private) or through OpenAI. See [How it works](docs/how-it-works.md).

This guide sets up the project on your computer. Then see [Using the assistant](#using-the-assistant).

By the end of this guide, `python check_setup.py` will confirm that Python, the packages, your models (Ollama or OpenAI) and the local vector store all work.

**Time needed:** about 30 minutes.

---

## Step 1: Install Python (3.11 or newer)

Check whether you already have it. Open a terminal (Mac: the **Terminal** app; Windows: **PowerShell**) and run:

- **Mac:** `python3 --version`
- **Windows:** `py --version`

If it prints 3.11 or higher, skip to Step 2. Otherwise:

- **Mac:** download the installer from python.org/downloads and run it.
- **Windows:** download the installer from python.org/downloads. On the first screen, **tick "Add python.exe to PATH"** before clicking Install. This is the most common setup mistake on Windows.

Close and reopen the terminal afterwards, then check the version again.

## Step 2: Install VS Code

1. Download and install VS Code from code.visualstudio.com.
2. Open it, click the **Extensions** icon in the left bar (four squares), and install **Python** (by Microsoft).

## Step 3: Install Git (recommended)

Git keeps a history of your changes, which is useful for an independent study (and for showing your advisor your progress).

- **Mac:** run `git --version` in Terminal; if it isn't installed, macOS offers to install it.
- **Windows:** install from git-scm.com, keeping the default options.

If you use GitHub, make the repository **private**, since you'll eventually work with institutional documents. The included `.gitignore` already keeps your API key and documents out of Git.

## Step 4: Open the project

1. Unzip `campus-rag.zip` somewhere easy to find, such as your Documents folder.
2. In VS Code: **File > Open Folder**, and choose the `campus-rag` folder.
3. Open a terminal inside VS Code: **Terminal > New Terminal**. All the commands below go here.

## Step 5: Create a virtual environment

A virtual environment keeps this project's packages separate from everything else on your computer.

**Mac:**
```
python3 -m venv .venv
source .venv/bin/activate
```

**Windows (PowerShell):**
```
py -m venv .venv
.venv\Scripts\activate
```

When it's active, your terminal prompt starts with `(.venv)`. You need to activate it each time you open a new terminal; VS Code usually does this for you after the next step.

> **Windows error "running scripts is disabled on this system"?** Run this once, then try activating again:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

**Tell VS Code to use it:** press `Ctrl+Shift+P` (Mac: `Cmd+Shift+P`), choose **Python: Select Interpreter**, and pick the one that mentions `.venv`.

## Step 6: Install the packages

With `(.venv)` showing in your prompt:

```
pip install -r requirements.txt
```

This takes a minute or two. It installs:

| Package | What it's for |
|---|---|
| openai | Talks to Ollama or OpenAI: turning text into vectors (embeddings) and writing answers |
| python-dotenv | Loading your API key from the `.env` file |
| pypdf | Extracting text from PDFs |
| numpy | Vector math |
| chromadb | A local vector store, saved as files on your computer |

## Step 7: Choose your models

Make a copy of `.env.example` named `.env`:
- **Mac:** `cp .env.example .env`
- **Windows:** `copy .env.example .env`

### Option A: Ollama (free, local; the default)

Your documents never leave your computer, and there's no API key or bill.

1. Install Ollama from ollama.com and open it.
2. Download the two models:
   ```
   ollama pull llama3.2
   ollama pull nomic-embed-text
   ```
3. Leave `.env` as copied. `LLM_BASE_URL=http://localhost:11434/v1` tells the code to use Ollama.

Answers are slower and less polished than with OpenAI. For better answers, try a larger model (for example `ollama pull qwen2.5:7b`, then set `GENERATION_MODEL=qwen2.5:7b`).

### Option B: OpenAI (paid)

In `.env`, comment out the three Ollama lines, uncomment the OpenAI lines, and put your key from platform.openai.com/api-keys after `OPENAI_API_KEY=`. **Never share or commit the `.env` file.** Anyone with the key can use it at your expense.

**Whenever you change `EMBEDDING_MODEL`, rebuild the index** with `python -m app.index`. Vectors from different embedding models can't be mixed.

**OpenAI has no free tier.** Your account needs credit (platform.openai.com/settings/billing). Indexing a few hundred pages with `text-embedding-3-small` and asking questions with `gpt-4o-mini` costs cents. Test with sample, non-sensitive documents until you've confirmed your institution allows sending its documents to OpenAI.

## Step 8: Check everything works

```
python check_setup.py
```

A working setup ends with:

```
All checks passed. Your environment is ready to build the RAG pipeline.
```

If something fails, the script tells you what's wrong and how to fix it. Common ones:

| Message | What it means |
|---|---|
| `... is not installed` | The virtual environment isn't active. Activate it (Step 5) and run the script again. |
| `error 401/403` on steps 4 or 5 | The API key is wrong or has been revoked. |
| `error 429` with `insufficient_quota` | Your OpenAI account has no credit. Add some under Billing. |
| `OpenAI is busy (error 503)` | OpenAI's servers are overloaded for a moment. The script retries; if it still fails, wait a minute. |
| `error 404` on steps 4 or 5 | Ollama: the model isn't downloaded; run the `ollama pull` it suggests. OpenAI: the model name has changed; update `EMBEDDING_MODEL` or `GENERATION_MODEL` in `.env`. |
| `Is Ollama running?` | Open the Ollama app, or run `ollama serve` in another terminal. |

---

## Using the assistant

Run these from the project folder, with `(.venv)` active.

**1. Build the index.** Put your PDFs in `data/docs/`, then:

```
python -m app.index
```

This reads every PDF, splits it into chunks, embeds them and saves them in `index/`. Run it again whenever you add, remove or change a document, or change `EMBEDDING_MODEL`. Vectors are cached, so rebuilding after adding one document only embeds that document. Only PDFs are indexed for now.

**2. Ask questions.**

```
python -m app.ask "When are my textbook lists due?"
python -m app.ask                      # type several questions in a row
```

```
According to [1], course materials lists, including textbook lists, are due in Self Service
no later than July 1 for the fall semester and December 1 for the spring semester.

Sources:
  [1] Faculty Guide.pdf (date not stated), page 17

  Note: Faculty Guide.pdf: This document doesn't state a date, so it may not reflect current policy.
```

**3. Measure quality.**

```
python -m app.evaluate
```

This runs every question in `eval/questions.csv`, scores retrieval, citations and answers, and saves the results to `eval/results/`. See [docs/evaluation.md](docs/evaluation.md).

## Further documentation

| Guide | Read it to |
|---|---|
| [How it works](docs/how-it-works.md) | Understand the pipeline and each module before changing the code |
| [Evaluation](docs/evaluation.md) | Write test questions, run the evaluation and read the scores |
| [Deploying to Google Chat](docs/deploying-to-google-chat.md) | Run the assistant on Cloud Run behind a Google Chat app |
| [Switching to Ollama](docs/switching-to-ollama.md) | See how and why the project moved to local models, and how to switch back |

---

## Try it in a browser (demo page)

To show the assistant to others without the terminal:

```
python -m app.demo
```

Then open http://localhost:8000. Type a question or click an example. You'll get the answer with clickable citations, plus the excerpts that were retrieved and how close each one was to the question. The page has no sign-in, so it's for local demos only. Don't deploy it.

Each source links to its page of the PDF (served from `data/docs/` by the demo), so you can check the answer.

## Citation links

Answers in the terminal, the demo page and Google Chat link each source to its PDF page, like `Faculty%20Guide.pdf#page=17`. Tell the app where the PDFs are hosted in one of two ways:

- **One folder or website that serves the files by name:** set `DOCS_BASE_URL=https://example.edu/campus-docs/` in `.env` (or as a Cloud Run environment variable).
- **A separate URL per file (Google Drive, SharePoint):** create `data/doc_links.csv`:

  ```
  source,url
  Faculty Guide.pdf,https://drive.google.com/file/d/FILE_ID/view
  ```

  `source` must match the PDF's file name exactly. This file is included when you deploy; the PDFs themselves are not.

Browser PDF viewers jump to the `#page=` number. Google Drive's preview opens the right file but may start at page 1. If the exact page matters, host the PDFs somewhere that serves them directly (a website or a public Cloud Storage bucket). Without either setting, citations stay plain text, except on the demo page.

## Document dates and out-of-date warnings

Policies change every year, so the indexer records each document's date in its chunks' metadata. It takes the academic year from the file name (`Faculty-Legislation-2026-27.pdf`). If the file name has none, it reads the first page, looking for either an academic year (`Student Handbook 2026-2027`) or an "Updated: July 1, 2026" line. `python -m app.index` ends with a list of every document's date, marking each one `current`, `OUT OF DATE` or `NO DATE`.

Answers name the edition of each source, for example `Faculty-Legislation-2026-27.pdf (2026-27 edition), page 12`. When a cited document is out of date or undated, a warning is added below the answer. This happens in the terminal, on the demo page and in Google Chat. A document is out of date:

- after its academic year ends (June 30 of the second year; change this with `ACADEMIC_YEAR_END=MM-DD`), or
- for documents with only an "updated" date, once that date is more than 365 days old (`MAX_DOC_AGE_DAYS`).

To fix a warning, replace the file with the current edition and rebuild the index. If a document doesn't state its date, set the date yourself in `data/doc_dates.csv`, then rebuild:

```
source,edition,updated,valid_until
Quick Syllabus Guide.pdf,,2026-08-15,
```

## Project layout

```
campus-rag/
├── app/
│   ├── index.py          Build the vector index: python -m app.index
│   ├── ingest.py         Extract text from PDFs, page by page
│   ├── doc_dates.py      Find each document's edition/date and whether it's out of date
│   ├── chunker.py        Split pages into overlapping 1000-character chunks
│   ├── embeddings.py     Model client (Ollama or OpenAI), retries, embedding
│   ├── ask.py            Answer a question with citations: python -m app.ask
│   ├── links.py          Turn citations into links to PDF pages
│   ├── evaluate.py       Score the assistant on eval/questions.csv: python -m app.evaluate
│   ├── demo.py           Local browser demo: python -m app.demo
│   ├── templates/        The demo page's HTML
│   └── server.py         Google Chat endpoint, run on Cloud Run
├── data/
│   ├── docs/             Your source PDFs (kept out of Git)
│   ├── doc_links.csv     Optional: a URL per PDF, for citation links
│   └── doc_dates.csv     Optional: dates for documents that don't state one
├── eval/
│   ├── questions.csv     Test questions with expected answers and sources
│   └── results/          One summary (.txt) and detail (.csv) file per evaluation run
├── index/                The vector store and embedding cache (rebuilt by app.index; not in Git)
├── docs/                 Further documentation (see above)
├── check_setup.py        Confirms your environment works
├── test_ingestion.py     Prints page and chunk counts without calling any model
├── Dockerfile            Container for Cloud Run
├── .gcloudignore         Files left out of the Cloud Run upload
├── requirements.txt      Python packages
├── .env.example          Template for model and other settings
└── .env                  Your settings and key (you create this; never commit it)
```

## Settings reference

All settings go in `.env` locally, or as environment variables on Cloud Run.

| Variable | Default | What it does |
|---|---|---|
| `LLM_BASE_URL` | unset (OpenAI) | Set to `http://localhost:11434/v1` to use Ollama |
| `OPENAI_API_KEY` | | Needed only for OpenAI |
| `EMBEDDING_MODEL` | `nomic-embed-text` (Ollama) / `text-embedding-3-small` (OpenAI) | Changing it requires `python -m app.index` |
| `GENERATION_MODEL` | `llama3.2` / `gpt-4o-mini` | Writes the answers |
| `JUDGE_MODEL` | same as `GENERATION_MODEL` | Grades answers in `app.evaluate` |
| `DOCS_BASE_URL` | unset | Where PDFs are hosted, for citation links |
| `ACADEMIC_YEAR_END` | `06-30` | When an academic-year edition goes out of date |
| `MAX_DOC_AGE_DAYS` | `365` | When an "updated" date counts as out of date |
| `DOC_LINKS_FILE`, `DOC_DATES_FILE` | `data/doc_links.csv`, `data/doc_dates.csv` | Alternative locations for those files |
| `DEMO_PORT` | `8000` | Port for `app.demo` |
| `CHAT_AUDIENCE`, `ADDONS_SERVICE_ACCOUNT`, `SKIP_CHAT_AUTH` | | Google Chat server only. See [Deploying to Google Chat](docs/deploying-to-google-chat.md). |

## Before moving on

1. **Add a few documents** to `data/docs/`: 5 to 10 non-sensitive PDFs are plenty to start.
2. **Grow your evaluation set.** Add real questions faculty and staff might ask about those documents to `eval/questions.csv`, along with the correct answers and which document contains each one. Aim for 20 to 30 to begin with. These become your benchmark for every design choice you make later. See [docs/evaluation.md](docs/evaluation.md) for the format.
