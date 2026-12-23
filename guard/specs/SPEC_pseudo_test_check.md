# SPEC — pseudo_test_check.py (a test that only reads the source tests nothing)

The file is `../pseudo_test_check.py`, its gate `../tests/test_pseudo_test_check.py`.

## Why this exists

    def test_retries():
        assert "retry" in Path("client.py").read_text()

This test never runs the program. It is green when the word stands in a comment, green when the retry is
broken, and red when somebody renames a variable. A worker that is told to "add a test" can write one like it
in good faith, and a count of passing tests cannot tell it from a real one.

## What it does not prove

**A text check of tests is easy to get round, and an empty list proves nothing.** The proof that a test tests is
to run it against a changed program and see it fail. That is `../mutation_harness.py`, and this check does not
replace it. This check only makes a list of tests that are worth reading.

These forms are not listed. The gate holds each of them as a case, so this section cannot go stale unseen:

- the text is read by a helper or a fixture in **another file** (`conftest.py` too);
- the text comes from `inspect.getsource`;
- the text is searched by another process, for example `grep` in `subprocess`;
- the name of the read method is put together at run time (`getattr(path, "read_" + "text")`);
- the test makes one idle call of another module besides reading the text;
- the test copies the source to a temporary directory and reads the copy.

A path that is put together at run time does not hide a read: the check looks at the call, not at the path.

## What is listed

A test is a function whose name starts with `test`, at the top of the file or in a class. It is listed when all
three hold:

1. It reads a file with `.read_text()`, `.read_bytes()` or `open()` for reading. A path that comes from `tmp_path`
   or `tempfile` is a file that the test made, and an absolute path in the script is a file of the system
   (`/proc`): neither counts.
2. The text, or a name that is made from it, stands in an `assert`, in a `self.assert...()` call, or in the
   condition of an `if` that raises or calls `pytest.fail`.
3. It runs nothing. A started process runs something, and so does a call of any module that is neither of the
   standard library nor a test tool (`pytest`, `hypothesis`, `yaml`). Reading a file whose path the module names is
   not a call of it.

Helpers, fixtures, methods and constants of the same file are followed for all three, by name: two methods with the
same name are not told apart.

Two forms are listed although they are right: a test that pins a sentence of a document or a file format, and a
check of the form of the code, where no run can show the property. They say so with the marker. A test of a helper in
the test file itself is listed when the helper once read a file, even if the test gives it other input.

## The marker

    # FLEETOPS-DOC-PIN: adopters copy this sentence

It is a comment, inside the test or in the lines of comments directly above it and its decorators. It needs a
reason with at least one letter or digit. A marker without one is shown as such and does not count. A marker in a
string, after another statement, or above an empty line does not count either. The check cannot judge a reason; a
reader can, because a marked test is still printed, as `PIN`, with its reason.

## Command and status

    python3 guard/pseudo_test_check.py [--strict] PATH...

A `PATH` is a file, which is always read, or a directory, which is searched for `test_*.py` and `*_test.py`. `.git`,
`__pycache__` and directories with a `pyvenv.cfg` are left out. Files are parsed, never imported or run.

| status | meaning |
|---|---|
| 0 | the list was printed; without `--strict` it may hold anything |
| 1 | only with `--strict`: a listed test has no marker with a reason |
| 2 | not measured: a file or directory could not be read or parsed, a link to a directory was not followed, or there was no test file |

2 comes before 1, and the list of the files that were read is printed in both cases. The runner does not call
this check.

## Measured on this repository

At commit 0643ffd, with every `.py` file of `guard/tests` and `tui/tests` and every `guard/test_*.py` named one by one
(208 files, 3396 tests), it lists 85 tests. With the directories named it reads 198 files and lists 78, because the
other 7 are in a `teeth_*.py` file.
Each was read: 33 say something about the program and only read its text, 50 pin a document or a file format, 2 are
false alarms. The rules were adjusted on these same files, so another repository will show more false alarms than
this. It does not list 4 tests that read a temporary copy of the source, which were found by hand.
A simpler rule, "`read_text()` and an assert, and no call in the same function", gives 166, about two thirds of them
false alarms: most of those are files that the test had just made.
