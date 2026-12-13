"""
check_setup.py: confirms your development environment is ready.

Run it from the project folder with your virtual environment active:
    python check_setup.py

It checks, in order:
  1. Python version
  2. Required packages are installed
  3. Your .env file (OpenAI API key, or a local Ollama server)
  4. The embedding model works (used to index documents and questions)
  5. The generation model works (used to write answers)
  6. The local vector store (ChromaDB) works
"""

import os
import sys
import time

OK = "  [OK]  "
FAIL = "  [FAIL]"
problems = []


def step(title):
    print(f"\n{title}")


def fail(message, fix):
    print(f"{FAIL} {message}")
    print(f"         Fix: {fix}")
    problems.append(message)


def with_retry(call, what):
    """OpenAI sometimes answers 429/5xx ('busy'). Retry a few times before failing."""
    import openai

    for attempt in range(4):
        try:
            return call()
        except openai.APIStatusError as e:
            if (e.status_code in (429, 500, 502, 503) and attempt < 3
                    and "insufficient_quota" not in str(e)):
                wait = 2 * (attempt + 1)
                print(f"         {what}: OpenAI is busy (error {e.status_code}); retrying in {wait}s...")
                time.sleep(wait)
                continue
            raise


# 1. Python version -----------------------------------------------------------
step("1. Python version")
if sys.version_info >= (3, 10):
    print(f"{OK} Python {sys.version.split()[0]}")
else:
    fail(f"Python {sys.version.split()[0]} is too old",
         "install Python 3.11 or newer (see README.md, step 1).")

# 2. Packages -----------------------------------------------------------------
step("2. Packages")
missing = []
for module, package in [("openai", "openai"), ("dotenv", "python-dotenv"),
                        ("pypdf", "pypdf"), ("numpy", "numpy"), ("chromadb", "chromadb")]:
    try:
        __import__(module)
        print(f"{OK} {package}")
    except ImportError:
        missing.append(package)
        fail(f"{package} is not installed",
             "activate your virtual environment, then run: pip install -r requirements.txt")

if missing:
    print("\nStopping here: install the missing packages, then run this again.")
    sys.exit(1)

# 3. API key ------------------------------------------------------------------
step("3. .env file and API key")
from dotenv import load_dotenv

if not os.path.exists(".env"):
    fail("No .env file in this folder",
         "copy .env.example to .env and paste your API key into it (README.md, step 5).")
load_dotenv()

api_key = os.getenv("OPENAI_API_KEY", "").strip()
base_url = os.getenv("LLM_BASE_URL", "").strip() or None
local = base_url is not None
embed_model = os.getenv("EMBEDDING_MODEL", "nomic-embed-text" if local else "text-embedding-3-small")
gen_model = os.getenv("GENERATION_MODEL", "llama3.2" if local else "gpt-4o-mini")

import openai

if local:
    print(f"{OK} Using a local server at {base_url} (no API key needed)")
    client = openai.OpenAI(base_url=base_url, api_key=api_key or "ollama",
                           max_retries=0, timeout=300)
else:
    if not api_key or api_key == "paste-your-key-here":
        fail("OPENAI_API_KEY is missing",
             "put your key from platform.openai.com in .env, or set LLM_BASE_URL to use Ollama.")
        print("\nStopping here: add your API key, then run this again.")
        sys.exit(1)
    print(f"{OK} API key found (ends in ...{api_key[-4:]})")
    client = openai.OpenAI(api_key=api_key, max_retries=0)


def api_hint(e, setting):
    if local:
        if e.status_code == 404:
            model = embed_model if setting == "EMBEDDING_MODEL" else gen_model
            return f"the model isn't downloaded; run: ollama pull {model}"
        return f"check {setting} in .env and that Ollama is up to date."
    if e.status_code in (401, 403):
        return "your API key was rejected; check it in .env."
    if "insufficient_quota" in str(e):
        return "your OpenAI account has no credit; add some at platform.openai.com/settings/billing."
    return f"check {setting} in .env, or try again in a minute."


# 4. Embeddings ---------------------------------------------------------------
step(f"4. Embedding model ({embed_model})")
dims = None
try:
    result = with_retry(lambda: client.embeddings.create(
        model=embed_model,
        input=["How do I submit a reimbursement request?"],
    ), "embedding")
    dims = len(result.data[0].embedding)
    print(f"{OK} Got a vector with {dims} numbers")
except openai.APIStatusError as e:
    fail(f"Embedding call failed (error {e.status_code}): {e.message}",
         api_hint(e, "EMBEDDING_MODEL"))
except Exception as e:
    fail(f"Embedding call failed: {e}", ("is Ollama running? Start the app or run: ollama serve" if local else "check your internet connection and API key."))

# 5. Generation ---------------------------------------------------------------
step(f"5. Generation model ({gen_model})")
try:
    reply = with_retry(lambda: client.chat.completions.create(
        model=gen_model,
        messages=[{"role": "user", "content": "Reply with exactly: setup works"}],
        temperature=0,
    ), "generation")
    print(f"{OK} Model replied: {(reply.choices[0].message.content or '').strip()[:60]!r}")
except openai.APIStatusError as e:
    fail(f"Generation call failed (error {e.status_code}): {e.message}",
         api_hint(e, "GENERATION_MODEL"))
except Exception as e:
    fail(f"Generation call failed: {e}", ("is Ollama running? Start the app or run: ollama serve" if local else "check your internet connection and API key."))

# 6. Vector store -------------------------------------------------------------
step("6. Local vector store (ChromaDB)")
try:
    import chromadb

    store = chromadb.EphemeralClient()   # in memory only; nothing is saved
    col = store.create_collection("setup_check", embedding_function=None,
                                  configuration={"hnsw": {"space": "cosine"}})
    col.add(ids=["a", "b"], embeddings=[[1.0, 0.0], [0.0, 1.0]],
            documents=["about parking", "about payroll"])
    hit = col.query(query_embeddings=[[0.9, 0.1]], n_results=1)["documents"][0][0]
    assert hit == "about parking"
    print(f"{OK} Stored and searched test vectors")
except Exception as e:
    fail(f"ChromaDB test failed: {e}", "reinstall with: pip install --upgrade chromadb")

# Summary ---------------------------------------------------------------------
print("\n" + "-" * 60)
if problems:
    print(f"{len(problems)} problem(s) found. Fix them and run this script again.")
    sys.exit(1)
print("All checks passed. Your environment is ready to build the RAG pipeline.")
