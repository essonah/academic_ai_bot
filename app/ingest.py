from pathlib import Path
from pypdf import PdfReader
import re

from app.doc_dates import document_dates

def extract_pdf(file_path):
    """
    Extract text from a PDF document.

    Args:
        file_path: Path to the PDF file.

    Returns:
        List of dictionaries containing page text
        and source metadata.
    """

    reader = PdfReader(file_path)
    source = Path(file_path).name

    pages = []

    for page_number, page in enumerate(reader.pages, start=1):

        text = clean_text(page.extract_text() or "")

        if not text or not text.strip():
            continue

        pages.append({
            "source": source,
            "page": page_number,
            "text": text.strip()
        })

    # The edition / "last updated" date is on the title page; every page
    # of the document gets the same date metadata.
    dates = document_dates(source, pages[0]["text"] if pages else "")
    for p in pages:
        p.update(dates)

    return pages


def load_documents(directory="data/docs"):
    """
    Load all PDFs from the document directory.
    """

    documents = []

    directory = Path(directory)

    for file_path in sorted(directory.rglob("*.pdf")):

        print(f"Loading: {file_path.name}")

        pages = extract_pdf(file_path)

        documents.extend(pages)

    return documents


if __name__ == "__main__":

    documents = load_documents()

    print(f"\nLoaded {len(documents)} pages.")

    if documents:
        print("\nExample document:")
        print(documents[0]["text"][:500])

def clean_text(text):

    """

    Normalize whitespace in extracted PDF text.

    """

    # Replace non-breaking spaces

    text = text.replace("\u00a0", " ")

    # Collapse repeated whitespace into one space

    text = re.sub(r"\s+", " ", text)

    return text.strip()