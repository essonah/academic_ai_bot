# Switching from OpenAI to Ollama

This records how the project moved from OpenAI's paid API to local models run by [Ollama](https://ollama.com). It covers what changed and why, how it was checked, and how to switch back.

**Summary:** Ollama accepts the same requests as OpenAI's API at `http://localhost:11434/v1`. The code still uses the `openai` Python library but sends requests to Ollama when `LLM_BASE_URL` is set. No new packages were needed. OpenAI still works: unset `LLM_BASE_URL` and rebuild the index.

| | Before (OpenAI) | After (Ollama) |
|---|---|---|
| Embedding model | `text-embedding-3-small` (1536 dimensions) | `nomic-embed-text` (768 dimensions) |
| Generation model | `gpt-4o-mini` | `llama3.2` (3B parameters) |
| Grading model (evaluation) | `gpt-4o-mini` | same as generation model |
| Cost | Pay per request | Free |
| Where documents go | Sent to OpenAI's servers | Stay on this computer |
| API key | Required | Not needed |

---

## Why this approach

Two ways to switch were considered:

1. **Use Ollama's own library (`ollama` package) and rewrite the API calls.** More code changes, and you lose the ability to switch back easily.
2. **Point the existing `openai` client at Ollama.** Ollama mimics OpenAI's `/v1/embeddings` and `/v1/chat/completions` endpoints, so the existing calls (`client.embeddings.create`, `client.chat.completions.create`) work unchanged. **This is what was done.**

With option 2, all the switching happens in one place, where the client is created in `app/embeddings.py`. Changing provider is then just a matter of editing `.env`.

---

## The process, step by step

### 1. Check what was already installed

```
which ollama                              # /usr/local/bin/ollama
curl -s localhost:11434/api/version       # {"version":"0.40.16"}, so the server is running
ollama list
```

`llama3.2`, `phi3`, `deepseek-r1:1.5b` and `gemma3:270m` were already downloaded. No embedding model was installed.

### 2. Download an embedding model

```
ollama pull nomic-embed-text
```

`nomic-embed-text` (274 MB) is a widely used local embedding model that Ollama supports through its `/v1/embeddings` endpoint. It produces 768-number vectors.

### 3. Confirm the vector store could handle the new vector size

The old index held 1536-number vectors and the new ones have 768. Two parts of `app/index.py` already handle this:

- `build_index()` deletes and recreates the Chroma collection on every build, so old vectors never mix with new ones.
- The embedding cache key is `sha256(EMBEDDING_MODEL + text)`, so changing the model automatically skips the old cached OpenAI vectors.

No change was needed beyond rebuilding the index.

### 4. Check the prompt fits in the model's context window

Each question sends `TOP_K = 5` chunks of up to 1000 characters each, about 1,300 tokens plus the instructions. That fits easily within Ollama's default context window, so no context setting was needed.

### 5. Change the code

See [Code changes](#code-changes) below.

### 6. Change the configuration

See [Configuration](#configuration) below.

### 7. Verify

See [Verification](#verification) below.

---

## Code changes

### `app/embeddings.py`: where the client is created (the main change)

Before:

```python
client = openai.OpenAI(api_key=os.environ["OPENAI_API_KEY"], max_retries=0)

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
```

After:

```python
# Set LLM_BASE_URL to use a local, OpenAI-compatible server such as Ollama
# (http://localhost:11434/v1). Leave it empty to use OpenAI itself.
BASE_URL = os.getenv("LLM_BASE_URL", "").strip() or None
USING_LOCAL = BASE_URL is not None

client = openai.OpenAI(
    base_url=BASE_URL,
    # Ollama ignores the key but the library requires one.
    api_key=os.getenv("OPENAI_API_KEY", "").strip() or ("ollama" if USING_LOCAL else None),
    max_retries=0,
    # Local models are slower than OpenAI, especially on the first call
    # while the model loads into memory.
    timeout=300 if USING_LOCAL else 60,
)

EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL",
    "nomic-embed-text" if USING_LOCAL else "text-embedding-3-small"
)
```

What this does:

- **`base_url`:** When set, every request goes to Ollama instead of `api.openai.com`. When `None`, the library uses OpenAI as before.
- **API key:** The old code used `os.environ["OPENAI_API_KEY"]`, which crashes if the key is missing. Ollama doesn't check the key, but the `openai` library refuses to start without one, so a placeholder (`"ollama"`) is used.
- **Timeout:** A 300-second limit when local, because the first request loads the model into memory and can take a while.
- **`USING_LOCAL`:** Other modules import this flag to pick sensible default models.

`with_retry()` also gained a clearer message when Ollama can't be reached:

```python
except openai.APIConnectionError:
    if attempt == attempts - 1:
        if USING_LOCAL:
            print(f"{what}: can't reach {BASE_URL}. Is Ollama running? "
                  "Start the Ollama app or run: ollama serve")
        raise
```

### `app/ask.py`: default generation model

```python
from app.embeddings import USING_LOCAL, client, embed_query, with_retry

GENERATION_MODEL = os.getenv("GENERATION_MODEL", "llama3.2" if USING_LOCAL else "gpt-4o-mini")
```

### `app/evaluate.py`: grading model

```python
JUDGE_MODEL = os.getenv("JUDGE_MODEL", GENERATION_MODEL)   # was "gpt-4o-mini"
```

Before, evaluation always graded with `gpt-4o-mini`, which would have failed against Ollama. Grading now uses the same model as answering by default. Set `JUDGE_MODEL` in `.env` to grade with a different, stronger model.

### `app/index.py`: comment only

`# we supply our own OpenAI embeddings` became `# we supply our own embeddings`.

### `check_setup.py`: setup check

- Reads `LLM_BASE_URL`. When it's set, it **skips the API key check** and prints `Using a local server at http://localhost:11434/v1`.
- Creates its test client with `base_url`, a placeholder key and a 300-second timeout.
- New hints in `api_hint()` for local mode: a 404 means the model isn't downloaded, so it suggests `ollama pull <model>`.
- If it can't connect, it now says "is Ollama running? Start the app or run: ollama serve" instead of "check your internet connection and API key."

### `requirements.txt`

No new packages. The comment on `openai` now reads `# client for Ollama (OpenAI-compatible) or OpenAI`.

---

## Configuration

### `.env` (your local file, not committed)

The OpenAI model lines were commented out and three lines were added at the end. `OPENAI_API_KEY` was left as it was.

```
# EMBEDDING_MODEL=text-embedding-3-small
# GENERATION_MODEL=gpt-4o-mini

# Ollama (local). Comment these three out to go back to OpenAI.
LLM_BASE_URL=http://localhost:11434/v1
EMBEDDING_MODEL=nomic-embed-text
GENERATION_MODEL=llama3.2
```

When `LLM_BASE_URL` is set, an OpenAI key in `.env` is still sent, but only to Ollama, which ignores it. It is never sent to OpenAI.

### `.env.example` (committed template)

Rewritten to show both providers, with Ollama active and OpenAI commented out:

```
# --- Option A: Ollama (free, runs on your computer; documents never leave it) ---
# Install from ollama.com, then run:  ollama pull llama3.2  &&  ollama pull nomic-embed-text
LLM_BASE_URL=http://localhost:11434/v1
EMBEDDING_MODEL=nomic-embed-text
GENERATION_MODEL=llama3.2

# --- Option B: OpenAI (paid) ---
# Comment out the three lines above, then uncomment these and add your key.
# OPENAI_API_KEY=""
# EMBEDDING_MODEL=text-embedding-3-small
# GENERATION_MODEL=gpt-4o-mini

# After changing EMBEDDING_MODEL, rebuild the index: python -m app.index
```

### `README.md`

- "Step 7: Add your API key" became **"Step 7: Choose your models"**, with Option A (Ollama, the default) and Option B (OpenAI).
- Added a note that the index must be rebuilt whenever `EMBEDDING_MODEL` changes.
- Added two troubleshooting rows: 404 errors (model not downloaded) and "Is Ollama running?".
- The intro sentence and the `openai` package description now mention both providers.

---

## Verification

**1. Setup check:** `python check_setup.py`

The first run failed at step 4 with `404 - model 'nomic-embed-text' not found`, because the model was still downloading. The new hint correctly suggested `ollama pull nomic-embed-text`. After the download finished:

```
3. .env file and API key
  [OK]   Using a local server at http://localhost:11434/v1 (no API key needed)
4. Embedding model (nomic-embed-text)
  [OK]   Got a vector with 768 numbers
5. Generation model (llama3.2)
  [OK]   Model replied: 'setup works'
6. Local vector store (ChromaDB)
  [OK]   Stored and searched test vectors

All checks passed. Your environment is ready to build the RAG pipeline.
```

**2. Rebuild the index:** `python -m app.index`

All 4,146 chunks were embedded with `nomic-embed-text`, and 4,166 chunks were stored in `index/`.

**3. Ask a question from start to finish:** `python -m app.ask "When are my textbook lists due?"`

```
According to [1], course materials lists, including textbook lists, are due in Self Service
no later than July 1 for the fall semester and December 1 for the spring semester.

Sources:
  [1] Faculty Guide.pdf, page 17
```

This matches the expected answer in `eval/questions.csv`. It took about 32 seconds, most of it loading the models on the first request.

**Not yet done:** a full run of `python -m app.evaluate` to compare answer quality with the earlier OpenAI results in `eval/results/`.

---

## Switching back to OpenAI

1. In `.env`, comment out `LLM_BASE_URL`, `EMBEDDING_MODEL=nomic-embed-text` and `GENERATION_MODEL=llama3.2`, and uncomment the OpenAI model lines.
2. Make sure `OPENAI_API_KEY` is set.
3. Rebuild the index: `python -m app.index`. The cache still holds the old OpenAI vectors, so this should take seconds and cost nothing.
4. Run `python check_setup.py`.

---

## Limitations and open questions

- **Cloud Run deployment doesn't work with Ollama as it is.** The container on Cloud Run can't reach Ollama on your laptop, and the index baked into the image (`COPY index/ index/` in the `Dockerfile`) now holds Ollama vectors. To deploy, either switch back to OpenAI and rebuild the index before building the image, or run Ollama somewhere the server can reach and set `LLM_BASE_URL` to that address.
- **Speed and the Google Chat time limit.** Google Chat waits at most 30 seconds for a reply (and `gunicorn --timeout 30` matches that). The first local request took about 32 seconds. Later requests are faster once the models are loaded, but a slow machine could still go over.
- **Answer quality.** `llama3.2` is a 3B-parameter model and will be weaker than `gpt-4o-mini` on harder or multi-part questions. Because grading now uses the same model by default, evaluation scores are less reliable too. To improve quality, try a larger model, for example `ollama pull qwen2.5:7b` and then `GENERATION_MODEL=qwen2.5:7b`. Changing only the generation model needs no index rebuild.
- **Possible improvement:** `nomic-embed-text` retrieves better when texts start with `search_document: ` and questions with `search_query: `. The code doesn't add these yet. Adding them would mean editing `embed_documents()` and `embed_query()` and rebuilding the index.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Is Ollama running?` / connection error | Ollama isn't running. Open the Ollama app, or run `ollama serve` in another terminal. |
| `error 404 ... model '...' not found` | The model isn't downloaded. Run `ollama pull <model name>`. |
| Answers cite the wrong documents after changing models | The index was built with a different embedding model. Run `python -m app.index`. |
| First question very slow | The models are loading into memory. Later questions are faster. |
