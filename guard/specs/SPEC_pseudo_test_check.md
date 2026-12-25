# SPEC — pseudo_test_check.py (a test that only reads the source tests nothing)

Status: Implemented. The checker flags tests that only inspect source text.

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
- the test hands something of the program to any call, for example `isinstance(x, prog.Client)` or
  `inspect.getsource(near)` after `from pkg import near`: it could be a function that is called there (see below);
- a function inside the test calls the program and is itself never called;
- the test copies the source to a temporary directory and reads the copy;
- a helper that reads the source gets a temporary path as another argument, for example for a log: the text then
  counts as text of the temporary file;
- the text is kept in an attribute by another method, for example `setUp`.

A path that is put together at run time does not hide a read: the check looks at the call, not at the path.

## What is listed

A test is a function whose name starts with `test`, at the top of the file or in a class. It is listed when all
three hold:

1. It reads a file with `.read_text()`, `.read_bytes()` or `open()` for reading. Three kinds of file do not count: one
   whose path comes from `tmp_path` or `tempfile`; one that the test wrote on an earlier line by the same name
   (`g.write_text(...)`, then `g.read_text()`); and a file of the system, whose path begins with `/` in the script
   (`"/proc/%d/stat" % pid`, `f"/proc/{pid}/stat"`, `Path("/proc") / "x"`).
2. The text, or a name that is made from it, stands in an `assert`, in a `self.assert...()` call, or in the
   condition of an `if` that raises or calls `pytest.fail`; or the test calls a helper that does this with the text.
   A keyword argument of a `self.assert...()` call counts like a positional one, except `msg=`: it is what a failure
   prints, and nothing compares it. `**{"msg": ...}` is the same, if the key is a literal string.
   A message that is given by position counts, because the call does not say which one it is.
   A name is also an attribute (`self.text`); an entry (`box[i]`) counts as its container.
3. It runs nothing. A started process runs something, and so does a call of any module that is neither of the
   standard library nor a test tool (`pytest`, `hypothesis`, `yaml`), also by another name (`run = subprocess.run`) or
   through `parametrize`. What the test hands to a call counts as called, whatever the call is: `map(prog.main, ...)`,
   `sorted(key=prog.score)`, `functools.partial(prog.main)`. A module that is imported with `import`, a name in capitals
   and a name like `__file__` cannot be called, so handing them over is no run. `prog.PATH.read_text()` is a read;
   `prog.read_text(...)` is a call of `prog`.

Helpers, fixtures, methods and constants of the same file are followed for all three, by name: two methods with the
same name are not told apart.

Two forms are listed although they are right: a test that pins a sentence of a document or a file format, and a
check of the form of the code, where no run can show the property. They say so with the marker.

False alarms that stay: a test of a helper in the test file itself is listed when the helper reads a file, even if the
test gives it other input (a temporary path as an argument is the exception), and an assertion on the open file
alone (`assert not fh.closed`) is listed like one on its text.

## The marker

    # FLEETOPS-DOC-PIN: adopters copy this sentence

It is a comment inside the test, or in the lines of comments directly above it and its decorators, at the same
indentation. A comment after the last statement, still indented like the body, belongs to that test and not to the
next one. The marker needs a reason with at least one letter or digit. A marker without one is shown as such and does not count. A marker in a
string, after another statement, or above an empty line does not count either. The check cannot judge a reason; a
reader can, because a marked test is still printed, as `PIN`, with its reason.

## Command and status

    python3 guard/pseudo_test_check.py [--strict] PATH...

A `PATH` is a file, which is always read, or a directory, which is searched for `test_*.py` and `*_test.py`. `.git`,
`__pycache__` and directories with a `pyvenv.cfg` are left out, also when they are links. Files are parsed, never imported or run.

| status | meaning |
|---|---|
| 0 | the list was printed; without `--strict` it may hold anything |
| 1 | only with `--strict`: a listed test has no marker with a reason |
| 2 | not measured: a file or directory could not be read or parsed, a link to a directory was not followed, or there was no test file |

2 comes before 1, and the list of the files that were read is printed in both cases. The runner does not call
this check.

## Measured on this repository

At commit 0643ffd, with every `.py` file of `guard/tests` and `tui/tests` and every `guard/test_*.py` named one by one
(208 files, 3396 tests), it lists 93 tests.
With `guard/tests tui/tests` as the arguments it reads 192 files and lists 82, because the other 11 are in a
`teeth_*.py` file. Each of the 93 was read: 37 say something about the program and only read its text, 54 pin a document
or a file format, 2 are false alarms. The rules were adjusted on these same files, so another repository will show more
false alarms than this. It does not list 5 tests that were found by hand: 4 read a temporary copy of the source, and 1
takes the source from `inspect.getsource`.
A simpler rule, "`read_text()` and an assert, and no call in the same function", gives 166, about two thirds of them
false alarms: most of those are files that the test had just made.
