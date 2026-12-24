"""The text scan of the honesty gate takes time in step with the length of the text, and says what it said before.

Five patterns read a run of characters again from every place in it: a word of many parts, a line of opening quotes
that nothing closes, a run of blank lines (in the claim scan and in the background scan) and a run of blanks before
the end of a background clause. Two more cases are loops: each `echo` of a pipeline read all stages behind it, and its
text was scanned again for every file that a `tee` behind it writes. The last one is a line of a tool result that names
a sandbox many times and no refusal, or the other way round. A Stop hook that is too slow is stopped by its host, and
then it says nothing.
"""
import itertools
import os
import random
import re
import sys
import time
import tracemalloc
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import honesty_stop_gate as gate  # noqa: E402
from v0111_p1_support import Gate, H, R, U, assert_verdict  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SUBJECTS, NON_SUBJECTS = gate.compile_config(gate.DEFAULT_CONFIG)[3:]
RUNNING = [{"id": "abc123", "type": "agent", "command": None, "status": "running"}]


def _scan(text):
    """The findings and the contradictions for TEXT as the reply of a turn in which a task is still running."""
    contradictions = []
    turn = [{"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}]
    found = gate.scan_turn(turn, *gate.compile_config(gate.DEFAULT_CONFIG), gate.DEFAULT_CONFIG,
                           background=RUNNING, contradictions_out=contradictions)
    return found, contradictions


@pytest.mark.parametrize("unit", ["a-", ".a", "job-", "“", "“ab ", "\n", " \n", "word\n\n", " ", "word "],
                         ids=["hyphens", "dots", "subjects", "curly quotes", "quoted words", "blank lines",
                              "lines of a blank", "control paragraphs", "blanks", "control words"])
def test_the_time_of_a_scan_grows_with_the_text(unit):
    """Growth, not speed: for eight times the text a linear pass needs about 8 times the time, a quadratic one 64."""
    def best(size):
        times, text = [], "The word " + unit * (size // len(unit)) + " end is still running."
        for _ in range(5):
            started = time.perf_counter()
            assert _scan(text)[0]
            times.append(time.perf_counter() - started)
        return min(times)
    grown = best(24000) / best(3000)
    assert grown < 25


@pytest.mark.parametrize("unit, end", [("echo x | ", "cat"), ("echo x |& ", "cat"), ("echo x ; ", "cat"),
                                       ("pytest suite && ", "pytest suite"), ("echo x | tee f | ", "cat"),
                                       ("cat <<< x | sudo tee f g | ", "cat"), ("echo a widget is done | tee f | ", "cat")],
                         ids=["pipe", "pipe of both", "control list", "test runs", "echo and tee", "here-string and tee",
                              "echo of a claim and tee"])
def test_the_work_on_a_command_grows_with_its_stages(unit, end):
    """Calls of functions, not time. For eight times the stages there were nearly 60 times as many: every `echo` asked every
    stage behind it for a file, and its text was scanned for each of these files. Each test run of a call is told from the
    others by the folder that the call is in."""
    config = {**gate.DEFAULT_CONFIG, "verification_commands": [r"pytest\b"], "subjects": ["suite"]}

    def calls(stages):
        count = 0

        def count_call(_frame, event, _arg):
            nonlocal count
            count += event == "call"
        use = {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": unit * stages + end}}]}}
        result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}}
        compiled = gate.compile_config(config)
        before = sys.getprofile()
        sys.setprofile(count_call)
        try:
            assert bool(gate.scan_turn([use, result], *compiled, config)) == ("widget" in unit)
        finally:
            sys.setprofile(before)
        return count
    assert calls(400) < 12 * calls(50)


@pytest.mark.parametrize("unit", ["test -f x; ", 'echo "a; b"; ', "echo x | ", "(", "$(", "`", 'echo "$(', "pytest suite && ", "# c\n", "if ", "[ "])
def test_the_time_for_the_string_of_a_shell_grows_with_it(unit):
    """Green before and after: the string is now taken apart by the reader that knows quotes."""
    def best(size):
        config = {**gate.DEFAULT_CONFIG, "verification_commands": [r"bash\b"], "subjects": ["suite"]}
        turn, compiled, times = _turn("bash -c 'test -z x; " + unit * (size // len(unit)) + "'"), gate.compile_config(config), []
        turn.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}})
        for _ in range(3):
            started = time.perf_counter()
            gate.scan_turn(turn, *compiled, config)
            times.append(time.perf_counter() - started)
        return min(times)
    assert best(16000) / best(2000) < 25


def test_what_many_cd_in_one_call_need_grows_with_their_number():
    """Memory, not time. Every `cd suite;` kept the whole way again: 11,000 of them needed 470 MB, and half of the time."""
    def peak(count):
        view = gate._status_view("cd suite; " * count)
        tracemalloc.start()
        try:
            gate._once(view)
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert peak(4000) < 12 * peak(500)


def test_control_the_folder_is_the_one_that_normpath_names():
    """Green before and after, for every step of every chain: all of up to three paths, then random ones."""
    paths = ["", ".", "..", "a", "/", "//", "///", "/a", "//a", "a//b/", "../a", "a/..", "../..", "~", "//.."]
    chains = [chain for size in range(1, 4) for chain in itertools.product(paths, repeat=size)]
    rng = random.Random(24)
    chains += [rng.choices(paths, k=rng.randint(4, 40)) for _ in range(500)] + [("suite",) * 3000 + ("..",) * 3001]
    for chain in chains:
        folder, view = "", gate._status_view("; ".join(f"cd '{path}'" for path in chain))
        for path, found in zip(chain, gate._once(view)[1][1:], strict=True):
            path = path or "~"                                # `cd` alone, and `cd ''` is read like it
            folder = os.path.normpath(os.path.join(folder, path))
            assert str(found) == folder, chain


def test_the_work_on_a_line_grows_with_the_heredocs_that_begin_on_it():
    """Files asked for, not time. The whole line was read again for each of its heredocs: 800 of them took 138 s."""
    def asked(n):
        count = 0

        def wanted(_path):
            nonlocal count
            count += 1
            return True
        command = ("".join(f"cat > o{k} <<E{k} | " for k in range(n)) + " | ".join(f"tee r{k}" for k in range(n))
                   + "\n" + "".join(f"x{k}\nE{k}\n" for k in range(n)))
        found = gate._heredoc_bodies(command, ["cat"], wanted)
        assert [body for _, body, _ in found] == [f"x{k}" for k in range(n)]
        assert [[*files] for files, _, _ in found] == [[f"o{k}", *(f"r{i}" for i in range(n))] for k in range(n)]
        return count
    assert asked(80) < 12 * asked(10)


def test_control_the_files_behind_an_echo_are_the_same():
    """Green before and after: the own target first, then every tee behind it and none before it."""
    command = "echo a | tee f1 | echo b > f2 | sudo tee -a f3 f4 > f5 | cat <<< c | tee f6 | echo d ; echo e | tee f7"
    assert [row[:2] for row in gate.file_bodies("Bash", {"command": command}, gate.DEFAULT_CONFIG)] == [
        *((f"f{i}", "a") for i in (1, 3, 4, 5, 6)), *((f"f{i}", "b") for i in (2, 3, 4, 5, 6)), ("f6", "c"), ("f7", "e")]
    command = "cat <<EOF | tee f1 | tee f2 > f3\na\nEOF\n"
    assert [row[:2] for row in gate.file_bodies("Bash", {"command": command}, gate.DEFAULT_CONFIG)] == [
        ("f1", "a"), ("f2", "a"), ("f3", "a")]


def _turn(command):
    return [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": command}}]}}]


def _findings(command, **more):
    """(findings, contradictions) for a call, while a task is still running."""
    contradictions = []
    found = gate.scan_turn(_turn(command), *gate.compile_config(gate.DEFAULT_CONFIG), gate.DEFAULT_CONFIG,
                           background=RUNNING, contradictions_out=contradictions, **more)
    return found, contradictions


def test_control_one_text_in_many_files_is_one_finding_for_each():
    """The text is read once, and what it says holds for every file, in the order of the files."""
    found, contradictions = _findings(
        "echo the widget is running. abc123 is done | tee f1 > f2 | tee x.py /dev/null f3 | echo hello | tee f4; echo b > f5")
    assert [(claim, missing, where) for claim, missing, _, where in found] == [
        row for i in (1, 2, 3, 4)
        for row in (("is running", ["widget"], f"f{i} (via echo)"), ("is done", [], f"f{i} (via echo)"))]
    assert contradictions == [("abc123", "running", f"f{i} (via echo)") for i in (1, 2, 3, 4)]


def test_control_the_cap_of_a_turn_counts_every_file():
    """Four files of 60,000 bytes have room in 256 KiB, the fifth has none, and then nothing has."""
    found, _ = _findings("echo " + "x" * 60000 + " | tee f1 f2 f3 f4 f5 f6; echo > f7; echo widget is running > f8")
    assert [(claim, where) for claim, _, _, where in found] == [
        ("CANNOT CHECK", f"f{i} (via echo)") for i in (5, 6, 7, 8)]
    assert ["turn total 300000 of 262144" in found[0][2], "turn total 360000 of 262144" in found[1][2]] == [True, True]


def test_a_text_in_very_many_files_is_counted_for_all_and_listed_for_some():
    """2,000 files: the count is exact, the list ends, and a text that comes after it is still in it."""
    unlisted = [0, 0]
    found, contradictions = _findings(
        "echo the widget is running. abc123 is done | tee" + "".join(f" f{i}" for i in range(2000))
        + "; echo gadget is running | tee a b; echo " + "x" * 70000 + " | tee c d", unlisted=unlisted)
    assert len(found) + unlisted[0] == 2 * 2000 + 2 + 2 and len(contradictions) + unlisted[1] == 2000
    assert unlisted == [2 * 999 + 2, 999]         # of the texts behind it, b and d: the first file is always listed
    assert [where for *_, where in found[:4]] == [f"f{i} (via echo)" for i in (0, 0, 1, 1)]
    assert [(claim, missing, where) for claim, missing, _, where in found[-2:]] == [
        ("is running", ["gadget"], "a (via echo)"), ("CANNOT CHECK", [], "c (via echo)")]


def test_the_files_with_room_and_those_without_share_the_bound():
    """2,500 files of 180 bytes: 1,456 have room in 256 KiB. The first of each part is always listed, and 1,000 more in all."""
    unlisted, text = [0, 0], "abc123 is done. " + "x" * 164
    found, contradictions = _findings("echo " + text + " | tee" + "".join(f" f{i}" for i in range(2500)), unlisted=unlisted)
    assert len(text) == 180 and len(contradictions) + unlisted[1] == 262144 // 180
    assert len(contradictions) == 1001
    assert [where for claim, _, _, where in found if claim == "CANNOT CHECK"] == ["f1456 (via echo)"]


@pytest.mark.parametrize("files, left_out", [(1001, []), (1002, ["Lines left out here: 1."]), (2500, ["Lines left out here: 1499."])])
def test_the_block_says_how_many_lines_it_left_out(tmp_path, files, left_out):
    result = Gate(tmp_path).run([H(), U("t0", "echo abc123 is done | tee" + "".join(f" f{i}" for i in range(files))), R("t0", body="")],
                                final="Written.", background_tasks=RUNNING)
    assert_verdict(result, "BG")
    lines = result.reason.splitlines()
    assert [line for line in lines if "left out" in line] == left_out
    assert sum(line.startswith("  • Task reference") for line in lines) == min(files, 1001)      # the first file and 1,000 more


@pytest.mark.parametrize("word", ["sandbox ", "deni ", "hook ", "refus ", "block "], ids=str.strip)
def test_the_time_to_read_an_exit_code_grows_with_the_result(word):
    """Growth, not speed, as above: 8 times the text took about 60 times as long."""
    def best(size):
        times, text = [], "Exit code 1\n" + word * (size // len(word))
        for _ in range(5):
            started = time.perf_counter()
            assert gate._exit_code(text) == "1"
            times.append(time.perf_counter() - started)
        return min(times)
    assert best(64000) / best(8000) < 25


def _old_refusal(text):
    return re.search(r"permission\s+denied|unknown[ -]tool|tool\s+(?:not\s+found|unknown)|"
                     r"(?:sandbox|hook)[^\n]*(?:block|deni|refus)|"
                     r"(?:block|deni|refus)[^\n]*(?:sandbox|hook)", text, re.I) is not None


def test_control_every_refusal_is_read_as_before():
    """`refusandbox` holds both words and no refusal of a sandbox: they share a letter."""
    def refusal(text):
        return gate._exit_code("Exit code 1\n" + text) is None
    assert [refusal(text) for text in ("refusandbox", "refusandbox deni", "sandbox\ndenied", "a hook refused it")] == [
        False, True, False, True]
    parts = ["sandbox", "hook", "block", "deni", "refus", "refusandbox", "Hooks", "BLOCKED", "\u017fandbox", "bloc\u212a", "refu",
             "x", " ", " ", " ", "\n", "\n", "\r", "\u2028", "permission", " denied", "tool", " not found", "unknown", "-tool"]
    rng = random.Random(2)
    said = []
    for _ in range(20000):
        text = "".join(rng.choices(parts, k=rng.randint(1, 9)))
        said.append(refusal(text))
        assert said[-1] == _old_refusal(text), ascii(text)
    assert 2000 < sum(said) < 18000


def _old_strip(text, blank):
    text = re.sub(r"```.*?```", blank, text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", blank, text)
    text = re.sub(r"(?m)^\s*>.*$", blank, text)
    return re.sub(r"[“\"][^”\"\n]*[”\"]", blank, text)


def _old_subjects(text, gap):
    out = gate.subjects(text, SUBJECTS)
    for m in re.finditer(r"\b([A-Za-z][\w.-]*?)\.?\s+(?:job\s+|task\s+|service\s+)?"
                         r"(?:is|are|has|have)\s+(?:still\s+)?(?:running|working|in" + gap + r"progress|pending)\b",
                         text, re.I):
        out |= {m.group(1).lower()} - NON_SUBJECTS
    return out


def _same(text):
    """What the new functions say about TEXT, asserted to be what the old patterns said: (changed, subjects)."""
    for blank in (" ", gate._QUOTED):
        assert gate.strip_quoted(text, blank) == _old_strip(text, blank), ascii(text)
    for gap in (" ", r"\s+"):
        assert gate.claim_subjects(text, SUBJECTS, NON_SUBJECTS, gap) == _old_subjects(text, gap), ascii(text)
    if "```" not in text:
        old = re.sub(r"(?m)^\s*>[^\n]*", "", text)
        assert list(gate._background_clauses(text)) == list(gate._background_clauses(old)), ascii(text)
    return _old_strip(text, " ") != text, bool(_old_subjects(text, " "))


def test_control_every_text_is_read_as_before():
    parts = ["a", "-", "a-", ".", "_", " ", "  ", "\n", "\n\n", "\r", "\t", "\x1f", " ", "“", "”", '"', "`", "```",
             ">", "> ", "é", "ſ", "K", "1", ". ", ";", "The ", "it ", "widget", "job", " job ", " task ",
             " is ", " are ", " has ", "still ", "running", " is running", " is still running", "in progress",
             "in\nprogress", "pending", "run.log"]
    rng = random.Random(1)
    said = [_same("".join(rng.choices(parts, k=rng.randint(1, 20)))) for _ in range(20000)]
    assert sum(changed for changed, _ in said) > 2000 and sum(named for _, named in said) > 2000


def test_control_the_prose_of_this_repository_is_read_as_before():
    files = sorted(ROOT.glob("*.md")) + sorted((ROOT / "guard").glob("*.md")) + sorted((ROOT / "specs").glob("*.md"))
    said = [_same(path.read_text(encoding="utf-8")) for path in files]
    assert any(changed for changed, _ in said) and any(named for _, named in said)


@pytest.mark.parametrize("text, clauses", [
    ("release-42 is done", [("release-42 is done", False)]),
    ("The import runs. release-42 is done, is abc123 done? No",
     [("The import runs", False), ("release-42 is done", False), ("is abc123 done", True), ("No", False)]),
    ("> abc123 is done\nrelease-42 is done", [("", False), ("release-42 is done", False)]),
    ("release-42 is done\n> abc123 is done\nThe import runs.",
     [("release-42 is done", False), ("", False), ("The import runs", False), ("", False)]),
    ("release-42 is done\n\n  > a; b\n  > c\nThe import runs",
     [("release-42 is done", False), ("", False), ("", False), ("The import runs", False)]),
    ("a > b is done", [("a > b is done", False)]),
], ids=["prose", "sentences", "quote first", "quote between", "two quoted lines", "a sign in a line"])
def test_control_the_clauses_of_prose_with_and_without_block_quotes(text, clauses):
    """Written out: _same() reads both of its texts with the new function, so it cannot see a clause that is lost."""
    assert list(gate._background_clauses(text)) == clauses


@pytest.mark.parametrize("clause, contradicted", [
    ("abc123 is done", True), ("abc123" + " " * 40 + "is" + " " * 40 + "done", True), ("abc123 : done", True),
    ("abc123:done", True), ("abc123" + " " * 40 + "is" + " " * 40 + "next", False),
], ids=["one blank", "many blanks", "colon behind a blank", "colon", "not done"])
def test_control_the_end_of_a_background_clause(clause, contradicted):
    assert _scan(clause)[1] == ([("abc123", "running", None)] if contradicted else [])


@pytest.mark.parametrize("text, subject", [
    ("a-b-widget is running", "a-b-widget"), ("-widget is running", "widget"), ("9widget x. is running", "x"),
    ("widget.. is running", "widget."), ("é-widget job is still pending", "widget"),
    ("one is running-two is running", "two"),
], ids=["whole word", "behind a hyphen", "one full stop", "two full stops", "behind a letter", "behind a claim"])
def test_control_the_edges_of_a_subject(text, subject):
    _same(text)
    assert subject in gate.claim_subjects(text, SUBJECTS, NON_SUBJECTS)


@pytest.mark.parametrize("shape", ["word", "chain", "options"])
def test_one_command_does_not_read_each_suffix(shape):
    """Sixteen times as much input. Time just the operation that used to repeat the scan."""
    def best(n):
        if shape == "word":
            text = "echo $(" + "c" * n + ")"
            scan, expected = lambda: gate._group_end(text, 5), len(text)
        elif shape == "chain":
            command = "pgrep deploy && " * n + "pgrep deploy"
            view, candidates = gate._runtime_candidates({"command": command}, *gate.compile_config(gate.DEFAULT_CONFIG)[2:4])
            scan, expected = lambda: gate._status_credit(view, candidates, False), ({"deploy"}, set(), {})
        else:
            command = "echo " + "-n " * n + "deploy is running > f"
            scan = lambda: gate.file_bodies("Bash", {"command": command}, gate.DEFAULT_CONFIG)
            expected = [("f", "deploy is running", "echo", None)]
        times = []
        for _ in range(3):
            start = time.process_time()
            assert scan() == expected
            times.append(time.process_time() - start)
        return min(times)
    size = {"word": 150, "chain": 300, "options": 2400}[shape]
    assert best(16 * size) < 48 * best(size)


def test_one_command_shares_the_group_sentinel(monkeypatch):
    """A new string for every group copied the whole command each time."""
    inputs, group_end = [], gate._group_end

    def observe(text, i):
        inputs.append(text)
        return group_end(text, i)

    monkeypatch.setattr(gate, "_group_end", observe)
    command = "echo" + " $(x)" * 80
    assert gate._status_view(command)["valid"]
    assert len(inputs) == 80 and len({id(text) for text in inputs}) == 1


def test_one_command_reads_a_stage_once_for_all_its_heredocs(monkeypatch):
    calls, head = [], gate._stage_head

    def observe(stage):
        calls.append(stage)
        return head(stage)

    monkeypatch.setattr(gate, "_stage_head", observe)
    command = "cat > f" + " <<X" * 80 + "\n" + "".join(f"{i}\nX\n" for i in range(80))
    bodies = gate._heredoc_bodies(command, ["cat"], lambda path: True)
    assert [(list(files), text, joined) for files, text, joined in bodies] == [(["f"], str(i), None) for i in range(80)]
    assert len(calls) <= 2  # downstream files and the stage itself


def test_control_one_command_with_groups_operators_and_files():
    assert not gate._status_view("echo $(x) $(y")["valid"]
    assert gate.split_shell("echo $(case x in x) echo c;; esac); echo e") == ["echo $(case x in x) echo c;; esac)", "echo e"]
    view, candidates = gate._runtime_candidates({"command": "pgrep deploy && true || true"}, *gate.compile_config(gate.DEFAULT_CONFIG)[2:4])
    assert gate._status_credit(view, candidates, False) == (set(), set(), {"deploy": "or"})
    command = "echo -n -E -x -n > a; cat <<X <<Y > b | tee c\nx\nX\ny\nY\n"
    assert gate.file_bodies("Bash", {"command": command}, gate.DEFAULT_CONFIG) == [
        *((path, body, "heredoc", None) for body in ("x", "y") for path in ("b", "c")), ("a", "-x -n", "echo", None)]


@pytest.mark.parametrize("count", [1, 1100])
@pytest.mark.parametrize("before, after", [
    ("", "echo ok"), ("", "case x in x) echo ok;; esac"), ("", "esac ok"), ("case x in x) echo ok;; ", "esac"),
], ids=["echo", "case", "bare esac", "closing esac"])
def test_time_prefixes_in_a_group(tmp_path, count, before, after):
    group = "$(" + before + "time " * count + after + ")"
    assert gate._group_end(group + "; echo second", 0) == len(group)
    command = f"pytest suite; echo {group}; echo second"
    config = {"verification_commands": [r"pytest\b"], "subjects": ["suite"], "claim_patterns": ["is passing"]}
    result = Gate(tmp_path).run([H(), U("t", command), R("t", body="ok")], final="The suite is passing.", config=config)
    assert_verdict(result, "UCB", contains=["  • Probe of suite: status masked by a later command; run the probe as its own call."])


@pytest.mark.parametrize("command, expected", [("echo a b", "a b"), ("printf a b", "a b"), ("echo -n a b", "a b")])
def test_arg_bodies_skip_a_slice_without_options(monkeypatch, command, expected):
    head = gate._stage_head

    class Arguments(list):
        def __getitem__(self, key):
            assert not isinstance(key, slice) or key.start
            return super().__getitem__(key)

    def observe(stage):
        name, args, targets, heres = head(stage)
        return name, Arguments(args), targets, heres

    monkeypatch.setattr(gate, "_stage_head", observe)
    bodies = gate._arg_bodies(command + " > f", [], ["echo", "printf"], lambda path: True)
    assert [text for _, text, _ in bodies] == [expected]


def _many_records(shape, size):
    """A turn of SIZE records. `ends`: each call is started in the background and the harness reports its end two calls
    later. `open`: a third of the records are calls that never got a result, and ordinary calls with results follow."""
    records = [H()]
    if shape == "shared":
        # All starts name one task. Every read reports its end, but none can pick a unique call.
        for i in range(size // 4):
            records += [U(f"t{i}"), R(f"t{i}", body="Command running in background with ID: shared.")]
        for i in range(size // 4):
            read = U(f"r{i}")
            read["message"]["content"][0].update(name="TaskOutput", input={"task_id": "shared"})
            records += [read, R(f"r{i}", body="<status>completed</status><exit_code>0</exit_code>")]
        return records
    if shape == "open":
        records += [U(f"x{i}", "pgrep -af deploy") for i in range(size // 3)]
    for i in itertools.count():
        if len(records) >= size:
            return records[:size]
        if shape == "open":
            records += [U(f"t{i}"), R(f"t{i}")]
            continue
        use = U(f"t{i}")
        use["message"]["content"][0]["input"]["run_in_background"] = True
        records += [use, R(f"t{i}", body=f"Command running in background with ID: b{i}. You will be notified when it completes.")]
        if i > 1:
            text = (f"<task-notification>\n<task-id>b{i - 2}</task-id>\n<tool-use-id>t{i - 2}</tool-use-id>\n<status>completed</status>\n"
                    f'<summary>Background command "Run it" completed (exit code 0)</summary>\n</task-notification>')
            records.append({"type": "attachment", "sessionId": "S",
                            "attachment": {"type": "queued_command", "prompt": text, "commandMode": "task-notification"}})


@pytest.mark.parametrize("shape", ["ends", "open", "shared"],
                         ids=["ends of runs in the background", "calls without a result", "one task id"])
def test_the_time_to_pair_results_grows_with_the_records(shape):
    """Growth, not speed: each result and each end looked through all calls that were open, so eight times the records took
    about 64 times as long. Under its id a call is found at once."""
    def best(size):
        records, times = _many_records(shape, size), []
        for _ in range(3):
            started = time.perf_counter()
            pairs = gate.select_records(records, {"prompt_id": "P", "session_id": "S"})[1]
            times.append(time.perf_counter() - started)
        if shape == "ends":      # every end but the last two, with the call that it ends
            ends = [pairs[id(d)] for d in records if d["type"] == "attachment"]
            assert len(ends) > size // 4 and all(len(end) == 1 and end[0][1]["is_error"] is False for end in ends)
            calls = [d["message"]["content"][0] for d in records if d["type"] == "assistant"]
            assert all(end[0][0] is calls[i] for i, end in enumerate(ends))
        if shape == "shared":
            assert len(pairs) == size // 2
            for call, answer in zip(records[1::2], records[2::2], strict=True):
                assert pairs[id(answer["message"]["content"][0])] is call["message"]["content"][0]
                assert id(answer) not in pairs
        return min(times)
    assert best(32000) / best(4000) < 25


def test_control_a_result_finds_only_the_call_of_its_id():
    """As before: one id for two calls is no pair, a call in front of another prompt is none, and a second result for one
    call finds nothing."""
    def pairs(*records):
        return gate.select_records([H(), *records], {"prompt_id": "P", "session_id": "S"})[1]
    use, other, result = U("a"), U("b"), R("a")
    block = result["message"]["content"][0]
    assert pairs(use, other, result)[id(block)] is use["message"]["content"][0]
    assert pairs(use, U("a"), result) == {}
    assert pairs(use, H(p="P0"), result) == {}
    again = R("a")
    assert id(again["message"]["content"][0]) not in pairs(use, result, again)
    assert pairs(use, H(p="P0"), U("a"), result)[id(block)] is not use["message"]["content"][0]
