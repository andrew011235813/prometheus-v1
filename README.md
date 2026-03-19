# Prometheus v1

A local-first AI agent that runs entirely on your Windows machine.
Communicates through Telegram. Executes Python compartment scripts.
Uses a local LLM for conversation. No paid APIs. No cloud dependency.

---

## What it does

- Receives natural language instructions via Telegram
- Routes tasks to the correct compartment using the HERMES dispatcher
- Falls back to a local LLM (phi3 via Ollama) for general conversation
- Reads and drafts emails with an approval gate before sending
- Organises files by type into subfolders
- Encrypts credentials using Windows DPAPI — no key files
- Starts automatically on Windows login via Task Scheduler

---

## Architecture

```
Prometheus/
├── main.py                  Entry point
├── core/
│   ├── dispatcher.py        HERMES — keyword + fuzzy matcher (RapidFuzz)
│   ├── telegram_bot.py      Telegram interface with injection filter
│   ├── queue.py             SQLite task queue
│   └── secrets.py           Windows DPAPI credential loader
├── compartments/
│   ├── file_organiser/      Sorts files by extension into subfolders
│   │   ├── meta.json
│   │   └── run.py
│   ├── email_reader/        Fetches unread Gmail, extracts attachments
│   │   ├── meta.json
│   │   └── run.py
│   └── email_drafter/       Drafts and sends emails with approval gate
│       ├── meta.json
│       └── run.py
├── knowledge/               Local storage for attachments and drafts
├── logs/                    Runtime logs
└── config/                  Encrypted secrets and blocklist
```

---

## Requirements

- Windows 10 or 11
- Python 3.11+
- [Ollama](https://ollama.com) installed with phi3 model
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- A Gmail account with IMAP enabled and an App Password generated

---

## Installation

**1. Clone the repository**
```
git clone https://github.com/YOUR_USERNAME/prometheus-v1.git
cd prometheus-v1
```

**2. Create virtual environment and install dependencies**
```
python -m venv venv
venv\Scripts\activate
pip install python-telegram-bot apscheduler watchdog chromadb sentence-transformers pdfplumber openpyxl python-docx httpx pyyaml rapidfuzz ollama python-dotenv cryptography
```

**3. Pull the local LLM**
```
ollama pull phi3
```

**4. Create your .env file**
```
TELEGRAM_TOKEN=your_telegram_bot_token
OLLAMA_MODEL=phi3:latest
```

**5. Encrypt your email credentials**
```
python setup_encryption.py
```
This will prompt for your Gmail address and App Password, encrypt them using Windows DPAPI, and remove them from .env. No key file is created — your Windows login is the key.

**6. Set up auto-start (optional)**
```
python setup_autostart.py
```
Registers Prometheus in Windows Task Scheduler. Starts automatically 10 seconds after login.

**7. Start Prometheus**
```
python main.py
```

---

## Usage

Send any of these to your Telegram bot:

| What you say | What happens |
|---|---|
| `check email` | Fetches last 10 unread emails, saves attachments |
| `draft email to x@y.com about Subject — key points` | Drafts email, waits for approval |
| `reply to 2 — your instructions` | Drafts reply to email #2 from inbox |
| `SEND` | Sends the pending draft |
| `DENY` | Discards the pending draft |
| `EDIT make it shorter` | Redrafts with your feedback |
| `organise files` | Sorts files in target folder by type |
| `/status` | System status and task history |
| Anything else | Routes to local LLM (phi3) |

---

## Adding a new compartment

Create a folder under `compartments/` with two files:

**meta.json**
```json
{
    "name": "your_compartment",
    "description": "What it does",
    "triggers": ["phrase one", "phrase two", "keyword"]
}
```

**run.py**
```python
def run(user_input: str = "") -> str:
    # your logic here
    return "Result to send back to Telegram"
```

HERMES picks it up automatically on next restart. No changes to core code required.

---

## Security

- Credentials encrypted at rest using Windows DPAPI (AES-256)
- Decryption tied to your Windows user account — useless on another machine
- Telegram security filter strips prompt injection attempts from LLM responses
- Blocklist prevents auto-drafting replies to unwanted senders

---

## Roadmap

- [ ] Survey analysis compartment
- [ ] Calendar integration
- [ ] NemoClaw compatibility layer
- [ ] ChromaDB knowledge base with email indexing
- [ ] Voice interface

---

## Built by

Andrew Mawanda — Mechanical Engineering student, automation consultant, Kampala Uganda.

Prometheus is the local deployment answer for organisations that the cloud giants will never directly serve.

Fire stolen. Gods still angry.
