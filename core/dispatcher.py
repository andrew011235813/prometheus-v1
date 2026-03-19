# ============================================================
# PROMETHEUS v1 — HERMES Dispatcher
# Reads input. Finds the right compartment. Routes the task.
# ============================================================

import os
import json
import logging
from pathlib import Path
from rapidfuzz import fuzz, process

log = logging.getLogger(__name__)

COMPARTMENTS_PATH = Path("compartments")

# ── Key resolution ─────────────────────────────────────────────────────────────
# meta.json files may use different keys for the same concept.
# HERMES will try each candidate in order and use the first one found.

NAME_KEYS     = ["title", "name", "label", "id", "compartment_name", "module"]
KEYWORD_KEYS  = ["keywords", "triggers", "commands", "phrases", "intents", "tags"]

def resolve_key(meta: dict, candidates: list[str], fallback: str = "") -> any:
    """Return the value of the first matching key found in meta, or fallback."""
    for key in candidates:
        if key in meta:
            return meta[key]
    return fallback


def get_display_name(meta: dict) -> str:
    """Return a human-readable name for this compartment regardless of key used."""
    name = resolve_key(meta, NAME_KEYS, fallback="")
    if name:
        return str(name)
    # Last resort — use the folder path
    return Path(meta.get("path", "unknown")).name


def get_keywords(meta: dict) -> list[str]:
    """Return the keywords/triggers list regardless of key used."""
    value = resolve_key(meta, KEYWORD_KEYS, fallback=[])
    if isinstance(value, list):
        return [str(k).lower() for k in value]
    if isinstance(value, str):
        # Some meta files may store a comma-separated string
        return [k.strip().lower() for k in value.split(",") if k.strip()]
    return []


# ── Loader ─────────────────────────────────────────────────────────────────────

def load_compartments() -> list[dict]:
    """
    Scan the compartments folder and load all metadata.
    Each compartment folder must have a meta.json file.
    Tolerates any key naming convention in meta.json.
    """
    compartments = []

    if not COMPARTMENTS_PATH.exists():
        log.warning("Compartments folder not found.")
        return compartments

    for folder in sorted(COMPARTMENTS_PATH.iterdir()):
        if not folder.is_dir():
            continue
        meta_file = folder / "meta.json"
        if not meta_file.exists():
            log.warning(f"Compartment '{folder.name}' has no meta.json — skipping")
            continue
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
            meta["path"] = str(folder)
            # Cache resolved values so we don't re-resolve on every match
            meta["_name"]     = get_display_name(meta)
            meta["_keywords"] = get_keywords(meta)
            compartments.append(meta)
            log.info(f"Compartment loaded: {meta['_name']} | triggers: {len(meta['_keywords'])}")
        except Exception as e:
            log.error(f"Failed to load compartment '{folder.name}': {e}")

    log.info(f"Total compartments loaded: {len(compartments)}")
    return compartments


# ── Matcher ────────────────────────────────────────────────────────────────────

def match_compartment(user_input: str, compartments: list) -> dict | None:
    """
    Match user input to the best compartment.

    Strategy:
    1. Direct substring — keyword appears inside the user message
    2. Fuzzy match against display name
    3. Fuzzy match against each keyword
    Returns best match above THRESHOLD, or None.
    """
    if not compartments:
        log.warning("No compartments available to match against.")
        return None

    user_lower = user_input.lower().strip()
    best_match = None
    best_score = 0
    THRESHOLD  = 75

    for compartment in compartments:
        score    = 0
        name     = compartment["_name"].lower()
        keywords = compartment["_keywords"]

        # Strategy 1 — direct substring keyword match
        for keyword in keywords:
            if keyword in user_lower:
                score = max(score, 92)
                log.debug(f"Direct match: '{keyword}' → '{compartment['_name']}'")
                break

        # Strategy 2 — fuzzy match against display name
        name_score = fuzz.partial_ratio(user_lower, name)
        score = max(score, name_score)

        # Strategy 3 — fuzzy match against each keyword
        for keyword in keywords:
            kw_score = fuzz.partial_ratio(user_lower, keyword)
            score = max(score, kw_score)

        log.debug(f"Compartment '{compartment['_name']}' scored {score}")

        if score > best_score:
            best_score = score
            best_match = compartment

    if best_score >= THRESHOLD:
        log.info(f"MATCH: '{best_match['_name']}' | confidence={best_score}%")
        return best_match

    log.info(f"No compartment match (best={best_score}%) — routing to LLM")
    return None


# ── Dispatcher ─────────────────────────────────────────────────────────────────

def dispatch(user_input: str) -> dict:
    """
    Main entry point for HERMES.
    Returns a routing decision dict consumed by telegram_bot.py.

    Returns:
        {
            "matched":     True / False,
            "compartment": compartment dict or None,
            "input":       original user input,
            "action":      "run_compartment" or "llm_fallback"
        }
    """
    log.info(f"HERMES received: '{user_input}'")

    compartments = load_compartments()
    match        = match_compartment(user_input, compartments)

    if match:
        return {
            "matched":     True,
            "compartment": match,
            "input":       user_input,
            "action":      "run_compartment"
        }

    return {
        "matched":     False,
        "compartment": None,
        "input":       user_input,
        "action":      "llm_fallback"
    }
