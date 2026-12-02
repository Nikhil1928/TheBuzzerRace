"""Daily email to the admin about things that need a human. Run as a PythonAnywhere scheduled task:
    python3.10 /home/Nranjan/ActualApp/daily_check.py

Emails the admin account(s) only when there is something new:
  - rulings players have reported since the last email
  - accounts still unconfirmed a day after signing up (each account is mentioned once)
Both lists, with buttons to fix them, are on the admin page."""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appbackend as ab  # noqa: E402

SITE_URL = os.environ.get("SITE_URL", "https://www.thebuzzerrace.com").rstrip("/")


def main():
    db = ab.get_db_connection()
    try:
        cutoff = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        new_reports = [r for r in ab.open_reports(db)
                       if db.execute("SELECT alerted FROM reports WHERE id = ?", (r["id"],)).fetchone()[0] == 0]
        stuck = db.execute("SELECT id, username, email, level, created_at FROM users WHERE email_verified = 0 "
                           "AND admin_alerted = 0 AND created_at IS NOT NULL AND created_at <= ?", (cutoff,)).fetchall()
        if not new_reports and not stuck:
            print("Nothing new needs attention.")
            return

        lines = []
        if new_reports:
            lines.append(f"Reported rulings ({len(new_reports)} new):")
            for r in new_reports:
                where = f"week {r['week']} {r['difficulty']}" + (f" {r['category']}" if r["category"] else "")
                lines.append(f"  - {r['username']} ({where}) answered \"{r['given_answer']}\"; "
                             f"answer key: \"{r['correct_answer']}\"")
                lines.append(f"    Question: {r['question']}")
                if r["note"]:
                    lines.append(f"    Their note: {r['note']}")
            lines.append("")
        if stuck:
            lines.append(f"Accounts still unconfirmed a day after signing up ({len(stuck)}):")
            for u in stuck:
                lines.append(f"  - {u['username']} ({u['level']}), {u['email']}, signed up {u['created_at']} UTC")
            lines.append("They may not be getting the confirmation email (school email filters often block it).")
            lines.append("")
        lines.append(f"Accept or reject reports, and confirm accounts or resend the email, here:\n{SITE_URL}/admin/questions")
        body = "\n".join(lines)

        admins = db.execute(f"SELECT email FROM users WHERE id IN ({','.join('?' * len(ab.ADMIN_USER_IDS))}) "
                            "AND email IS NOT NULL", tuple(ab.ADMIN_USER_IDS)).fetchall()
        subject = "The Buzzer Race: " + " and ".join(
            ([f"{len(new_reports)} reported ruling{'s' * (len(new_reports) != 1)}"] if new_reports else []) +
            ([f"{len(stuck)} unconfirmed account{'s' * (len(stuck) != 1)}"] if stuck else []))
        with ab.app.app_context():
            sent = [a["email"] for a in admins if ab.send_email(subject, a["email"], body)]
        if not sent:
            sys.exit("Couldn't email any admin; will try again tomorrow.")

        db.executemany("UPDATE reports SET alerted = 1 WHERE id = ?", [(r["id"],) for r in new_reports])
        db.executemany("UPDATE users SET admin_alerted = 1 WHERE id = ?", [(u["id"],) for u in stuck])
        db.commit()
        print(f"Emailed {', '.join(sent)}: {subject}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
