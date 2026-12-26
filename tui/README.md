# fleet_tui — configurable fleet monitor

## What this is
The [Textual](https://textual.textualize.io/) **monitor + inbox + quick-control** window reads existing state files and exposes thin owner-initiated controls. It is not an orchestrator, editor, or intervention gateway. The authoritative version is `VERSION = 4.0` in `fleet_tui/app.py`.

## Architecture — a strict one-way pipeline
So a local model can own the data/format layer in bounded, test-gated tasks without fighting the event loop:
| Layer | Rule |
|---|---|
| **`fleet_tui/sources/*.py`** (27 modules, excluding `__init__.py`) | Pure **headless** readers — read files / shell-outs → records. **Zero `textual` import**, unit-testable against `tests/fixtures/`. Each reader wrapped in try/except returning a **safe default** (never raises). |
| **`fleet_tui/widgets/format.py`** | Dumb pure **formatters** — records → Rich-markup strings. No I/O, no state. |
| **`fleet_tui/app.py`** | The Textual **App** — layout, timers, key bindings, modals, the paint loop; an embedded `pyte` terminal (Ctrl+`). |
| **`fleet_tui/models.py`** | **Frozen** dataclass contracts (change a field → update every source + widget). |

Also: `fleet_tui/fleet_cli/` (control-plane runners), `tests/` + `tests/fixtures/` (hermetic), `specs/`, `AGENTS.md` (repo DOX root), `CHANGELOG.md`, `pyproject.toml`, `run.sh`, and `restart.sh`.

## What the command line prints

A CI service reads some lines of a log as commands: `##[...]` and `##vso[...]` anywhere in a line, and `::name::` at its start. The command
`fleet` quotes names, paths, arguments and the output of dispatches, which can hold such text. So it prints `##[` as `##\x5b` and a `::` at the
start of a line as `\x3a:`, in an error message and a traceback too. The traceback of `python -m fleet_tui.serve` is printed in the same way, and so is that of `python -m fleet_tui` if it cannot start. A name with a character that does not print is quoted as Python writes it if it is part of a
usage error. In JSON the `[` is `\u005b`, which is the same text to a JSON reader. All other text is printed as it is.

When `fleet postmortem` sees an apparent refusal, it points to the provider's end reason first and omits retry advice.
A nonempty `stop_reason` or `finish_reason` in a JSON result takes precedence over the opening words.
If the log does not start with a JSON record, it also looks for one behind up to three lines of a wrapper, not counting blank ones. Such a record has to start its line or follow another record on it, and it counts only if its end reason reports a refusal. The search stops at the start of a code block, at a line that starts with four spaces or a tab, and at a line that ends with an open bracket or a comma.
The words alone can be misleading when a log opens with a quoted refusal. An ordinary timeout keeps its retry advice.
For a secret guard stop, check what the guard matched and refer a possible false positive to the fleet operator.
In JSON, `brief_snippet` holds the first 200 characters of the stored brief or an empty string if it is absent.
The output supplies the tail and the failure classification.

## Panels with more lines than fit

A panel whose text is longer than its place has a bar on the right, and its bottom border says how many lines are out of sight, for example
`more lines: 3 above · 9 below`. A panel that is too narrow for that text says `3 above · 9 below`. One that is too narrow for that as well says `↑3 ↓9`, with an arrow in the place of each word. The wheel scrolls the panel under the pointer. For the keys a panel needs the focus: `Tab` and `Shift+Tab` go from
one panel to the next, and the one that has it has a thick border. Then `↑`, `↓`, `PgUp`, `PgDn`, `Home` and `End` scroll it. All other keys do what they
do without it. A click still does what it does in that panel and does not give it the focus. If it opens a window, the keys go to the window until that
is closed; otherwise what is typed still goes to the embedded terminal if that is open.

A refresh leaves the place as it is. It counts lines from the top, so if a row is added above, the text moves down by it. If the text gets shorter than the place,
the panel shows its last lines. A click takes the row under the pointer, also in a panel that is scrolled. A panel that is closed and opened again begins
at the top. Every panel keeps at least one line. On a screen of fewer than 24 lines they do not all fit; then the whole page scrolls, with
the wheel at the end of a panel or on the line above them, and `Tab` brings each panel into sight.

## JSON answers of the command line

`python -m fleet_tui.fleet_cli status --json` and `context --json` print one object. `running_jobs_count` is the number of jobs
that run now, always a number. `jobs_file_unread` is `true` if `jobs.json` is there and could not be read, or holds no list of
jobs; the count then leaves out every job of that file, so 0 does not say that none runs. Otherwise it is `false`, also without
that file. `jobs_rows_unused` is there only if entries of that file could not be used, such as a number in the place of a job, and is how many;
the counts leave them out. `digest --json` has the same keys in `counts`, for its `jobs_ok`, `jobs_fail` and `jobs_running`. `loaded_models` gives
the name and size of each loaded model, not whether it is at work. A sidecar stays in the list whatever ollama says. If the list holds no model of ollama, ollama has none loaded or did not answer; only the text form says which. Whether a model is at work is shown in the MODELS panel, which marks a sidecar with `?` if `ss`,
which it asks for open connections, gave no answer. A connection that `ss` lists counts as work, also if `ss` ended with an error.
The size, `gb`, is `null` for a sidecar whose memory could not be read, and `?GB` in the panels.

`gpu` has one object for each card, with `used` and `total` (MiB), `temp` (°C) and `util` (the load in percent). Each is a number, or
`null` if `nvidia-smi` gave none for this card, so a card that has fallen off the bus is an object with four `null`. The place in the list is the
number of the card: the one that `nvidia-smi` gives in its row, or else the place of the row. An error message or an empty row that has no
number stands for the first number that no row has. `gpu_unread` is `true` if `nvidia-smi` gave no list, so that an empty `gpu`
does not say that there is no card, if it ended with an error or printed a line that is no row, so that a card can be missing, and if two rows have
the same number or a row with a value has none. The text form of both commands says which; an error comes before the numbers. Otherwise it is `false`, also
if there is no `nvidia-smi` on `PATH` and `gpu` is empty. An object with four `null` does not make it `true`. It can be a card whose row has no
value, and also a lower number that no row gave, which may be a card that was not listed.

The same holds in the monitor. HEALTH shows such a card as `could not be read (nvidia-smi)`, a single value as `?`, and an answer of
`nvidia-smi` that is no list of cards, or ended with an error, in a row of its own. A card whose temperature is not known raises no heat alert, and
nor does one that is not listed. So the header then says, for example, `gpu0 temp not read` and not `✓clear`, the dot of HEALTH is yellow
unless an alert makes it red, and the window of the alerts names the card. If two rows have the same number, or a row with a value has none, every
card is still shown and raises its alert, but the second one stands in the next free place, so its number can be wrong. HEALTH, the
window of the alerts and the text of both commands say so, and the header says `gpu numbers not sure`, unless a temperature is not known, which comes
first there. If `nvidia-smi` ended with an error too, HEALTH, the window and the text say that perhaps not every card is listed, and nothing of the numbers. The memory and the load, which some cards never tell, do not
change the header. Without an `nvidia-smi` on `PATH` nothing is said of cards at all; if there is one and it cannot be started, it counts as one that fails.

An ollama model counts as at work while a card has a load of 20% or more. If the load is not known, because `nvidia-smi` is missing,
fails or gives none for one of the cards, and no other card has that much, the MODELS panel marks the model with `?`. The same holds if the
numbers of the cards that it lists do not run from 0 without a gap, as a card that is not listed may be the one at work. That the last card is
missing cannot be seen in this way. The key `u`
leaves such a model loaded and says so, as the model may be at work. It does so on every machine without an NVIDIA card; there
`ollama stop <model>` unloads one. `u` also leaves a sidecar loaded, as ollama does not run it.

The load of a card says nothing of a model that ollama runs on the CPU. So a model of which ollama has put nothing on a card (`size_vram` of
its `/api/ps` is 0) is marked with `?` whatever the load is, and `u` leaves it loaded and says why. One that is partly on a card counts as at work
from a load of 20%, and is marked with `?` below it, not `idle`: while it works, the card waits for the CPU most of the time, so its load
can stay low. If ollama gives no `size_vram`, or one that is no amount, it is not known where the model runs: it is marked with `?` and stays loaded in the same way.
`ollama stop <model>` unloads any of them.

`u` asks ollama for the loaded models when it is pressed, but the GPU load it acts on can be older. A load is used for up to two
seconds, and the panels, which are refreshed every second, have usually read one shortly before. Only if there is none that recent
does `u` read the load itself, after the list of models. In both cases it asks the three sidecar ports after that, one by one, and only then starts
`ollama stop`. So two seconds are not the limit: the load is as old as it was in the cache, and older by what the sidecars take. A port where
nothing runs costs next to nothing. A sidecar that is slow can take about 15 s: 2 for its answer, 10 for its memory and 3 for its connections.
With a load that was 1.9 s old and three sidecars that took 1.5 s each, I measured 6.4 s. A clock that is set back adds to it too. `u` starts `ollama stop` for each idle model and does not wait for it, so it says that the
command was sent, not that the model is unloaded; the MODELS panel shows that. If ollama does not answer, `u` says so and unloads nothing. A request that starts after the load was read is not seen, and `u` can cut it off.

A row of `/api/ps` whose `name` is missing, empty or no text is no model to MODELS and `u`. It is left out, both say how many there are, and
nothing is stopped for it. HEALTH and the text of `fleet status` and `fleet context` leave it out and count it too; their JSON leaves it out without a
count. A row of `/api/tags`, the models on disk, is treated the same way in MODELS and in the window of `m`. If ollama does not answer, MODELS says that
its models are not known, also on a machine without ollama; `(no models)` stands there only if ollama answered that it has none. HEALTH and the text of `fleet status` and `fleet context` then say
`ollama did not answer: its loaded models are not known`, under the sidecars if there are any, and `loaded: none` or `None` only if ollama answered
that it has none. If ollama answered only with rows that name no model, they say how many rows could not be used, and neither `loaded: none` nor `None`. Their JSON has no key for any of this: a sidecar stays in `loaded_models`, and a list without a model of ollama stands for an ollama that has none loaded and for one that did not answer.

## Boxes configuration

Optional `~/.fleet_tui/boxes.json` is a list (or `{ "boxes": [...] }`) of box objects. Each has `name`, `kind` (`local` or `remote`), optional relay paths (`receipts_path`, `models_path`, `ledger_path`, `downloads_path`, `throughput_path`), and `device_labels`. `health_path` is accepted too, but nothing reads it: the HEALTH panel shows only the machine the TUI runs on. A label maps a device key to `{ "badge", "color", "power_cap_w" }`. A `power_cap_w`, or a `gb`, `port`, `tok_s` or `admits` in a relay file, counts as missing if it is not a number of 0 or more with at most 19 digits before the point. With no file, the TUI uses one box named `local` and its existing local readers. So it does with a file that is there and could not be read, or whose boxes are no list; the MODELS panel then says so. An entry without a `name` or without one of the two kinds is left out, and the panel says how many there are. A model in a relay file has a `name`, and may have `loaded`, `busy`, `state` (`busy`, `idle`, `asleep` or `down`), `port`, `device` and `wake_on_use`. A `state` counts before `busy`; without one, `"busy": null` says that it is not known whether the model is at work, and the panel says that too. See [`docs/boxes.example.json`](docs/boxes.example.json).

## Receipt fields

A box's `receipts_path` names a JSONL file: one JSON object per line, UTF-8, each ending in a newline.
Only a newline ends a row, so other line separators inside a string are safe. Give the full path, or one that
starts with `~/`: in every path field of `boxes.json`, `~` and `~/...` stand for the home directory. `~name` and
environment variables are not expanded.

| Shown | Key | Dispatch wrapper key | If there is no value |
| --- | --- | --- | --- |
| Name | `name` | `artifact_path` (its file name) | The row cannot be used |
| Status | `rc` | `exit_status` | `unknown` |
| Size | `bytes`, then `size` | `bytes` | 0 |
| Date, and the newest-first order | `ts` | `timestamp` | Blank, sorted last |
| Model | `model` | none | Blank |
| Box | `box` | none | The box whose file it is |

A key that is missing, null or `""` has no value. When both keys of a row have one, the left key wins. Status is
`ok` for exit code 0, `empty` for exit code 0 with 0 bytes, and `failed` for any other code. `0` and `"0"` mean the
same. `true`, `false`, a fraction, a list or an object is not an exit code, and that row cannot be used. The same
holds for a size that is not a whole number of 0 or more, or has more than 19 digits. A time that is a number is
shown as it was written, so 0 is shown as `0` or `0.0`; `false` and an empty list or object are shown as blank.

[`dispatch-wrapper.sh.template`](../templates/dispatch-wrapper.sh.template) writes one indented
`<output>.receipt.json` per run, not JSONL. Append each one to the box's file as a single line:

```bash
python3 -c 'import json, sys; print(json.dumps(json.load(open(sys.argv[1]))))' \
    out.md.receipt.json >> /path/to/receipts.jsonl
```

The wrapper records no model that answered, only a `lane` holding what was requested, so the model stays blank
for its receipts. If your own writer knows both, put the model that served the run in `model`. `lane`, `outcome`,
`sha256` and any other key are not read: status says how the process exited, not whether its output passed a check.

### Rows that could not be used

The receipt, download and background-agent readers skip a bad row and keep the rest of the file. A bad row is not
blank and is not valid UTF-8, not a JSON object, or lacks a value its reader needs. The MODELS panel shows how many
were skipped, next to that data: `2 download rows could not be used`. Receipt counts stand under the grid and name
the box, also for a box that has no column. The count covers the whole file, not only the newest rows on screen.
A last row still being written counts until it is complete. A missing file shows no rows and no count; a link
to a file that is not there is a missing file. For a file that is there and could not be read the panel says so:
`desk: receipts file could not be read` with the name of the box, `1 download file could not be read`,
`1 background-agent file could not be read`. A downloads file that several boxes name with the same path counts once.

- Downloads need `file`. A `ts` that is missing, null, `""`, `[]` or `{}` is read as 0, and the row is
  used. Rows are sorted by this number, highest first, so 0 comes before a negative one. Any other
  `ts` must be a number of seconds, or text holding a whole one; `true` and `false` are neither.
- Background agents need `key` and a `state` of `running`, `active`, `done`, `finished` or `cancelled`. A running
  one also needs `ts` in seconds, not in the future. A box's `ledger_path` may instead hold the admission-lane
  JSON document, which is not counted as bad agent rows.

A character that cannot be encoded, such as part of a file name that is not UTF-8, is shown as `?`.

## HARD contracts (never violated)
- **Never crash on a missing/malformed state file** — a source returns a safe default; the panel degrades to a muted cell. Degrade panel-by-panel, never die. A refresh reads configuration and state files only through `regular` in `fleet_tui/paths.py`, so a pipe or a device in the place of one counts as unreadable and is not waited for.
- **Sources are pure + headless** (no `textual`, unit-testable).
- **No model calls / no auto-actions in the monitor loop** — it's deterministic status reads only, never an LLM. Controls = the focus semaphore + thin runners over EXISTING gated scripts. It is not a 2nd orchestrator.
- **Old values say so** — the line above the panels has a timer of its own and says `STALE` when no read has come for 10s. One read runs at a time, so one that never returns stops the later ones until a restart.
- **Light + cached** — refresh ≥ 1s; every subprocess reader cached (`fleet-doctor` ≥ 30s, `/api/ps` 5s, network ~20s).

## Build loop + testing

Run the TUI suite as a non-root Linux user without `CAP_SYS_ADMIN` or
`CAP_SYS_RESOURCE`. Setup refuses root or either capability with the exact failure:
`Failed: TUI process isolation requires non-root without CAP_SYS_ADMIN/SYS_RESOURCE`.
This refusal preserves the kernel process boundary; do not bypass it to run the suite.

Features are built cheaply via the local lane: the orchestrator writes a tight spec + the pytest gate (orchestrator-authored, un-gameable), a local coder writes the pure `sources/`/`format.py` (via `aider-edit`), the deterministic pytest is the real gate, the orchestrator does the Textual wiring. See the shipped [local-lane-build-loop skill](../skills/local-lane-build-loop/SKILL.md) for the build recipe; provision its optional local tools separately. Run tests: `cd tui && .venv/bin/python -m pytest -q`. Launch: `./run.sh`.

## Backup & restore
Mirrored by the authors' backup job. **Restore:** clone this branch to your chosen checkout directory, then run the TUI from its `tui/` subdirectory.


## Point the TUI at your fleet

External inputs are **not configured** until you choose their paths. Each key resolves
from `FLEET_TUI_<KEY>` (uppercase), then `paths.json` in
`${XDG_CONFIG_HOME:-~/.config}/fleet_tui/`; an absent, blank or invalid value resolves
to `None`. Environment settings override JSON, including a blank setting that disables
an input. Malformed JSON fails closed. Restart the TUI after changing these settings.

Copy `tui/paths.example.json` to that config location and **EDIT** its values first:
the example is the authors' instance, not a portable default. For the authors only,
the one-time migration from the repository root is:

```bash
mkdir -p ~/.config/fleet_tui
if [ -e "$HOME/.config/fleet_tui/paths.json" ] || [ -L "$HOME/.config/fleet_tui/paths.json" ]; then
    echo "$HOME/.config/fleet_tui/paths.json exists; not overwriting" >&2
else
    cp tui/paths.example.json "$HOME/.config/fleet_tui/paths.json"
fi
```

Adopters using `XDG_CONFIG_HOME` should copy into its `fleet_tui` subdirectory instead.
Alternatively set individual keys, for example
`FLEET_TUI_CURATION_DIR=./my-fleet/curation`. Relative paths use the launch directory;
`~` expands to the current user's home. Legacy `FLEET_RESEARCH_DIR`,
`FLEET_HEALTH_FILE`, `FLEET_WATCHERS_LOCK` and `PASSBACK_PC_GLOB` settings must migrate
to the corresponding keys below.

| Key | Input |
| --- | --- |
| `curation_dir` | Curation ledger, triggers, alerts, focus lock, action queue, feedback ledger and notification script |
| `hermes_cron_dir` | `jobs.json` and the `output/` subdirectory |
| `hermes_state_db` | Read-only failure history database |
| `research_dir` | Research briefs and `viz_assets/reports/fleet_pairings_scorecard.html` |
| `comms_inbound_glob` | Peer passback file glob |
| `passback_docs_glob` | Document passback file glob |
| `gpu_forensics_log` | GPU stability log |
| `hive_alert` | Hive drift alert file |
| `reliability_file` | Reliability summary file |
| `external_ssd_temp` | External SSD temperature cache |
| `disk_path` | Filesystem to measure for free space |
| `screenshots_dir` | Screenshot output directory |

Unconfigured inputs return their source's safe default. Affected panels show muted
`not configured: <key>` cells; independently configured inputs keep rendering.
Controls requiring an absent path refuse with that message. A click on a playlist without `curation_dir` still writes the request;
only the message is not sent, and the notice says where to set the key. The application's own
state under `~/.fleet_tui/` and `~/.config/fleet_tui` is unchanged; OS interfaces such
as `/proc` and `/sys` still supply native system metrics.


## Roster configuration

The bridge `host_label` in `codex_link.json` defaults to `peer`. `FLEET_TUI_SERVICES` is a JSON list of service
unit names, for example `FLEET_TUI_SERVICES='["my-worker.service"]'`, probed with
`systemctl --user is-active`. **The default changed:** no service is probed until this
variable names one, and HEALTH says `none set up`. Earlier revisions probed two services
by default and showed them as DOWN on a machine that does not run them; to watch those again, name
them. `[]`, an empty string and a malformed value all mean no services.

The `critical:` row in HEALTH comes from `fleet-doctor --json`, a program that is not part of this repository. Without a
`fleet-doctor` on `PATH` the row says `not checked, fleet-doctor is not installed`, and the dot in the panel's title is gray
instead of green; nothing else needs it. One that is there but fails, takes too long, may not be run or gives no usable
answer is shown as `could not be read`, with a yellow dot. An answer is a JSON object with a list `capabilities`; each entry
has a `capability` (its name), a `kind` and `available` (`true` or `false`), and the row shows those of the kind `CRITICAL`.

The `bridges:` row in HEALTH follows the same rule: a bridge is probed and shown only once it is
set up, and with none set up there is no row.

| Segment | Set up by |
| --- | --- |
| `PC` | `FLEET_PC_IP` (the address to ping) or `FLEET_LINK_IP` (this machine's address on that link) |
| `telegram` | `hermes-gateway` listed in `FLEET_TUI_SERVICES` |
| `codex↔<host_label>` | a `codex_link.json` file; `"enabled": false` in it turns the bridge off |

A `codex_link.json` that is there but holds no readable JSON object, or a port that is no number, is not taken for a
setup: the row says `codex settings could not be read`, and nothing is probed. Whether the tunnel is up is read from
`ss -ltn`. If there is no `ss`, or it fails, takes too long or prints nothing, the row says `port could not be checked`. Whether the
app-server answers is asked with `curl`. If there is no `curl`, or it prints no status, the row says `app-server could not be
checked`; `down` means that `curl` asked and got no answer, or one that is not 200.

The two `PC` addresses are independent. The PC is pinged only when `FLEET_PC_IP` is set, and this
machine's interfaces are searched only when `FLEET_LINK_IP` is set. The row says `not set` for the half
without an address, for example `PC not set (link up)` or `PC up (link not set)`.

`FLEET_TUI_CLOUD_MARKERS` is a comma-separated
classification roster: unset, it selects the authors' defaults, and an empty string
disables the classifications. Cloud process names and display
aliases are labelled authors' instance constants. Unknown profiles keep their
observed name, and absent model/profile data displays only the provider label.
Restart after changing the cloud roster. Headless gates cover neutral bridge
labels, configured services, classification overrides and unknown profiles.


## Browser serving contract

The shipped `tui/serve.sh` wrapper has no authentication and binds `127.0.0.1`
(loopback only) by default. Install the TUI dependencies before running it. Set
`FLEET_TUI_SERVE_HOST=0.0.0.0` explicitly to bind all interfaces, and configure a
host firewall to admit only trusted clients. Add authenticated access before
allowing untrusted clients; this package does not install or verify those controls.
