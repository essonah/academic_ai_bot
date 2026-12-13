import os
import time

import openai
from dotenv import load_dotenv

load_dotenv()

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


def with_retry(call, what="OpenAI"):
    """
    Run an API call, retrying when OpenAI is busy or rate-limited.

    429 means you hit a per-minute rate limit, so we wait before
    trying again. 500/502/503 are brief server hiccups, and a dropped
    connection is retried too.
    """

    attempts = 5

    for attempt in range(attempts):
        try:
            return call()

        except openai.APIConnectionError:
            if attempt == attempts - 1:
                if USING_LOCAL:
                    print(f"{what}: can't reach {BASE_URL}. Is Ollama running? "
                          "Start the Ollama app or run: ollama serve")
                raise
            wait = 2 * (attempt + 1)
            print(f"{what}: connection problem. Retrying in {wait}s...")
            time.sleep(wait)

        except openai.APIStatusError as e:
            if e.status_code not in (429, 500, 502, 503) or attempt == attempts - 1:
                raise

            # Out of credit won't fix itself by waiting, so stop instead.
            if e.status_code == 429 and "insufficient_quota" in str(e):
                print(f"{what}: your OpenAI account is out of credit. Progress is "
                      "saved; add credit at platform.openai.com and run again.")
                raise

            wait = 20 if e.status_code == 429 else 2 * (attempt + 1)
            reason = "rate limit reached" if e.status_code == 429 else "busy"
            print(f"{what}: {reason} (error {e.status_code}). Retrying in {wait}s...")
            time.sleep(wait)


def embed_text(text):
    """
    Generate an embedding for a piece of text.

    Args:
        text: Text to embed.

    Returns:
        List of floating-point numbers.
    """

    result = with_retry(lambda: client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=text,
    ), "Embedding")

    return result.data[0].embedding


def embed_documents(texts, batch_size=100):
    """
    Embed many document chunks, sending them in batches.

    Sending many texts per request is much faster than calling
    embed_document() once per chunk.

    Args:
        texts: List of strings to embed.
        batch_size: Texts per API request.

    Returns:
        List of embeddings, in the same order as texts.
    """

    vectors = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]

        result = with_retry(lambda: client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=batch,
        ), "Embedding")

        # Sort by index so vectors always line up with their texts.
        vectors.extend(d.embedding for d in sorted(result.data, key=lambda d: d.index))
        print(f"  Embedded {min(i + batch_size, len(texts))}/{len(texts)} chunks")

    return vectors


# This code embeds documents and questions the same way; these names are
# kept so the rest of the code doesn't need to change.
def embed_document(text):
    return embed_text(text)


def embed_query(question):
    return embed_text(question)
