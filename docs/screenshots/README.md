# Screenshots of fleet-tui, by date

The [README](../../README.md#fleet-tui-running) shows the pictures of December 9 and December 11, 2026. All pictures,
newer ones too, have a dated entry here. Newest first.

| Date | Version | Picture |
|---|---|---|
| 2026-12-23 | v5.71 | [five Claude agents and a codex run](#2026-12-23-v571) |
| 2026-12-11 | v5.59 | [grok, codex and Claude, and a table of local models](#2026-12-11-v559) |
| 2026-12-09 | v5.58 | [Qwen4 on the main box](#2026-12-09-v558) |
| 2026-09-04 | v5.39 | [three codex runs at once](#2026-09-04-v539) |
| 2026-08-31 | v5.31 | [the second box under load](#2026-08-31-v531) |

The version is the one in the header of the picture. The pictures show my own in-house build. As of December 23,
2026, each version listed here is newer than the `tui/` sources in this repository.

**Substitutions.** Every picture is a real screen, and I changed no measured value: speeds, memory, temperatures and
counts of runs are as they were. The address of the second box is always replaced by `192.0.2.64`, an address reserved
for documentation. Home paths are shortened to `~/`. Private titles, questions, file names and account names are
replaced by neutral text. Since December 23, 2026, the lines that describe the security state of my machines are
replaced too, in every picture and in square brackets: how many dependencies are behind upstream (`[hidden]`), which
ones and in which versions (`[name and versions]`), the version of ollama (`[ver.]`), a line about the backup, and in
the inbox the names of failed automations and of an outside project. What was replaced is listed under each picture.

## 2026-12-23, v5.71

[![fleet-tui v5.71 on December 23, 2026: six cloud runs in flight and gemma4:12b loaded on the second box](fleet_tui_v5.71_2026-12-23.png)](fleet_tui_v5.71_2026-12-23.png)

**What it shows.** Six cloud runs in flight: one codex run on GPT-6.1 Terra and five Claude agents, each with its
task and its running time. The codex run is 28 seconds old, the oldest of the agents, all on Opus 5.6, 136 minutes. The
third agent, on monitor screenshots, is the one that took this picture. The codex lane has 829 admits from the main box
and 5 from the second. The second box has `gemma4:12b` loaded on its discrete GPU, 8.1 GB, last measured at 55.6
tokens per second. That GPU is at 0%, 33°C and 2.0 W at that moment: the row tells that the model is loaded, the GPU
line whether it works.

**What changed since v5.59.**

- A panel that cannot show all its lines says how many are hidden, as JOBS does here with `↓ 35 more`. That counts the
  lines of the whole panel, both columns together. The `47` in its title counts the jobs of the main box only. The
  older pictures cut lines off without a word.
- The LOCAL block has lost its `adm` column, which never held anything but a dash.
- POSTURE no longer shows an aborted backup once a later push has gone through.

**What is not in order.** The CPU is at 88°C, the main disk is 87% full, the last backup was `PARTIAL`, and dependencies
are behind upstream. The inbox holds three items, the first of them four failed automations. Six requests for advice are
listed with `correct=?`: nobody has recorded yet whether the advice was right.

**Still wrong.** Two of the DOWNLOADS rows carry pieces of the shell command that fetched the file: `prompt_v[ver.].go;`
with its semicolon, and `$q`. That is the first fault described under v5.58.

**How it was made.** The program ran without a terminal, 216 columns by 76 rows, with read-only access to the
machine, and exported the picture itself. The panel heights were set so that only JOBS has lines left over.

**Replaced:** the address; one home path; in DOWNLOADS the prefix of one file name (twice), one whole file name and
one host name (three times, `api.example`); one project name in a receipt; three questions under ADVICE; the version of
ollama on the second box and in one file name (twice); in POSTURE the number of dependencies behind and the three lines
that name one; in INBOX the names of the four failed automations.

This was the README's second picture until the one of December 11 took its place.

## 2026-12-11, v5.59

[![fleet-tui v5.59 on December 11, 2026: five cloud runs of three providers in flight and a table of local models](fleet_tui_v5.59_2026-12-11.png)](fleet_tui_v5.59_2026-12-11.png)

**What it shows.** Five cloud runs in flight at 4:11 pm: two on grok, two on codex (GPT-6.2 Sol and GPT-6 Astra) and one
Claude agent on Fable 5.2, between 39 seconds and 8 minutes old. No local model is loaded. The LOCAL block lists what the
local models had done until then. Seven receipts of the second box are for `format.py` and `governance.py`, two source
files of this monitor, written by `qwen3.8:27b-r9700`, which is `qwen3.8:27b` set up for the card of that box. The [README](../../README.md#fleet-tui-running) goes through it panel by panel.

**What changed since v5.58.**

- GOVERNANCE has a LOCAL block beside the lanes: runs, failures and last run for each local model on each box. It counts
  only dispatches that wrote a receipt, and says so.
- Receipts of local models no longer carry the prefix `openai/`.
- The Claude agent's row names its model, here `Claude (Fable 5.2)` instead of `Claude (Claude)`.

**What is not in order.** The main disk is 88% full, the last backup was `PARTIAL`, dependencies are behind upstream, and
the inbox holds six items. The CPU is at 75°C, and one grok run is marked stale. JOBS shows eight of the 52 jobs of the main box and does not say that the rest is cut off. Two
of the DOWNLOADS rows carry pieces of shell commands, the first fault described under v5.58. On the second box 27.28 of
31.9 GB of video memory are in use while its ollama has nothing loaded.

**How it was made.** I exported it from the running monitor. The frame of the terminal window is cut off.

**Replaced:** the address; the titles of two cloud rows; one question under ADVICE; the version of ollama on the second
box; in POSTURE a line about the backup, the number of dependencies behind and a second count beside it, and the three
lines that name one; in INBOX the names of the failed automations, the project in the GitHub alert and the detail of the
supply-chain alert.

## 2026-12-09, v5.58

[![fleet-tui v5.58 on December 9, 2026: Qwen4 in flight on the main box beside six cloud runs](fleet_tui_v5.58_2026-12-09.png)](fleet_tui_v5.58_2026-12-09.png)

**What it shows.** Seven runs in flight at 4:10 pm: one local model and six cloud runs. The local one is `qwen4-iq4xs`
on the main box with 14.1 GB, and `gpu0` has 15.0 of 15.9 GB in use. The cloud runs are three on grok, one on codex with
GPT-6.2 Sol, one on agy with Gemini 4 Carbon and one Claude agent, between 25 seconds and 57 minutes old. The second box
has nothing loaded.

`gpu0` is at 1% at that second. A local server counts as in flight while a client has a connection open to it, whether
or not the GPU is computing. Six receipts of `qwen4-iq4xs` from 4:07 to 4:09 pm show that it had been writing files just
before.

**What is not in order.** The main disk is 88% full. The last backup was `PARTIAL`, dependencies are behind
upstream, and the inbox holds five items, the first of them four failed automations. The title of JOBS counts 52
on the main box, the panel shows nine of them, and nothing on the screen says that the rest is cut off.

**Two faults in this picture.**

- Two of the DOWNLOADS rows are pieces of shell commands, one of them `p.html);`. The recorder that writes
  this list can mistake parts of a command for a file name. As of December 23, 2026 it still does.
- Eight receipts, six for the main box and two for the second, put `openai/` before the name of a local Qwen4. None of
  those files came from OpenAI: the prefix only names the kind of interface the local server offers. v5.59 removed it
  from the display one day later.

**What changed since v5.39.**

- The card of the second box counts the models on disk and lists the Qwen4 files apart from the others. Its uptime
  is written in days, hours and minutes, and Cursor is among the agents.
- The theme is another one, `textual-dark` with orange frames; the header names it.

**Replaced:** the address; the title of the fifth cloud row, now `[private title, replaced by text of the same length]`;
in POSTURE a line about the backup, the number of dependencies behind and the line that names one; in INBOX the names of
the four failed automations and the project in the GitHub alert; the version of ollama on the second box.

## 2026-09-04, v5.39

<details>
<summary>Three codex runs at the same time (click to open)</summary>

[![fleet-tui v5.39 on September 4, 2026: three codex runs in flight at the same time](fleet_tui_v5.39_2026-09-04.png)](fleet_tui_v5.39_2026-09-04.png)

</details>

**What it shows.** Three codex runs at once, 13 minutes, 2 minutes and 46 seconds old, and the `codex` lane counts
3 live. By my run records all three used GPT-6 Astra. The picture names it only for the first; the other two rows say
`codex (dispatch)`. No local model is loaded on either box.

**What changed since v5.31.**

- Cloud rows say what each run is working on and for how long. Before, most said only `fleet dispatch` or `dispatch`.
- In the lane table, runs from the second box are written as a plain number, `+2`. Before, the name of the box was shortened after it.

**Replaced:** the address; in POSTURE a line about the backup, the number of dependencies behind and the two lines that
name one; the version of ollama on the second box. The title bar of the terminal window, which showed a path, is cut off. The pop-up in the
lower right corner was on the screen and hides the end of a DOWNLOADS row.

## 2026-08-31, v5.31

[![fleet-tui v5.31 on August 31, 2026: qwen3.8:27b on the second box's R9700 beside six cloud runs](fleet_tui_v5.31_2026-08-31.png)](fleet_tui_v5.31_2026-08-31.png)

**What it shows.** The second box is working: its R9700 is at 97%, 66°C and 299 W with `qwen3.8:27b-r9700` loaded,
17.0 GB at 77.1 tokens per second. The highest rate my throughput log had for `qwen3.8:27b` at that time was 74.6; that
figure is not in the picture. The integrated GPU of the same box is at 0% and 46°C: two devices in one box, in very
different states.

Seven runs are in flight: one local model, `gemma4:12b` on the main box, and six cloud runs through four providers (grok,
kimi, codex twice, and Model Studio twice). The lane table keeps the boxes apart: claude has 908 admits from the main
box and 1 from the second.

**What is not in order.** The backup is `PARTIAL`: the push of the repositories is stale, last good on August 30.
Dependencies are behind upstream. The inbox holds three items. The one past request for advice has its outcome open, `correct=?`.

This was the README's picture until December 23, 2026.

**Replaced:** the address; two home paths; since December 23, 2026, also in POSTURE a line about the backup and the
number of dependencies behind, in INBOX the project in the GitHub alert, and the version of ollama on the second box.
