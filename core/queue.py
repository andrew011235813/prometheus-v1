# ============================================================
# PROMETHEUS v1 — Task Queue
# Every input lands here. Nothing gets lost. Nothing runs twice.
# ============================================================

import sqlite3
import json
import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

DB_PATH = "logs/prometheus_queue.db"

def init_queue():
    """Create the task queue database on first run."""
    Path("logs").mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tasks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at  TEXT NOT NULL,
            source      TEXT NOT NULL,
            input_text  TEXT NOT NULL,
            status      TEXT DEFAULT 'pending',
            compartment TEXT DEFAULT NULL,
            result      TEXT DEFAULT NULL,
            completed_at TEXT DEFAULT NULL
        )
    ''')
    conn.commit()
    conn.close()
    log.info("Task queue initialised OK")

def add_task(source: str, input_text: str) -> int:
    """
    Add a new task to the queue.
    source: where it came from — 'telegram', 'email', 'schedule', 'file'
    input_text: what the user said or what triggered the task
    Returns the task ID.
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO tasks (created_at, source, input_text, status)
        VALUES (?, ?, ?, 'pending')
    ''', (datetime.now().isoformat(), source, input_text))
    task_id = cursor.lastrowid
    conn.commit()
    conn.close()
    log.info(f"Task #{task_id} queued | source={source} | input='{input_text[:50]}...'")
    return task_id

def complete_task(task_id: int, compartment: str, result: str):
    """Mark a task as completed with its result."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        UPDATE tasks
        SET status='completed', compartment=?, result=?, completed_at=?
        WHERE id=?
    ''', (compartment, result, datetime.now().isoformat(), task_id))
    conn.commit()
    conn.close()
    log.info(f"Task #{task_id} completed | compartment={compartment}")

def fail_task(task_id: int, error: str):
    """Mark a task as failed."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        UPDATE tasks
        SET status='failed', result=?, completed_at=?
        WHERE id=?
    ''', (error, datetime.now().isoformat(), task_id))
    conn.commit()
    conn.close()
    log.warning(f"Task #{task_id} failed | error={error}")

def get_pending_tasks():
    """Get all pending tasks in order."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, source, input_text, created_at
        FROM tasks
        WHERE status='pending'
        ORDER BY created_at ASC
    ''')
    tasks = cursor.fetchall()
    conn.close()
    return tasks

def get_task_history(limit: int = 20):
    """Get recent task history."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, source, input_text, status, compartment, result, created_at
        FROM tasks
        ORDER BY created_at DESC
        LIMIT ?
    ''', (limit,))
    tasks = cursor.fetchall()
    conn.close()
    return tasks