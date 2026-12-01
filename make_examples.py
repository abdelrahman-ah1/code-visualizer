"""Record the built-in example traces the viewer loads from frontend/public/examples/.

Python: every program in fixtures/ and frontend/programs/. A fixture's .expected.json supplies its stdin and time
limit (for example 08_stdout_input reads "Ada", 10_timeout stops after 0.5 s); other programs use the defaults.
C++ (only with --cpp; needs g++ and gdb): every program in backend/cpp_examples/, saved as cpp_<name>.trace.json.

Run from the repository root with the Python version the project targets:
    python3.12 make_examples.py            # Python examples
    python3.12 make_examples.py --cpp      # Python and C++ examples
    python3.12 make_examples.py 05_alias   # only the named examples
    python3.12 make_examples.py --check    # write nothing; fail if a recording would change (CI runs this)

Recordings depend on the Python, g++ and gdb versions used, so review the diff before committing. The example list
in frontend/src/examples.ts must name every file written here (a unit test checks this).
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "frontend" / "public" / "examples"
PYTHON_DIRS = [ROOT / "fixtures", ROOT / "frontend" / "programs"]
CPP_DIR = ROOT / "backend" / "cpp_examples"
sys.path.insert(0, str(ROOT))


def python_examples():
    """(name, source, stdin, timeout) for each Python example, sorted by name."""
    found = []
    for folder in PYTHON_DIRS:
        for path in sorted(folder.glob("*.py")):
            expected = path.with_suffix(".expected.json")
            settings = json.loads(expected.read_text(encoding="utf-8")) if expected.exists() else {}
            found.append((path.stem, path.read_text(encoding="utf-8"), settings.get("stdin", ""), settings.get("timeout", 2.0)))
    return sorted(found)


TIMINGS = ("compile_ms", "trace_ms")   # differ on every run; a recording that changed only in these is left alone


def same(old, new, ignore=TIMINGS):
    return old is not None and {k: v for k, v in old.items() if k not in ignore} == {k: v for k, v in new.items() if k not in ignore}


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def check(name, result):
    """--check: True when the committed recording is what the tracer records today. The interpreter's exact version
    (runtime) is ignored, so a newer 3.12 patch release does not fail the check unless the steps themselves change."""
    old = load(OUT / (name + ".trace.json"))
    ok = same(old, result, TIMINGS + ("runtime",))
    print(f"{name}.trace.json: {'same as committed' if ok else 'DIFFERS from the committed recording'}")
    return ok


def save(name, result):
    path = OUT / (name + ".trace.json")
    summary = f"{name}.trace.json: {result['status']}, {len(result['events'])} events"
    if same(load(path), result):
        print(summary + " (unchanged)")
        return
    # indent=1 keeps the files diffable but small; ASCII only, and no NaN (the viewer's JSON parser refuses it).
    path.write_text(json.dumps(result, indent=1, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf-8")
    print(summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cpp", action="store_true", help="also record the C++ examples (needs g++ and gdb)")
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if any recording would change")
    parser.add_argument("names", nargs="*", help="record only these examples (for example 05_alias or cpp_03_recursion)")
    args = parser.parse_args()
    wanted = set(args.names)
    pick = lambda name: not wanted or name in wanted
    outcome = []
    handle = (lambda name, result: outcome.append(check(name, result))) if args.check else save

    from trace_capture import capture
    for name, source, stdin, timeout in python_examples():
        if pick(name):
            handle(name, capture(source, stdin, timeout))
    if args.cpp or any(n.startswith("cpp_") for n in wanted):
        from cpp_trace import capture_cpp
        for path in sorted(CPP_DIR.glob("*.cpp")):
            name = "cpp_" + path.stem
            if pick(name):
                handle(name, capture_cpp(path.read_text(encoding="utf-8"), "", 5.0, 500))
    if args.check and not all(outcome):
        print("Re-record with `python3.12 make_examples.py` (add --cpp for C++), review the diff and commit it.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
