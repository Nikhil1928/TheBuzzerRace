"""Nightly database backup. Run as a PythonAnywhere scheduled task:
    python3.10 /home/Nranjan/ActualApp/backup_db.py

Copies quiz.db safely (even while the site is using it) into ~/db_backups,
checks the copy is readable, and keeps the most recent KEEP copies.
Backups live outside the app folder so they are never committed to git."""
import os
import sqlite3
import sys
from datetime import datetime

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("QUIZ_DB_PATH") or os.path.join(APP_DIR, "quiz.db")
BACKUP_DIR = os.environ.get("QUIZ_BACKUP_DIR") or os.path.expanduser("~/db_backups")
KEEP = 30


def main():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    target = os.path.join(BACKUP_DIR, f"quiz_{datetime.now():%Y-%m-%d}.db")
    tmp = target + ".partial"
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(tmp)
    with dst:
        src.backup(dst)
    src.close()
    check = dst.execute("PRAGMA integrity_check").fetchone()[0]
    counts = {t: dst.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("users", "questions", "scores")}
    dst.close()
    if check != "ok":
        os.remove(tmp)
        sys.exit(f"Backup failed its integrity check: {check}")
    os.replace(tmp, target)

    backups = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("quiz_") and f.endswith(".db"))
    for old in backups[:-KEEP]:
        os.remove(os.path.join(BACKUP_DIR, old))
    print(f"Backed up to {target}: {counts}; keeping {min(len(backups), KEEP)} backups")


if __name__ == "__main__":
    main()
