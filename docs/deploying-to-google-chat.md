# Deploying to Google Chat

This describes how the assistant runs on Google Cloud Run behind a Google Chat app: what the server does, what goes into the container, the settings it needs, and the known limits.

> **Ollama won't work on Cloud Run as set up.** The container can't reach Ollama on your laptop. Before deploying, either switch to OpenAI and rebuild the index, or run Ollama on a server Cloud Run can reach and set `LLM_BASE_URL` to its address. See [Switching to Ollama](switching-to-ollama.md#limitations-and-open-questions).

## How it fits together

```
Google Chat user ──► Google Chat ──HTTPS POST + signed token──► Cloud Run (app/server.py)
                                                                   │ verify_request()
                                                                   │ answer_question()
                                                                   ▼
                     reply text ◄──────────── JSON ◄────────── index/ (baked into image)
                                                                   + OpenAI API
```

Each time someone messages the app, Google Chat sends a POST to the Cloud Run URL. `app/server.py`:

1. **Checks the request is genuine** (`verify_request()`): the `Authorization: Bearer` token must be signed by Google, issued for `CHAT_AUDIENCE`, and come from `chat@system.gserviceaccount.com` (or `ADDONS_SERVICE_ACCOUNT`). Otherwise it returns 401 or 403.
2. **Reads the question**, using `argumentText`, which leaves out the `@mention` of the app.
3. **Answers** with `answer_question()`, the same function the terminal uses.
4. **Replies** with the answer, a *Sources* list (linked to PDF pages if configured) and ⚠️ date warnings.

It understands both event formats Google Chat uses:

- **Classic Chat apps:** `{"type": "MESSAGE", "message": {...}}`, replied to with `{"text": ...}`.
- **Chat apps built as Google Workspace add-ons:** events under `"chat"`, replied to with `hostAppDataAction`.

When the app is added to a space, it posts a greeting. `GET /` returns `ok` as a health check.

## What goes into the container

The `Dockerfile` builds a Python 3.12 image with:

| Included | Left out (by `.gcloudignore`) |
|---|---|
| `app/` | `.env` (secrets go in Cloud Run settings instead) |
| `index/`, the prebuilt vector store | `index/embedding_cache.jsonl` (only needed for indexing; large) |
| `data/`, for `doc_links.csv` and `doc_dates.csv` | `data/docs/`, the PDFs themselves |
| `requirements.txt` packages | `eval/`, `.venv/`, `.git/` |

**The index is built on your computer and copied in.** Cloud Run never reads the PDFs. So after changing documents or the embedding model:

1. `python -m app.index`
2. Deploy again.

The server runs as `gunicorn --workers 1 --threads 8 --timeout 30`: one process holding one copy of the index, handling up to 8 questions at once, and giving up after Google Chat's 30-second limit.

## Settings (Cloud Run environment variables)

| Variable | Required | Value |
|---|---|---|
| `OPENAI_API_KEY` | Yes (OpenAI) | Your key. Store it in Secret Manager rather than as plain text. |
| `EMBEDDING_MODEL` | Yes | Must match the model the index was built with, e.g. `text-embedding-3-small` |
| `GENERATION_MODEL` | No | Defaults to `gpt-4o-mini` |
| `CHAT_AUDIENCE` | Yes | The URL Google Chat calls (your Cloud Run service URL). Without it, every request is rejected with 401. |
| `ADDONS_SERVICE_ACCOUNT` | Add-on apps only | The Workspace add-ons service account email shown in your Chat app configuration |
| `DOCS_BASE_URL` | No | Where the PDFs are hosted, for citation links. See [Citation links](../README.md#citation-links). |
| `ACADEMIC_YEAR_END`, `MAX_DOC_AGE_DAYS` | No | Out-of-date rules. See the README. |
| `SKIP_CHAT_AUTH` | **Never in production** | `1` turns off request checking, for local testing only |
| `LLM_BASE_URL` | Only for a reachable Ollama server | Leave unset to use OpenAI |

## Deploying

From the project folder, with the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) installed and signed in:

```
# 1. Build the index with the model Cloud Run will use
python -m app.index

# 2. Build and deploy from source (uses the Dockerfile and .gcloudignore)
gcloud run deploy campus-rag --source . --region us-central1 \
  --set-env-vars EMBEDDING_MODEL=text-embedding-3-small,GENERATION_MODEL=gpt-4o-mini \
  --set-secrets OPENAI_API_KEY=openai-api-key:latest
```

The service name `campus-rag`, region and secret name are examples. `--set-secrets` assumes you've created a secret called `openai-api-key` in Secret Manager.

Then:

3. Copy the service URL that the deploy prints and set it as the audience:
   ```
   gcloud run services update campus-rag --region us-central1 \
     --update-env-vars CHAT_AUDIENCE=https://campus-rag-xxxxx.run.app
   ```
4. In the Google Cloud console, enable the **Google Chat API** and, under its **Configuration** tab, set the app's HTTP endpoint URL to the same service URL.
5. Message the app in Google Chat to test it.

The service must allow unauthenticated invocations, because Google Chat calls it directly. The app checks Google's signed token itself.

## Testing the server locally

```
SKIP_CHAT_AUTH=1 python -m app.server
```

It listens on port 8080. Send it a message the way Google Chat would:

```
curl -s localhost:8080 -H 'Content-Type: application/json' \
  -d '{"type":"MESSAGE","message":{"argumentText":"When are my textbook lists due?"}}'
```

## Known limits

- **30-second limit.** Google Chat drops replies that take longer. With OpenAI, answers usually take a few seconds. A slow model or cold start can go over. If that happens, the user sees no reply.
- **Cold starts.** The first request after the service scales to zero loads the index before answering. Setting a minimum of one instance avoids this, at a cost.
- **No conversation memory.** Each message is answered on its own. Follow-up questions like "what about spring?" lack context.
- **Errors.** If answering fails, the user sees "Sorry, something went wrong answering that." The full error is in the Cloud Run logs.
- **Who can use it.** Anyone your Chat app is visible to can ask questions. Control this in the Chat app's visibility settings in the Google Cloud console.
