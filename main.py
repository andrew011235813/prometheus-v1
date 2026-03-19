import sys
import logging
import os
from dotenv import load_dotenv
from core.secrets import load_secrets
from core.queue import init_queue
from core.telegram_bot import run_bot

sys.stdout.reconfigure(encoding='utf-8')

# Load .env first (TELEGRAM_TOKEN, OLLAMA_MODEL — non-sensitive)
load_dotenv()

# Load DPAPI-encrypted credentials into os.environ
# Falls back silently to .env if secrets.enc not yet set up
load_secrets()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('logs/prometheus.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)

log = logging.getLogger(__name__)

def main():
    log.info("=" * 50)
    log.info("PROMETHEUS v1 STARTING...")
    log.info("=" * 50)

    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        log.error("TELEGRAM_TOKEN not found in .env file.")
        return

    log.info("Configuration loaded OK")
    init_queue()
    log.info("Task queue ready")
    log.info("Fire stolen. Gods angry. We don't care.")
    log.info("=" * 50)

    run_bot()

if __name__ == "__main__":
    main()
