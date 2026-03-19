"""
Prometheus v1 — email_drafter compartment

Modes:
  COMPOSE — draft a fresh email to any recipient
  REPLY   — draft a reply to one of the last 10 read emails

Flow:
  1. Prometheus asks: compose or reply?
  2. User provides details (to, subject, key points) or picks an email to reply to
  3. Prometheus drafts using local LLM
  4. Draft shown on Telegram with approval gate
  5. User replies SEND / DENY / EDIT <feedback>
  6. On SEND — email dispatched via SMTP
  7. On DENY — draft discarded, nothing sent
  8. On EDIT — redraft incorporating feedback, approval gate repeats

Blocklist:
  Certain sender domains or addresses are never auto-drafted for.
  Any email from a blocked sender routes to DENY automatically.
  Blocklist lives in config/email_drafter_blocklist.json — editable.

All actions logged to logs/email_drafter.log
"""

import sys
import os
import json
import smtplib
import imaplib
import email
import email.header
import logging
import pathlib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import parsedate_to_datetime
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8")

# ── Paths ──────────────────────────────────────────────────────────────────────
BASE_DIR      = pathlib.Path(__file__).parent.parent.parent
CONFIG_DIR    = BASE_DIR / "config"
LOG_DIR       = BASE_DIR / "logs"
DRAFTS_DIR    = BASE_DIR / "knowledge" / "email_drafts"
BLOCKLIST_FILE = CONFIG_DIR / "email_drafter_blocklist.json"
DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

# ── Logging ────────────────────────────────────────────────────────────────────
log = logging.getLogger("email_drafter")
if not log.handlers:
    fh = logging.FileHandler(LOG_DIR / "email_drafter.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(fh)
    log.setLevel(logging.INFO)

# ── Config ─────────────────────────────────────────────────────────────────────
IMAP_HOST  = "imap.gmail.com"
IMAP_PORT  = 993
SMTP_HOST  = "smtp.gmail.com"
SMTP_PORT  = 587
MAX_RECENT = 10

EMAIL_ADDRESS    = os.getenv("EMAIL_ADDRESS", "").strip()
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "").strip()
OLLAMA_MODEL     = os.getenv("OLLAMA_MODEL", "phi3")

# ── Blocklist ──────────────────────────────────────────────────────────────────

DEFAULT_BLOCKLIST = {
    "description": "Emails from these addresses or domains will never be auto-drafted for. Prometheus will always ask before proceeding.",
    "blocked_addresses": [
        "noreply@",
        "no-reply@",
        "donotreply@",
        "mailer-daemon@",
        "notifications@",
        "newsletter@",
        "unsubscribe@",
        "bounce@",
        "alerts@"
    ],
    "blocked_domains": [
        "marketing.",
        "promo.",
        "spam."
    ],
    "note": "Add full addresses like 'someone@example.com' or domain fragments like '@example.com'"
}

def load_blocklist() -> dict:
    if not BLOCKLIST_FILE.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        BLOCKLIST_FILE.write_text(json.dumps(DEFAULT_BLOCKLIST, indent=4), encoding="utf-8")
        log.info("Created default blocklist at config/email_drafter_blocklist.json")
    try:
        return json.loads(BLOCKLIST_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        log.error(f"Could not load blocklist: {e}")
        return DEFAULT_BLOCKLIST

def is_blocked(sender: str, blocklist: dict) -> bool:
    sender_lower = sender.lower()
    for pattern in blocklist.get("blocked_addresses", []):
        if pattern.lower() in sender_lower:
            return True
    for pattern in blocklist.get("blocked_domains", []):
        if pattern.lower() in sender_lower:
            return True
    return False


# ── Gmail helpers ──────────────────────────────────────────────────────────────

def decode_header_value(raw: str) -> str:
    if not raw:
        return ""
    parts = email.header.decode_header(raw)
    out = []
    for part, charset in parts:
        if isinstance(part, bytes):
            out.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            out.append(part)
    return "".join(out).strip()

def fetch_recent_emails(limit: int = MAX_RECENT) -> list[dict]:
    """Fetch last N emails (read + unread) for reply selection."""
    results = []
    try:
        mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
        mail.login(EMAIL_ADDRESS, EMAIL_APP_PASSWORD)
        mail.select("INBOX")
        _, data = mail.search(None, "ALL")
        uid_list = data[0].split()[-limit:]
        for i, uid in enumerate(reversed(uid_list), start=1):
            _, msg_data = mail.fetch(uid, "(RFC822)")
            raw = msg_data[0][1]
            msg = email.message_from_bytes(raw)
            results.append({
                "index":   i,
                "uid":     uid.decode(),
                "from":    decode_header_value(msg.get("From", "")),
                "subject": decode_header_value(msg.get("Subject", "(no subject)")),
                "date":    msg.get("Date", ""),
                "message_id": msg.get("Message-ID", ""),
            })
        mail.logout()
    except Exception as e:
        log.error(f"fetch_recent_emails error: {e}")
    return results


# ── LLM draft generator ────────────────────────────────────────────────────────

def generate_draft(
    mode: str,
    to_address: str,
    subject: str,
    key_points: str,
    original_email: dict = None
) -> str:
    """
    Use local LLM to generate email body.
    mode: 'compose' or 'reply'
    """
    try:
        import ollama

        if mode == "reply" and original_email:
            prompt = (
                f"You are drafting a professional email reply on behalf of {EMAIL_ADDRESS}.\n"
                f"Original email from: {original_email.get('from', '')}\n"
                f"Original subject: {original_email.get('subject', '')}\n"
                f"Instructions for the reply: {key_points}\n\n"
                f"Write only the email body. No subject line. No 'Subject:' prefix. "
                f"Professional tone. Sign off as Andrew Mawanda. "
                f"Do not add any instructions, commentary, or headers outside the email body."
            )
        else:
            prompt = (
                f"You are drafting a professional email on behalf of {EMAIL_ADDRESS}.\n"
                f"To: {to_address}\n"
                f"Subject: {subject}\n"
                f"Key points to cover: {key_points}\n\n"
                f"Write only the email body. No subject line. No 'Subject:' prefix. "
                f"Professional tone. Sign off as Andrew Mawanda. "
                f"Do not add any instructions, commentary, or headers outside the email body."
            )

        response = ollama.chat(
            model=OLLAMA_MODEL,
            messages=[{"role": "user", "content": prompt}],
            options={"temperature": 0.5, "num_predict": 400}
        )
        body = response["message"]["content"].strip()
        log.info(f"LLM generated draft ({len(body)} chars)")
        return body

    except Exception as e:
        log.error(f"LLM draft generation failed: {e}")
        return f"[Draft generation failed: {e}]\n\nPlease write your email body manually."


# ── SMTP sender ────────────────────────────────────────────────────────────────

def send_email(to_address: str, subject: str, body: str, reply_to_id: str = None) -> str:
    """Send email via Gmail SMTP. Returns success or error string."""
    try:
        msg = MIMEMultipart()
        msg["From"]    = EMAIL_ADDRESS
        msg["To"]      = to_address
        msg["Subject"] = subject
        if reply_to_id:
            msg["In-Reply-To"] = reply_to_id
            msg["References"]  = reply_to_id

        msg.attach(MIMEText(body, "plain", "utf-8"))

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.login(EMAIL_ADDRESS, EMAIL_APP_PASSWORD)
            server.sendmail(EMAIL_ADDRESS, to_address, msg.as_string())

        log.info(f"Email sent → {to_address} | Subject: {subject}")
        return f"SENT: Email delivered to {to_address}"

    except Exception as e:
        log.error(f"SMTP send failed: {e}")
        return f"SEND FAILED: {e}"


# ── Draft state persistence ────────────────────────────────────────────────────
# Drafts are saved to knowledge/email_drafts/ so the approval gate
# can survive across Telegram message turns.

PENDING_DRAFT_FILE = DRAFTS_DIR / "pending_draft.json"

def save_pending_draft(draft: dict):
    PENDING_DRAFT_FILE.write_text(json.dumps(draft, indent=2), encoding="utf-8")
    log.info("Pending draft saved")

def load_pending_draft() -> dict | None:
    if PENDING_DRAFT_FILE.exists():
        try:
            return json.loads(PENDING_DRAFT_FILE.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None

def clear_pending_draft():
    if PENDING_DRAFT_FILE.exists():
        PENDING_DRAFT_FILE.unlink()
        log.info("Pending draft cleared")


# ── Approval gate handler ──────────────────────────────────────────────────────

def handle_approval(user_input: str) -> str:
    """
    Called when a pending draft exists and user replies.
    Commands:
      SEND           → send the draft as-is
      DENY           → discard draft
      EDIT <feedback> → redraft with feedback incorporated
    """
    draft = load_pending_draft()
    if not draft:
        return "No pending draft found. Use 'draft email' or 'reply to email' to start."

    cmd = user_input.strip()
    cmd_upper = cmd.upper()

    # ── SEND ──
    if cmd_upper == "SEND":
        result = send_email(
            to_address  = draft["to"],
            subject     = draft["subject"],
            body        = draft["body"],
            reply_to_id = draft.get("reply_to_id")
        )
        clear_pending_draft()
        return result

    # ── DENY ──
    if cmd_upper == "DENY":
        clear_pending_draft()
        log.info("Draft denied by user")
        return "Draft discarded. Nothing was sent."

    # ── EDIT <feedback> ──
    if cmd_upper.startswith("EDIT "):
        feedback   = cmd[5:].strip()
        new_points = draft.get("key_points", "") + f"\n\nRevision request: {feedback}"

        new_body = generate_draft(
            mode           = draft.get("mode", "compose"),
            to_address     = draft["to"],
            subject        = draft["subject"],
            key_points     = new_points,
            original_email = draft.get("original_email")
        )

        draft["body"]       = new_body
        draft["key_points"] = new_points
        save_pending_draft(draft)

        return format_draft_for_approval(draft)

    # ── Unknown command ──
    return (
        "Pending draft is waiting for your decision.\n\n"
        + format_draft_for_approval(draft)
    )


def format_draft_for_approval(draft: dict) -> str:
    lines = [
        "DRAFT READY FOR REVIEW",
        "─" * 40,
        f"To      : {draft['to']}",
        f"Subject : {draft['subject']}",
        "─" * 40,
        draft["body"],
        "─" * 40,
        "Reply with:",
        "  SEND        — send it",
        "  DENY        — discard it",
        "  EDIT <note> — revise and re-show"
    ]
    return "\n".join(lines)


# ── LLM intent extractor ──────────────────────────────────────────────────────

def llm_extract_email_intent(user_input: str) -> dict:
    """
    When regex can't parse the user's instruction, ask Ollama to extract:
      - to: recipient email address
      - subject: email subject line
      - key_points: what the email should say
    Returns a dict with those keys. Falls back to empty strings on failure.
    """
    try:
        import ollama

        prompt = (
            f"Extract email fields from this instruction. "
            f"Reply with ONLY a JSON object, no explanation, no markdown:\n\n"
            f"Instruction: {user_input}\n\n"
            f"Return exactly this format:\n"
            f'{{"to": "<email address or empty>", "subject": "<subject or empty>", "key_points": "<what to write>"}}'
        )

        response = ollama.chat(
            model=OLLAMA_MODEL,
            messages=[{"role": "user", "content": prompt}],
            options={"temperature": 0.1, "num_predict": 120}
        )

        raw = response["message"]["content"].strip()

        # Strip markdown fences if model added them
        raw = raw.replace("```json", "").replace("```", "").strip()

        # Extract JSON object from response
        import re
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if json_match:
            parsed = json.loads(json_match.group())
            log.info(f"LLM extracted intent: {parsed}")
            return parsed

    except Exception as e:
        log.error(f"llm_extract_email_intent failed: {e}")

    return {"to": "", "subject": "", "key_points": user_input}


# ── Main entry point ───────────────────────────────────────────────────────────

def run(user_input: str = "") -> str:
    """
    Entry point called by Prometheus dispatcher.
    Handles both new draft requests and approval gate responses.
    """
    if not EMAIL_ADDRESS or not EMAIL_APP_PASSWORD:
        return "ERROR: EMAIL_ADDRESS or EMAIL_APP_PASSWORD not set in .env"

    user_input = user_input.strip()
    cmd_upper  = user_input.upper()

    # ── Check if this is an approval gate response ──
    pending = load_pending_draft()
    if pending and (
        cmd_upper == "SEND"
        or cmd_upper == "DENY"
        or cmd_upper.startswith("EDIT ")
    ):
        return handle_approval(user_input)

    # ── Parse intent from user input ──
    blocklist = load_blocklist()
    is_reply  = any(word in user_input.lower() for word in [
        "reply", "respond", "response", "answer", "follow up", "re:"
    ])

    # ── REPLY MODE ──
    if is_reply:
        recent = fetch_recent_emails(limit=MAX_RECENT)
        if not recent:
            return "Could not fetch recent emails. Check Gmail connection."

        # Check blocklist on all candidates
        safe_emails = []
        blocked_count = 0
        for em in recent:
            if is_blocked(em["from"], blocklist):
                blocked_count += 1
            else:
                safe_emails.append(em)

        lines = ["REPLY MODE — Recent emails (select a number):\n"]
        for em in safe_emails:
            lines.append(f"[{em['index']}] {em['subject']}")
            lines.append(f"     From: {em['from']}")
            lines.append("")

        if blocked_count:
            lines.append(f"({blocked_count} emails hidden — blocked senders)")

        lines += [
            "─" * 40,
            "Tell me: 'reply to [number] — [your key points]'",
            "Example: 'reply to 2 — confirm the meeting, ask for agenda'"
        ]

        # Try to parse if user already specified number + points inline
        # e.g. "reply to 3 - thank them for the proposal"
        import re
        match = re.search(r"(?:reply\s+to\s+|respond\s+to\s+)(\d+)[^\d]*(.*)", user_input, re.IGNORECASE)
        if match:
            idx        = int(match.group(1))
            key_points = match.group(2).strip() or "Write a professional reply."
            target     = next((e for e in safe_emails if e["index"] == idx), None)

            if not target:
                return f"Email [{idx}] not found or is from a blocked sender."

            if is_blocked(target["from"], blocklist):
                return (
                    f"Blocked: '{target['from']}' is on the blocklist.\n"
                    f"Edit config/email_drafter_blocklist.json to allow it."
                )

            body = generate_draft(
                mode           = "reply",
                to_address     = target["from"],
                subject        = f"Re: {target['subject']}",
                key_points     = key_points,
                original_email = target
            )

            draft = {
                "mode":           "reply",
                "to":             target["from"],
                "subject":        f"Re: {target['subject']}",
                "body":           body,
                "key_points":     key_points,
                "reply_to_id":    target.get("message_id", ""),
                "original_email": target,
                "created_at":     datetime.now().isoformat()
            }
            save_pending_draft(draft)
            return format_draft_for_approval(draft)

        return "\n".join(lines)

    # ── COMPOSE MODE ──
    # Step 1: Use Ollama to extract structured fields from ANY freeform instruction.
    # Step 2: Use those fields to generate the email body.
    # No rigid syntax required from the user.

    import re

    # Always try regex first as a fast path — catches clean inputs instantly
    to_match      = re.search(r"to\s+([\w\.\-\+]+@[\w\.\-]+)", user_input, re.IGNORECASE)
    subject_match = re.search(r"(?:subject|about|re:?)\s+([^,\-\—\n]+)", user_input, re.IGNORECASE)
    points_match  = re.search(r"(?:mention|say|include|points?|content|—|-)[:\s]+(.+)$", user_input, re.IGNORECASE)

    to_address = to_match.group(1).strip()      if to_match      else ""
    subject    = subject_match.group(1).strip() if subject_match else ""
    key_points = points_match.group(1).strip()  if points_match  else ""

    # If regex couldn't extract the fields, ask Ollama to interpret the instruction
    if not to_address or not subject:
        parsed = llm_extract_email_intent(user_input)
        to_address = to_address or parsed.get("to", "")
        subject    = subject    or parsed.get("subject", "")
        key_points = key_points or parsed.get("key_points", user_input)

    # Still no recipient — ask the user for just that one thing
    if not to_address:
        return (
            "I understood the email request but need a recipient address.\n\n"
            f"What is the email address to send to?\n"
            f"(Reply with just the address, e.g. andrew@gmail.com)"
        )

    if not subject:
        subject = key_points[:60] if key_points else "Message from Andrew"

    if not key_points:
        key_points = user_input  # pass raw instruction to LLM as content guide

    body = generate_draft(
        mode       = "compose",
        to_address = to_address,
        subject    = subject,
        key_points = key_points
    )

    draft = {
        "mode":       "compose",
        "to":         to_address,
        "subject":    subject,
        "body":       body,
        "key_points": key_points,
        "created_at": datetime.now().isoformat()
    }
    save_pending_draft(draft)
    return format_draft_for_approval(draft)


# ── Standalone test ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    try:
        from dotenv import load_dotenv
        env_path = pathlib.Path(__file__).parent.parent.parent / ".env"
        load_dotenv(dotenv_path=env_path)
    except ImportError:
        pass

    test_input = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "draft email"
    print(run(test_input))
