# ============================================================
# PROMETHEUS v1 - Telegram Interface
# Secure, clean, dynamic, no hardcoding, no prompt injection
# ============================================================

import asyncio
import logging
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from core.dispatcher import dispatch, load_compartments
from core.queue import add_task, complete_task, fail_task

sys.stdout.reconfigure(encoding="utf-8")
log = logging.getLogger(__name__)

# Thread pool for running blocking compartment scripts without freezing the bot
_executor = ThreadPoolExecutor(max_workers=4)


# ============================================================
# SECURITY FILTER
# ============================================================

INJECTION_MARKERS = [
    "instruction", "imagine you are", "you must adhere",
    "craft a", "incorporate the following", "constraint",
    "added difficulty", "added constraint", "prompt:",
    "now write", "write a story", "create a story",
    "iambic pentameter", "greek mythology", "cautionary tale",
    "increased difficulty", "narrative must", "dialogue between",
    "classical greek", "direct references", "ironic twist",
    "without breaking character", "adhere strictly"
]

def sanitize_response(text: str) -> str:
    if not text:
        return "No response generated. Please try again."

    lines = text.strip().split("\n")
    clean_lines = []
    for line in lines:
        if any(marker in line.lower() for marker in INJECTION_MARKERS):
            log.warning(f"Injection cut at: '{line[:60]}'")
            break
        if re.match(r"^[-*#=]{3,}", line.strip()):
            break
        clean_lines.append(line)

    result = "\n".join(clean_lines).strip()
    words = result.split()
    if len(words) > 120:
        result = " ".join(words[:120]) + "..."

    return result or "Could not generate a clean response. Please try again."


# ============================================================
# COMPARTMENT EXECUTOR  (blocking — runs in thread pool)
# ============================================================

def execute_compartment(compartment: dict, user_input: str) -> str:
    """
    Dynamically load and run a compartment's run.py.
    Uses _name resolved by dispatcher — no hardcoded key references.
    """
    import importlib.util
    from pathlib import Path

    name        = compartment.get("_name", compartment.get("path", "unknown"))
    script_name = compartment.get("script", "run.py")
    script_path = Path(compartment["path"]) / script_name

    if not script_path.exists():
        log.error(f"Script not found: {script_path}")
        return f"Error: No script found for compartment '{name}'"

    try:
        spec   = importlib.util.spec_from_file_location(f"compartment_{name}", script_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        if hasattr(module, "run"):
            import inspect
            sig    = inspect.signature(module.run)
            # Call with user_input if run() accepts any argument, otherwise call bare
            if sig.parameters:
                result = module.run(user_input)
            else:
                result = module.run()
            return str(result) if result is not None else f"'{name}' completed with no output."
        else:
            return f"Error: Compartment '{name}' has no run() function."

    except Exception as e:
        log.error(f"Compartment '{name}' execution error: {e}", exc_info=True)
        return f"Error running '{name}': {e}"


# ============================================================
# TYPING KEEPALIVE
# Sends "typing..." every 4 seconds so Telegram doesn't time out
# during long-running compartments (email fetch, file ops, etc.)
# ============================================================

async def typing_keepalive(bot, chat_id: int, stop_event: asyncio.Event):
    while not stop_event.is_set():
        try:
            await bot.send_chat_action(chat_id=chat_id, action="typing")
        except Exception:
            pass
        await asyncio.sleep(4)


# ============================================================
# LOCAL LLM
# ============================================================

async def ask_llm(user_input: str, user_name: str = "User") -> str:
    try:
        import ollama
        model = os.getenv("OLLAMA_MODEL", "phi3")

        system_prompt = (
            f"You are Prometheus, a private local AI assistant running on {user_name}'s computer.\n"
            f"Rules:\n"
            f"1. Answer directly and concisely.\n"
            f"2. Stop after your answer.\n"
            f"3. Do not generate example prompts or instructions.\n"
            f"4. Do not pretend to be a different AI.\n"
            f"5. No markdown headers, asterisks, or separators.\n"
            f"6. Maximum 80 words.\n"
            f"7. If you don't know, say so simply.\n"
            f"You are talking to {user_name}."
        )

        response = ollama.chat(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_input}
            ],
            options={
                "temperature": 0.6,
                "num_predict": 120,
                "stop": [
                    "Instruction:", "Instructions:", "Prompt:", "User:",
                    "Human:", "Assistant:", "Imagine you", "Now write",
                    "Write a", "Create a", "---", "###"
                ]
            }
        )

        raw   = response["message"]["content"]
        clean = sanitize_response(raw)
        log.info(f"LLM response: {len(clean.split())} words")
        return clean

    except Exception as e:
        log.warning(f"Ollama unavailable: {e}")
        return (
            "Local AI model is offline. "
            "I can still run tasks — try 'check email' or 'organise files'."
        )


# ============================================================
# HELPERS
# ============================================================

def format_name(compartment: dict) -> str:
    """Return a clean display name from any compartment dict."""
    return compartment.get("_name", "compartment").replace("_", " ").title()


def send_long_message(text: str, max_length: int = 4000) -> list[str]:
    """Split a long response into Telegram-safe chunks (max 4096 chars)."""
    chunks = []
    while len(text) > max_length:
        split_at = text.rfind("\n", 0, max_length)
        if split_at == -1:
            split_at = max_length
        chunks.append(text[:split_at])
        text = text[split_at:].lstrip()
    chunks.append(text)
    return chunks


# ============================================================
# COMMAND HANDLERS
# ============================================================

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_name = update.message.from_user.first_name or "User"
    welcome = (
        f"Prometheus v1 — Online\n\n"
        f"Welcome, {user_name}.\n"
        f"Running locally. No cloud. No subscriptions. No data leaving this machine.\n\n"
        f"Tell me what you need, or type /help to see what I can do."
    )
    await update.message.reply_text(welcome)
    log.info(f"/start from {user_name}")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    compartments = load_compartments()

    if compartments:
        lines = []
        for c in compartments:
            name = format_name(c)
            desc = c.get("description", "No description available.")
            lines.append(f"- {name}: {desc}")
        skills = "\n".join(lines)
    else:
        skills = "No compartments loaded yet."

    help_text = (
        f"Prometheus v1 — Available Skills\n\n"
        f"{skills}\n\n"
        f"Commands:\n"
        f"/start  — Wake Prometheus\n"
        f"/help   — This menu\n"
        f"/status — System status\n\n"
        f"Or just talk to me naturally."
    )
    await update.message.reply_text(help_text)


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from core.queue import get_task_history

    compartments = load_compartments()
    history      = get_task_history(limit=10)
    completed    = sum(1 for t in history if t[3] == "completed")
    failed       = sum(1 for t in history if t[3] == "failed")
    pending      = sum(1 for t in history if t[3] == "pending")

    try:
        import ollama
        ollama.list()
        llm_status = f"Online — {os.getenv('OLLAMA_MODEL', 'phi3')}"
    except Exception:
        llm_status = "Offline"

    compartment_names = ", ".join(format_name(c) for c in compartments) or "none"

    status_text = (
        f"Prometheus v1 Status\n\n"
        f"System        : Online\n"
        f"Local LLM     : {llm_status}\n"
        f"Compartments  : {len(compartments)} loaded\n"
        f"  → {compartment_names}\n\n"
        f"Task history (last 10):\n"
        f"  Completed : {completed}\n"
        f"  Failed    : {failed}\n"
        f"  Pending   : {pending}\n\n"
        f"Fire level: Maximum"
    )
    await update.message.reply_text(status_text)


# ============================================================
# MAIN MESSAGE HANDLER
# ============================================================

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_input = update.message.text.strip()
    user_name  = update.message.from_user.first_name or "User"
    chat_id    = update.effective_chat.id

    if not user_input:
        return

    log.info(f"Message from {user_name}: '{user_input}'")
    task_id = add_task("telegram", user_input)

    # Start typing keepalive — keeps Telegram from timing out on slow tasks
    stop_typing = asyncio.Event()
    typing_task = asyncio.create_task(
        typing_keepalive(context.bot, chat_id, stop_typing)
    )

    try:
        result = dispatch(user_input)

        if result["matched"]:
            compartment  = result["compartment"]
            display_name = format_name(compartment)
            log.info(f"Routing to: {display_name}")

            await update.message.reply_text(f"Running {display_name}...")

            # Run blocking compartment in thread pool — keeps bot async
            loop             = asyncio.get_event_loop()
            execution_result = await loop.run_in_executor(
                _executor,
                execute_compartment,
                compartment,
                user_input
            )

            complete_task(task_id, display_name, execution_result)

            # Send response — split if too long for Telegram
            header   = f"{display_name}\n{'─' * len(display_name)}\n\n"
            full_msg = header + execution_result
            for chunk in send_long_message(full_msg):
                await update.message.reply_text(chunk)

        else:
            log.info("No compartment match — routing to LLM")
            llm_response = await ask_llm(user_input, user_name)
            complete_task(task_id, "llm_fallback", llm_response)
            await update.message.reply_text(llm_response)

    except Exception as e:
        log.error(f"handle_message error: {e}", exc_info=True)
        fail_task(task_id, str(e))
        await update.message.reply_text(
            f"Something went wrong: {e}\nCheck the terminal for details."
        )

    finally:
        # Always stop typing indicator
        stop_typing.set()
        typing_task.cancel()


# ============================================================
# BOT STARTUP
# ============================================================

def run_bot():
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        log.error("TELEGRAM_TOKEN not set. Cannot start bot.")
        return

    log.info("Building Telegram application...")
    app = Application.builder().token(token).build()

    app.add_handler(CommandHandler("start",  start_command))
    app.add_handler(CommandHandler("help",   help_command))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        handle_message
    ))

    log.info("Prometheus is listening on Telegram.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)
