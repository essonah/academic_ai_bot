FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
# The prebuilt vector index (build it locally first with: python -m app.index).
# .gcloudignore leaves out the large embedding cache, which only indexing needs.
COPY index/ index/
# Optional data/doc_links.csv (citation links); .gcloudignore leaves out the PDFs.
COPY data/ data/

# One worker keeps a single copy of the index in memory; threads handle
# several questions at once. Timeout matches Google Chat's 30-second limit.
CMD exec gunicorn --bind :$PORT --workers 1 --threads 8 --timeout 30 app.server:app
