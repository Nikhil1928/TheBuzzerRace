"""Emails players when their level's questions for the week are up. Run hourly as a PythonAnywhere
scheduled task, at 15 minutes past the hour:
    python3.10 /home/Nranjan/ActualApp/notify_levels.py

On the Monday a week starts, the 6:15 a.m. Eastern run announces every level that was loaded ahead
of time (whatever the time of year, since the times are checked in Eastern time). Later runs only
catch a level that is ready but wasn't announced, e.g. if the mail server was down when the admin
saved it; a level finished during the week is normally emailed the moment it's saved.

    --dry-run   say what would be sent, send nothing
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appbackend as ab  # noqa: E402


def dry_run(db):
    from datetime import datetime
    now = datetime.now(ab.ET)
    week = ab.get_current_week()
    counts = ab.week_counts(db)
    print(f"Now {now:%a %d %b %Y %H:%M} Eastern, week {week}; announcements from {ab.announce_from(week):%a %d %b %H:%M} Eastern.")
    for d in ab.DIFFICULTIES:
        c = counts.get((week, d))
        done = db.execute("SELECT sent, failed, started_at FROM level_announcements WHERE week = ? AND difficulty = ?",
                          (week, d)).fetchone()
        players = db.execute("SELECT COUNT(*) FROM users WHERE level = ? AND email_verified = 1 AND level_emails = 1",
                             (ab.LEVEL_OF_DIFFICULTY[d],)).fetchone()[0]
        state = (f"announced {done['started_at']} UTC to {done['sent']}" if done
                 else "ready" if ab.level_ready(c, d) else "not ready: " + "; ".join(ab.shortfalls(c or ab.empty_counts(), d)))
        print(f"  {d:12} {state}  ({players} subscribed player(s))")


def main():
    db = ab.get_db_connection()
    try:
        if "--dry-run" in sys.argv:
            dry_run(db)
            return
        done = ab.announce_ready_levels(db)
        for x in done:
            print(f"Week {x['week']} {x['difficulty']}: emailed {x['sent']}, {x['failed']} failed")
        if not done:
            print("Nothing to announce.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
