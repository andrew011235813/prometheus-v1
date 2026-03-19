"""
Prometheus v1 — Windows Task Scheduler Auto-start Setup
Run this ONCE to register Prometheus as a scheduled task.

What it does:
  - Registers a Task Scheduler task: "Prometheus_v1"
  - Triggers: At user logon (your Windows account only)
  - Action: runs START_PROMETHEUS.bat in the Prometheus folder
  - Runs with highest privileges available to your user
  - Hidden window — no terminal pops up on boot

After running:
  - Prometheus starts automatically every time you log into Windows
  - To stop auto-start: python setup_autostart.py --remove
  - To check status:    python setup_autostart.py --status

Run from Prometheus root:
  python setup_autostart.py
"""

import sys
import os
import subprocess
import pathlib
import argparse

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR      = pathlib.Path(__file__).parent.resolve()
VENV_PYTHON   = BASE_DIR / "venv" / "Scripts" / "pythonw.exe"  # pythonw = no console window
MAIN_SCRIPT   = BASE_DIR / "main.py"
BAT_FILE      = BASE_DIR / "START_PROMETHEUS.bat"
TASK_NAME     = "Prometheus_v1"
LOG_FILE      = BASE_DIR / "logs" / "autostart.log"


# ── Generate launcher .bat ─────────────────────────────────────────────────────

def create_bat():
    """
    Create START_PROMETHEUS.bat in the Prometheus root.
    Uses pythonw.exe so no console window appears on boot.
    Redirects stdout/stderr to logs/autostart.log for debugging.
    """
    bat_content = (
        f"@echo off\n"
        f"cd /d \"{BASE_DIR}\"\n"
        f"call \"{BASE_DIR / 'venv' / 'Scripts' / 'activate.bat'}\"\n"
        f"\"{VENV_PYTHON}\" \"{MAIN_SCRIPT}\" >> \"{LOG_FILE}\" 2>&1\n"
    )
    BAT_FILE.write_text(bat_content, encoding="utf-8")
    print(f"Launcher created → {BAT_FILE}")


# ── Task Scheduler XML ─────────────────────────────────────────────────────────

def build_task_xml() -> str:
    """
    Build the Task Scheduler XML definition.
    Trigger: at logon of current user.
    Action: run START_PROMETHEUS.bat
    """
    username = os.environ.get("USERNAME", "User")
    domain   = os.environ.get("USERDOMAIN", os.environ.get("COMPUTERNAME", ""))
    user_id  = f"{domain}\\{username}" if domain else username

    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Prometheus v1 - Local AI Agent. Starts automatically at logon.</Description>
    <Author>{user_id}</Author>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user_id}</UserId>
      <Delay>PT10S</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user_id}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>"{BAT_FILE}"</Command>
      <WorkingDirectory>{BASE_DIR}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""
    return xml


# ── Register task ──────────────────────────────────────────────────────────────

def register_task():
    print(f"Prometheus Auto-start Setup — Windows Task Scheduler")
    print("=" * 52)

    # Check pythonw.exe exists
    if not VENV_PYTHON.exists():
        print(f"ERROR: pythonw.exe not found at {VENV_PYTHON}")
        print("Make sure your venv is set up correctly.")
        sys.exit(1)

    # Check main.py exists
    if not MAIN_SCRIPT.exists():
        print(f"ERROR: main.py not found at {MAIN_SCRIPT}")
        sys.exit(1)

    # Create launcher bat
    create_bat()

    # Write XML to temp file
    xml_path = BASE_DIR / "config" / "_task.xml"
    xml_path.parent.mkdir(parents=True, exist_ok=True)
    xml_content = build_task_xml()
    xml_path.write_text(xml_content, encoding="utf-16")

    # Register with schtasks
    cmd = [
        "schtasks", "/Create",
        "/TN", TASK_NAME,
        "/XML", str(xml_path),
        "/F"  # force overwrite if exists
    ]

    print(f"Registering task: {TASK_NAME}")
    result = subprocess.run(cmd, capture_output=True, text=True)

    # Clean up temp XML
    xml_path.unlink(missing_ok=True)

    if result.returncode == 0:
        print(f"Task registered successfully")
        print()
        print("DONE. Prometheus will now start automatically at Windows logon.")
        print(f"  Task name  : {TASK_NAME}")
        print(f"  Launcher   : {BAT_FILE}")
        print(f"  Log file   : {LOG_FILE}")
        print(f"  Delay      : 10 seconds after logon")
        print()
        print("To manage:")
        print("  Stop auto-start : python setup_autostart.py --remove")
        print("  Check status    : python setup_autostart.py --status")
        print("  Run manually    : schtasks /Run /TN Prometheus_v1")
    else:
        print(f"ERROR: Task registration failed")
        print(f"stdout: {result.stdout}")
        print(f"stderr: {result.stderr}")
        print()
        print("Try running PowerShell as Administrator and re-running this script.")
        sys.exit(1)


# ── Remove task ────────────────────────────────────────────────────────────────

def remove_task():
    print(f"Removing Task Scheduler task: {TASK_NAME}")
    result = subprocess.run(
        ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
        capture_output=True, text=True
    )
    if result.returncode == 0:
        print("Task removed. Prometheus will no longer auto-start.")
    else:
        print(f"Could not remove task: {result.stderr.strip()}")
        print("It may not exist. Check with: python setup_autostart.py --status")


# ── Status ─────────────────────────────────────────────────────────────────────

def task_status():
    result = subprocess.run(
        ["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST"],
        capture_output=True, text=True
    )
    if result.returncode == 0:
        print(result.stdout)
    else:
        print(f"Task '{TASK_NAME}' not found — auto-start is not configured.")


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prometheus auto-start manager")
    parser.add_argument("--remove", action="store_true", help="Remove the scheduled task")
    parser.add_argument("--status", action="store_true", help="Check task status")
    args = parser.parse_args()

    if args.remove:
        remove_task()
    elif args.status:
        task_status()
    else:
        register_task()
