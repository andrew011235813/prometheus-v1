# ============================================================
# COMPARTMENT: File_Organiser
# Sorts files in a target folder into subfolders by file type
# ============================================================

import os
import shutil
import logging
from pathlib import Path
from datetime import datetime

log = logging.getLogger(__name__)

# File type categories
FILE_TYPES = {
    "Documents": [".pdf", ".docx", ".doc", ".txt", ".xlsx", ".xls", ".pptx", ".ppt", ".csv"],
    "Images":    [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp", ".heic"],
    "Videos":    [".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv"],
    "Audio":     [".mp3", ".wav", ".aac", ".flac", ".m4a"],
    "Archives":  [".zip", ".rar", ".7z", ".tar", ".gz"],
    "Code":      [".py", ".js", ".html", ".css", ".json", ".xml", ".sql"],
    "Other":     []
}

def get_category(extension: str) -> str:
    """Find which category a file extension belongs to."""
    ext = extension.lower()
    for category, extensions in FILE_TYPES.items():
        if ext in extensions:
            return category
    return "Other"

def run(target_folder: str = None) -> str:
    """
    Main function. Organises the target folder.
    If no folder specified, uses the user's Downloads folder.
    Returns a summary string for Prometheus to report back.
    """
    # Default to Downloads folder if none specified
    if not target_folder:
        target_folder = str(Path.home() / "Downloads")

    target = Path(target_folder)

    if not target.exists():
        return f"Folder not found: {target_folder}"

    if not target.is_dir():
        return f"That path is not a folder: {target_folder}"

    log.info(f"Organising folder: {target}")

    moved = 0
    skipped = 0
    errors = 0
    summary = {}

    for file in target.iterdir():
        # Skip folders and hidden files
        if file.is_dir() or file.name.startswith("."):
            skipped += 1
            continue

        # Skip already-sorted category folders
        category = get_category(file.suffix)
        dest_folder = target / category

        # Create category subfolder if it doesn't exist
        dest_folder.mkdir(exist_ok=True)

        # Move the file
        dest_file = dest_folder / file.name

        # Handle duplicate filenames
        if dest_file.exists():
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest_file = dest_folder / f"{file.stem}_{timestamp}{file.suffix}"

        try:
            shutil.move(str(file), str(dest_file))
            moved += 1
            summary[category] = summary.get(category, 0) + 1
            log.info(f"Moved: {file.name} -> {category}/")
        except Exception as e:
            errors += 1
            log.error(f"Failed to move {file.name}: {e}")

    # Build result summary
    result_lines = [f"Organised '{target_folder}'"]
    result_lines.append(f"Files moved: {moved}")
    for category, count in sorted(summary.items()):
        result_lines.append(f"  {category}: {count} file(s)")
    if skipped:
        result_lines.append(f"Skipped: {skipped} (folders/hidden)")
    if errors:
        result_lines.append(f"Errors: {errors}")

    result = "\n".join(result_lines)
    log.info(result)
    return result


if __name__ == "__main__":
    # Test run directly
    print(run())