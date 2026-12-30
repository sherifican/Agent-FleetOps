#!/usr/bin/env python3
"""Show the contract-agreement guard's three verdicts on made-up faults.

Runs guard/contract_agreement.py as a subprocess on three temporary copies of the
files it compares, printing the guard's own output and exit status for each case.
Does not say that the rest of the repository is correct."""
import os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["guard/contract_agreement.py", "check_leg_contract.py", "ACTIONABLE_ADDENDUM.md",
         "actionable_rollup.py", "stage_video_research.py"]
GUARD = "guard/contract_agreement.py"
MEANING = {0: "clean", 1: "violation found", 2: "UNMEASURED: no verdict; not a pass"}


def make_copy():
    tmp = tempfile.TemporaryDirectory()
    for f in FILES:
        dst = os.path.join(tmp.name, f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, f), dst)
    return tmp


def run_guard(d):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, os.path.join(d, GUARD)], capture_output=True,
                          encoding="utf-8", errors="replace", timeout=30, env=env, cwd=d)


def show(proc, d):
    out = proc.stdout.replace(d, "<copy>")
    for line in out.splitlines():
        print(f"    {line}")
    return out


def replace_first(d, fname, old, new):
    p = os.path.join(d, fname)
    text = open(p, encoding="utf-8").read()
    open(p, "w", encoding="utf-8").write(text.replace(old, new, 1))


def main():
    if len(sys.argv) > 1:
        sys.stderr.write(f"usage: {os.path.basename(sys.argv[0])} (no arguments; got {sys.argv[1]!r})\n")
        return 2
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(errors="backslashreplace")
    for f in FILES:
        if not os.path.isfile(os.path.join(ROOT, f)):
            sys.stderr.write(f"missing from checkout: {f}\n")
            return 2
    if "`REJECT`" not in open(os.path.join(ROOT, "ACTIONABLE_ADDENDUM.md"), encoding="utf-8").read():
        sys.stderr.write("the text to replace is not in ACTIONABLE_ADDENDUM.md\n")
        return 2

    cases = [
        ("The four files agree", "Copies unchanged.", 0,
         lambda d: None,
         lambda o: "surfaces agree" in o and "UNMEASURED" not in o and " not in " not in o),
        ("One file offers a word the others do not know",
         "Replaced the first `REJECT` in ACTIONABLE_ADDENDUM.md with `REJECT` · `SHELVE`.", 1,
         lambda d: replace_first(d, "ACTIONABLE_ADDENDUM.md", "`REJECT`", "`REJECT` · `SHELVE`"),
         lambda o: any(l.strip().startswith("ACTIONS:") and "SHELVE" in l and "addendum" in l
                       for l in o.splitlines()) and "UNMEASURED: " not in o),
        ("One file cannot be read", "Deleted actionable_rollup.py from the copy.", 2,
         lambda d: os.unlink(os.path.join(d, "actionable_rollup.py")),
         lambda o: any(l.strip().startswith("UNMEASURED: rollup") for l in o.splitlines())),
    ]

    failures = 0
    for heading, desc, expected, mutate, check in cases:
        tmp = make_copy()
        try:
            mutate(tmp.name)
            proc = run_guard(tmp.name)
        finally:
            tmp.cleanup()
        print(f"\n{heading}")
        print(f"  {desc}")
        out = show(proc, tmp.name)
        print(f"exit status: {proc.returncode} ({MEANING.get(proc.returncode, 'unexpected')})")
        if proc.returncode != expected or not check(out):
            failures += 1
            print(f"NOT AS EXPECTED: expected exit {expected} with matching output")
            for line in proc.stderr.replace(tmp.name, "<copy>").splitlines():
                print(f"    {line}")
        print()

    if failures:
        print(f"{failures} of 3 verdicts were not as expected.")
        return 1
    print("All three verdicts were as expected.")
    return 0


if __name__ == "__main__":
    sys.exit(main())