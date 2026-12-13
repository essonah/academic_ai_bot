from app.ingest import load_documents
from app.chunker import chunk_documents


def main():

    print("Loading documents...")

    documents = load_documents()

    print(f"Extracted {len(documents)} pages.")

    print("\nChunking documents...")

    chunks = chunk_documents(documents)

    print(f"Created {len(chunks)} chunks.")

    if chunks:

        print("\nFirst chunk:")
        print("-" * 50)

        print("Source:", chunks[0]["source"])
        print("Page:", chunks[0]["page"])
        print("Text:", chunks[0]["text"])

        print("-" * 50)


if __name__ == "__main__":
    main()