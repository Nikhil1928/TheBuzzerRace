"""Load questions from a CSV file into quiz.db from a console.

The easier way is the Add questions page on the site (/admin/questions).
This script does the same job:
    cd ~/ActualApp
    python3 import_questions.py question_csvs/week88.csv [--week 88] [--replace]
See questions_io.py for the accepted columns.
"""
import argparse
import os
import sqlite3
import sys

from questions_io import parse_questions, save_questions, summarize

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quiz.db")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_file")
    ap.add_argument("--week", type=int, help="week to use for rows without a week column")
    ap.add_argument("--replace", action="store_true",
                    help="delete what's already loaded for those weeks/levels first")
    args = ap.parse_args()

    with open(args.csv_file, encoding="utf-8-sig") as f:
        rows, problems = parse_questions(f.read(), default_week=args.week)
    if problems:
        print("⚠️ Nothing was imported. Fix these first:")
        for p in problems:
            print("   " + p)
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    save_questions(conn, rows, replace=args.replace)
    conn.close()
    print(f"✅ Imported {len(rows)} questions:")
    for (week, level), c in sorted(summarize(rows).items()):
        cats = ", ".join(f"{k} {v}" for k, v in sorted(c["categories"].items()))
        print(f"   week {week} {level}: full round {c['main']} main + {c['tiebreaker']} tiebreaker"
              + (f"; category rounds: {cats}" if cats else ""))
