"""
Web server that lets the Google Chat app talk to the RAG pipeline.

Google Chat sends an HTTP POST to this server each time someone messages
the app. We check the request really came from Google Chat, answer the
question with answer_question(), and reply with the answer as JSON.

Run locally (skips the Google Chat sign-in check):
    SKIP_CHAT_AUTH=1 python -m app.server

On Cloud Run it is started by gunicorn (see Dockerfile).
"""

import logging
import os

from flask import Flask, abort, jsonify, request
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from app.ask import answer_question
from app.index import get_collection

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("campus-rag")

app = Flask(__name__)

# The URL Google Chat calls (your Cloud Run URL). Google signs each request
# with a token whose "audience" is this URL, so we only accept tokens for it.
CHAT_AUDIENCE = os.getenv("CHAT_AUDIENCE", "")

# Who is allowed to call us: Google Chat itself, or (for Chat apps set up as
# Google Workspace add-ons) the add-ons service account of your project.
ALLOWED_SENDERS = {"chat@system.gserviceaccount.com"}
if os.getenv("ADDONS_SERVICE_ACCOUNT"):
    ALLOWED_SENDERS.add(os.environ["ADDONS_SERVICE_ACCOUNT"])

SKIP_AUTH = os.getenv("SKIP_CHAT_AUTH") == "1"

# Open the index once at startup, so the first question isn't slow.
get_collection()


def verify_request():
    """Reject requests that weren't sent by Google Chat."""

    if SKIP_AUTH:
        return

    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer ") or not CHAT_AUDIENCE:
        abort(401)

    try:
        claims = id_token.verify_oauth2_token(
            header.removeprefix("Bearer "),
            google_requests.Request(),
            audience=CHAT_AUDIENCE,
        )
    except ValueError as e:
        log.warning("Rejected token: %s", e)
        abort(401)

    if claims.get("email") not in ALLOWED_SENDERS or not claims.get("email_verified"):
        log.warning("Rejected sender: %s", claims.get("email"))
        abort(403)


def format_reply(result):
    """Turn an answer_question() result into Chat message text."""

    text = result["answer"]
    if result["sources"]:
        lines = []
        for s in result["sources"]:
            label = f"{s['source']} ({s['freshness']['label']}), page {s['page']}"
            # Google Chat link syntax: <url|text>
            lines.append(f"[{s['number']}] " + (f"<{s['url']}|{label}>" if s["url"] else label))
        text += "\n\n*Sources*\n" + "\n".join(lines)
    if result["date_notes"]:
        text += "\n\n" + "\n".join(f"⚠️ {note}" for note in result["date_notes"])
    return text


def reply(event, text):
    """
    Wrap the text in the response format Google Chat expects.

    Chat apps built as Google Workspace add-ons send events nested under
    "chat" and need the reply wrapped in hostAppDataAction; older-style
    Chat apps take a plain {"text": ...}.
    """

    if "chat" in event:
        return jsonify({
            "hostAppDataAction": {
                "chatDataAction": {
                    "createMessageAction": {"message": {"text": text}}
                }
            }
        })
    return jsonify({"text": text})


@app.post("/")
def on_event():
    verify_request()
    event = request.get_json(silent=True) or {}

    # Find the message in either event format.
    if "chat" in event:
        chat = event["chat"]
        if "addedToSpacePayload" in chat:
            return reply(event, GREETING)
        message = chat.get("messagePayload", {}).get("message", {})
    else:
        if event.get("type") == "ADDED_TO_SPACE":
            return reply(event, GREETING)
        if event.get("type") != "MESSAGE":
            return jsonify({})
        message = event.get("message", {})

    # argumentText is the message without the "@Campus Assistant" mention.
    question = (message.get("argumentText") or message.get("text") or "").strip()
    if not question:
        return reply(event, "Ask me a question about the campus documents.")

    try:
        result = answer_question(question)
        return reply(event, format_reply(result))
    except Exception:
        log.exception("Failed to answer: %s", question)
        return reply(event, "Sorry, something went wrong answering that. Please try again.")


@app.get("/")
def health():
    return "ok"


GREETING = (
    "Hi! Ask me questions about the faculty guide, handbook, catalog and other "
    "campus documents. I answer only from those documents and cite my sources."
)


if __name__ == "__main__":
    app.run(port=int(os.getenv("PORT", "8080")), debug=True)
