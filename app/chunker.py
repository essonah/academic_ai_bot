# Document date metadata (see app/doc_dates.py), copied onto every chunk.
DATE_FIELDS = ("edition", "updated", "valid_until")


def chunk_documents(documents, chunk_size=1000, overlap=200):
    """
    Split document pages into overlapping chunks.

    Args:
        documents: List of extracted document pages.
        chunk_size: Maximum characters per chunk.
        overlap: Number of overlapping characters.

    Returns:
        List of chunks with metadata.
    """

    if chunk_size <= 0 or not 0 <= overlap < chunk_size:
        raise ValueError("Require chunk_size > 0 and 0 <= overlap < chunk_size")

    chunks = []

    for document in documents:

        text = document["text"]

        start = 0
        chunk_number = 0

        while start < len(text):

            end = min(start + chunk_size, len(text))

            chunk_text = text[start:end].strip()

            if chunk_text:
                chunks.append({
                    "id": (
                        f"{document['source']}"
                        f"_page_{document['page']}"
                        f"_chunk_{chunk_number}"
                    ),
                    "text": chunk_text,
                    "source": document["source"],
                    "page": document["page"],
                    **{k: document.get(k, "") for k in DATE_FIELDS},
                })

            if end == len(text):
                break

            start = end - overlap
            chunk_number += 1

    return chunks