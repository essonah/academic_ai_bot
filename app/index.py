"""
Build the vector index from the documents in data/docs.

Run from the project folder:
    python -m app.index

This rebuilds the index from scratch every time, so run it again
whenever you add, remove, or change a document.
"""

import hashlib
import json
from pathlib import Path

import chromadb

from app.ingest import load_documents
from app.chunker import DATE_FIELDS, chunk_documents
from app.doc_dates import freshness
from app.embeddings import EMBEDDING_MODEL, embed_documents

INDEX_DIR = "index"
COLLECTION_NAME = "campus_docs"

# Embeddings are saved here as they are created, keyed by the chunk's text,
# so an interrupted run (e.g. a daily quota) resumes where it stopped, and
# rebuilding after adding one document only embeds that document's chunks.
CACHE_FILE = Path(INDEX_DIR) / "embedding_cache.jsonl"


def _cache_key(text):
    return hashlib.sha256(f"{EMBEDDING_MODEL}\n{text}".encode()).hexdigest()


def _load_cache():
    cache = {}
    if CACHE_FILE.exists():
        with open(CACHE_FILE) as f:
            for line in f:
                try:
                    row = json.loads(line)
                    cache[row["key"]] = row["vector"]
                except (json.JSONDecodeError, KeyError):
                    pass  # skip a line cut off by an interrupted run
    return cache


def embed_with_cache(texts, batch_size=100):
    """
    Embed texts, reusing cached vectors and saving new ones after each batch.
    """

    cache = _load_cache()
    keys = [_cache_key(t) for t in texts]

    missing = list(dict.fromkeys(k for k in keys if k not in cache))
    text_for = dict(zip(keys, texts))
    print(f"{len(keys) - len(missing)} chunks already embedded, {len(missing)} to go.")

    CACHE_FILE.parent.mkdir(exist_ok=True)
    with open(CACHE_FILE, "a") as f:
        for i in range(0, len(missing), batch_size):
            batch = missing[i:i + batch_size]
            vectors = embed_documents([text_for[k] for k in batch], batch_size)
            for k, v in zip(batch, vectors):
                cache[k] = v
                f.write(json.dumps({"key": k, "vector": v}) + "\n")
            f.flush()
            print(f"  Progress: {min(i + batch_size, len(missing))}/{len(missing)} new chunks")

    return [cache[k] for k in keys]


def get_collection():
    """
    Open the saved collection (used by ask.py).
    """

    store = chromadb.PersistentClient(path=INDEX_DIR)
    return store.get_collection(COLLECTION_NAME, embedding_function=None)


def build_index(directory="data/docs"):
    """
    Load, chunk, embed, and store all documents.

    Returns:
        Number of chunks stored.
    """

    print("Loading documents...")
    documents = load_documents(directory)
    print(f"Extracted {len(documents)} pages.")

    chunks = chunk_documents(documents)
    print(f"Created {len(chunks)} chunks.")

    if not chunks:
        print(f"No text found. Add PDFs to {directory} and try again.")
        return 0

    print("\nEmbedding chunks...")
    vectors = embed_with_cache([c["text"] for c in chunks])

    store = chromadb.PersistentClient(path=INDEX_DIR)

    # Start fresh so deleted or edited documents don't leave old chunks behind.
    try:
        store.delete_collection(COLLECTION_NAME)
    except Exception:
        pass  # first run: nothing to delete

    collection = store.create_collection(
        COLLECTION_NAME,
        embedding_function=None,  # we supply our own embeddings
        configuration={"hnsw": {"space": "cosine"}},
    )

    # Chroma limits how many items one add() call can take, so add in batches.
    step = 1000
    for i in range(0, len(chunks), step):
        part = chunks[i:i + step]
        collection.add(
            ids=[c["id"] for c in part],
            embeddings=vectors[i:i + step],
            documents=[c["text"] for c in part],
            metadatas=[
                {"source": c["source"], "page": c["page"],
                 **{k: c.get(k, "") for k in DATE_FIELDS}}
                for c in part
            ],
        )

    print(f"\nStored {collection.count()} chunks in {INDEX_DIR}/")
    report_dates(documents)
    return collection.count()


def report_dates(documents):
    """Print each document's date and whether it is current today."""

    print("\nDocument dates:")
    seen = {}
    for d in documents:
        seen.setdefault(d["source"], d)
    for source, d in seen.items():
        f = freshness(d)
        flag = {"current": "current", "stale": "OUT OF DATE", "undated": "NO DATE"}[f["status"]]
        basis = f" (from {d['date_basis']})" if d.get("date_basis") else ""
        print(f"  [{flag}] {source}: {f['label']}{basis}")
    if any(freshness(d)["status"] != "current" for d in seen.values()):
        print("  Replace out-of-date files with the current edition, or give undated "
              "files a date in data/doc_dates.csv (see app/doc_dates.py).")


if __name__ == "__main__":
    build_index()
