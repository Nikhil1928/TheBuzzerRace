"""Old vs new answer checker on every saved answerline; prints the answers whose verdict changes.
Use it before changing answer_check.py:
    git show HEAD:answer_check.py > /tmp/old_ac.py
    python3.10 tests/compare_checker.py /tmp/old_ac.py answer_check.py quiz.db
"""
import importlib.util, sqlite3, sys, re
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
old = load("old_ac", sys.argv[1]); new = load("new_ac", sys.argv[2])
rows = sqlite3.connect(sys.argv[3]).execute("SELECT DISTINCT answer FROM questions").fetchall()
changed = 0
for (ans,) in rows:
    cands = set(old.expand_optional(ans)) | set(new.expand_optional(ans))
    req, opt = old.split_optional(ans)
    if req and opt:
        cands |= {f"{req} {opt}", f"{req} ({opt})", f"{opt} {req}"}
    cands |= {re.sub(r"[(){}]", "", ans), ans}
    diffs = [(c, old.is_correct(c, ans), new.is_correct(c, ans)) for c in sorted(cands) if old.is_correct(c, ans) != new.is_correct(c, ans)]
    if diffs:
        changed += 1
        print(f"{ans!r}")
        for c, o, n in diffs:
            print(f"    {c!r}: was {'RIGHT' if o else 'wrong'}, now {'RIGHT' if n else 'wrong'}")
print(f"{len(rows)} answerlines, {changed} with a changed verdict")
