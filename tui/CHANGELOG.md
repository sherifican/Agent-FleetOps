## Unreleased

- `fleet tail` prints the last lines of a dispatch's output, or of its log if there is no output. Before, it never printed a line of either.
  Its JSON has `running`, `outcome`, `rc` and one list, `tail`, in the place of `out_tail` and `log_tail`. A dispatch without output shows `(no output yet)`.
  One that does not exist, or whose output cannot be read, is an error.
- If the output of a dispatch cannot be read, the output window and `fleet postmortem` still show the brief and the status, and name the reason.
- RECEIPTS and DOWNLOADS say so if a file is there and could not be read: `desk: receipts file could not be read`, `1 download file could not be
  read`. Before, such a file looked like one that has no rows. A missing file is no fault and is not named.
- The bottom border of a scrolled panel says how many lines are above and below also in a narrow panel: `3 above · 9 below` if
  `more lines: 3 above · 9 below` does not fit, and `↑3 ↓9` if that does not either. Before, the text was cut under 37 columns or so, the lines below first.
- HEALTH, `fleet status` and `fleet context` say `ollama did not answer: its loaded models are not known` if so, as MODELS does. Before, HEALTH
  said `loaded: none`, `fleet status` listed nothing and `fleet context` said `None`, as for an ollama that has none loaded. A sidecar is still
  listed, with that line under it. If ollama answered only with rows that name no model, HEALTH and `fleet context` say how many could not be used
  and no longer `loaded: none` or `None` above that. The JSON of both commands is as before: a sidecar stays in `loaded_models`, and a list without
  a model of ollama stands for an ollama that has none loaded and for one that did not answer.
- `fleet summarize` writes no summary if the model gave none, or if ollama says that its answer was cut at the token limit. It names the reason, and
  an earlier summary stays. Before, it wrote an empty file, a cut one, or the JSON of an answer that holds no summary. If the model did not say whether you or a reply are needed,
  `needs_owner` and `needs_feedback` are `null` (not known). Before, `needs_owner` was `false`.
- `fleet digest` prints and sends the plain facts if ollama says that the model's digest was cut at the token limit. Before, the cut one was used,
  and the lines after the cut were missing without a word. Under a digest from the model, one line names what the program itself counted, such as
  `counted by the program: 2 alerts pending, 1 services down`, because a model can leave one out. If nothing of the kind is open, there is no such line.
- "Revise (Kimi)" in the dispatch box leaves your brief as it is if Kimi ends with an error. Before, the part of the answer that had come out took
  its place.
- `true` and `false` are no longer taken for the numbers 1 and 0. A download row with such a `ts` is left out and counted, as one with a text
  there; a job whose `minutes` are `true` is shown as `every Truem` and not as `every 1m`; a rating with such a `speed_s` keeps its vote and
  adds nothing to the average speed.
- The help window (`?`) names only what the monitor has. Before, it listed four tabs where there is one, and keys of an Ops tab (`F`, `/`, `j`/`k`, `Enter`)
  that do nothing. It now also says that `Ctrl+Q` asks first, that a click on POSTURE opens the pending items and one on a playlist asks for
  its check, that `Shift+Tab` goes back a panel and `?` closes the window again, and gives the address `./serve.sh` listens on unless
  `FLEET_TUI_SERVE_HOST` or `FLEET_TUI_SERVE_PORT` is set.
- MODELS says `ollama did not answer: its models are not known` if so, or only of the loaded ones or those on disk. Before, it said `(no models)`.
  Nor does it say that any more above a line that a row of ollama could not be used.
- HEALTH, `fleet status` and `fleet context` leave out a row of ollama's loaded models without a usable name and say how many there are. Before,
  they listed it as `?` or `[]`, and a row that is no object stopped all three.
- A row of ollama's models on disk without a usable name is left out and counted. Before, a name that is a list stopped the refresh and `u`, and
  a row that is no object took all models on disk with it.
- A model whose `size_vram` is no amount, such as a text, `may run on the CPU`. Before, the panel said that it runs there.
- A variable such as `FLEET_TUI_STALE_SECS` that stops the start of `python -m fleet_tui` is no longer printed in a form that a CI log reads as a command.
- The JSON of `fleet status` and `fleet context` has one more key, `gpu_unread`: `true` if the list `gpu` is perhaps not complete, or a number in it not
  sure. Before, `"gpu": []` stood for a machine without a card and for cards that could not be read.
- If `nvidia-smi` gives two cards the same number, or a card none, HEALTH, `fleet status`, `fleet context` and the window of the alerts say so, and the header
  says `gpu numbers not sure` in the place of `✓clear`. Before, the second card got the next free number without a word. All cards are still shown
  and raise their alerts.
- `u` no longer unloads a model if a card is missing in the list of loads. Before, a list with only card 1 at 0% counted as idle, while
  card 0 may have been at work. The same holds for a number that is there twice or cannot be read, and for a load with ten digits or more. A load of 20% or
  more counts as before, now also beside a line that is no number at all.
- A panel with more lines than fit can be scrolled: with the wheel, or with `↑`, `↓`, `PgUp`, `PgDn`, `Home` and `End` once `Tab` has given it the
  focus, which a thick border shows. It has a bar, and its bottom border counts the lines above and below. Before, these lines could not be
  reached at all; at 80x24 that was all but one line of JOBS and MODELS. A panel that fits looks as before. A click takes the row that is
  on the screen, and a click on the bottom border no longer takes the hidden row under it.
- Every panel has at least one line. At 80x24 RESEARCH PLAYLISTS had none; it has one now, and HEALTH has one instead of two. With fewer than
  24 lines the whole page scrolls. Before, the last panels lost their text or were cut off. The embedded terminal is scrolled into sight
  when it is opened; at 80x24 most of it was below the screen.
- A card that `nvidia-smi` could not read no longer takes the other cards with it. With `[N/A]` in the place of one value of one card,
  as after it fell off the bus, HEALTH, `fleet status`, `fleet context` and the heat alerts had no card at all, and said nothing of it.
  Now every card that was read is shown and raises its alert. One that was not is `could not be read`, a single value is `?`, and
  `null` in the JSON answers, where the keys are as before.
- A card keeps its number if the one before it could not be read: `nvidia-smi` is asked for the number too. Before, a row that was too
  short, or an error message in the place of a row, gave the next card a wrong number, also in its heat alert. An error message below
  the rows is the card whose number is missing among them, and not one more.
- While the temperature of a card is not known, or `nvidia-smi` is there and fails, the header says so in the place of `✓clear`, for example
  `gpu0 temp not read`, the dot of HEALTH is yellow unless an alert makes it red, and the window of the alerts does not say `all clear`.
  Without an `nvidia-smi` nothing changes. `fleet preflight` warns if no card is known to have room and the memory of one could not be read.
- A model of a relay file with `"busy": null` and no `state` is shown as `not known (relay file)`. Before, it was shown as `idle`.
- A model that ollama runs on the CPU, all or in part, is no longer `idle` because the GPU is, and `u` no longer stops it at work: the
  MODELS panel marks it with `?` and says `runs on the CPU` or `runs partly on the CPU`. A model that is partly on a card is still at
  work if the load is 20% or more; one with nothing there is `?` then too. A model that is wholly on a card is shown as before. One for
  which ollama gives no `size_vram` is `?` as well and `may run on the CPU`, so `u` leaves it loaded.
- The command `fleet` no longer prints an argument, a path, a name or a line of an output in a form that a CI log reads as a command:
  `##[` is printed as `##\x5b`, in JSON as `##\u005b`, and `::` at the start of a line as `\x3a:`. Other text is printed as before.
  That holds for a traceback too, also if the value of a variable such as `FLEET_TUI_STALE_SECS`, or `FLEET_TUI_SERVE_PORT` of the web server, stops the start.
- `fleet status`, `fleet context` and `fleet digest` say how many entries of `jobs.json` could not be used, as the monitor does. Their
  JSON has the number as `jobs_rows_unused`, only if there are any.
- `u` says that ollama did not answer, if so. Before, it said `No idle models to unload.`, also if `ollama stop` could not be started; it
  now names the models for which it could not. On success it says ``Sent `ollama stop` for idle models`` and no longer `Unloaded`, as it
  does not wait for the outcome.
- A row of ollama's loaded models without a usable name is left out of MODELS, and `u` and the panel say how many there are. Before, `u` sent
  `ollama stop ?` for one without a name, and a name that is a list stopped the refresh.
- The memory of a sidecar that could not be read is `?GB` in the panels, `memory could not be read` in the text of `fleet status` and
  `fleet context`, and `null` in their JSON. Before, it was 0. A sidecar that `nvidia-smi` lists on no card still has 0.
- The key `u` no longer unloads an ollama model whose GPU load is not known: `nvidia-smi` is missing, fails, or gives no load for one
  of the cards while no other has 20% or more. The model stays loaded, the message says `1 left loaded: could not be checked for GPU
  load (nvidia-smi)`, and the MODELS panel marks the model with `?`. Before, such a load counted as 0, so a model at work was shown as
  `idle` and unloaded. On a machine without an NVIDIA card `u` therefore unloads no ollama model any more; `ollama stop <model>` does.
  The header does not change.
- In the answers of `fleet status --json` and `fleet context --json`, the `util` of a card is `null` if `nvidia-smi` gave no load
  for it; without `--json` they say `load could not be checked`. Before, it was 0.
- `u` leaves an idle llama-server sidecar loaded and says that ollama does not run it. Before, it sent `ollama stop` with the name of
  the sidecar, which ollama does not know, and said that the sidecar had been unloaded.
- The rows under the name of a box in the MODELS panel say `busy` for a model or a sidecar that is at work. Before, they said `idle`,
  unless a relay file had a `state` of `busy`. A row of such a file with `"busy": true` and no `state` is `busy` too, and has its rate.
- With an entry in `jobs.json` that could not be used, the header says, for example, `jobs.json: 1 row not used` in the place of
  `✓clear`, the dot of HEALTH is yellow unless an alert makes it red, and the window of the alerts names the file and
  the number of such entries and does not say `all clear`.
- A click on a playlist without a `curation_dir` says that the check is requested and no message was sent, and where to set the key.
  Before, it only said `not configured: curation_dir`, although the request had been written.
- The `codex` bridge says `port could not be checked (ss -ltn)` if there is no `ss`, or if it fails, takes too long or prints
  nothing. Before, it said `off`, as for a tunnel that is down.
- It says `app-server could not be checked (curl)` if the port is listening and there is no `curl`, or if it hangs or
  prints no status. Before, it said `down`, as for an app-server that does not answer.
- A llama-server sidecar has a `?` in the MODELS panel, which says `could not be checked`, if `ss` gave no answer about its
  connections: there is no `ss`, it takes too long, or it lists none and ends with an error. A connection that is listed counts as
  work, also if `ss` ended with an error. Before, a sidecar without an answer was shown as loaded and `idle`, also while it was at
  work. `u` leaves it loaded and says so. The `--json` answers do not say whether a model is at work, so they are as before.
- The POSTURE panel says `upstream: no log` for an upstream log that is missing, empty or without a check in it. Before, it
  said `upstream: all current`, in green.
- It says `upstream: 1 row could not be used` for a row of the last check that it cannot parse, and `upstream: the last check
  could not be read` if there are lines in that check and none of them is a row it can parse. Before, such rows were passed
  over, and it said `upstream: all current` if no other row was behind. Notes below the rows are still no rows.
- It says `upstream: 1 row could not be checked` for a row that has an error text such as `ERR:HTTP Error 429` or `error: timeout`
  in the place of a version, or `ERR` as its status, also beside the number behind if the row is behind as well. The same holds for
  a row that has nothing in the place of a version and is not behind. Before, all of them counted as current if they were not behind.
- A `jobs.json`, `boxes.json` or `research_playlists.json` that is there and could not be read, or whose jobs, boxes or
  playlists are no list, is named in its panel. This includes an empty file. Before, the panel said `(no jobs)` or that no
  playlists are configured, or showed one box as if no other was configured. The titles of the JOBS and RESEARCH PLAYLISTS
  panels, the digest, `fleet status`, `fleet context` and the window of the job outputs say it as well. The box that is shown without a readable `boxes.json` is still this machine, as its models do not come from that file.
  Nothing changes without the files.
- An entry of `boxes.json` without a name or a `kind` of `local` or `remote`, and one of `research_playlists.json` without a
  name, is counted in its panel, for example `boxes.json: 1 row could not be used`. Before, it was left out without a word. A
  playlist whose name is `null` has none; it was shown as `None`.
- An entry of `jobs.json` that is no object is counted under the rows of the JOBS panel, for example `jobs.json: 1 row could not
  be used`. Before, it was left out without a word, and the panel said `(no jobs)` if nothing else was there.
- A `research_playlists_state.json` that is there and could not be read, or that holds no object, is named in the RESEARCH
  PLAYLISTS panel, whose rows then say `last check not known`. Before, they said `never checked`, and the next request replaced
  the file with one that held only its own playlist. The file now stays as it is; a request is still written, but its time
  is not recorded until the file is repaired or removed. A pipe in its place no longer holds the monitor on such a request.
- A `last_checked` in that file that is `null` or no time is shown as `last check not known`; before, as `checked recently`. So is
  the entry of a playlist that is no object; before, as `never checked`. Without an entry, or without `last_checked` in it, the
  panel still says `never checked`.
- A click on a playlist says `Check not requested` if the request could not be written, and sends no message. Before, it said
  `Requested check` and sent the message all the same. A request no longer cuts off a
  `research_playlists_state.json` that is nested very deeply.
- With a `jobs.json` that is there and could not be read, no failed job raises an alert, so the header says `jobs.json not
  read` in the place of `✓clear`, the dot of HEALTH is yellow unless an alert makes it red, and the window of the alerts names
  the file and does not say `all clear`. The answers of `fleet status --json` and `fleet context --json`, and the `counts` of
  `fleet digest --json`, have a new key `jobs_file_unread`, `true` in this case and otherwise `false`. The keys that count jobs
  are as before.
- In JOBS and RESEARCH PLAYLISTS a click opens the row it is on, also under a `not configured` note. Before, a click on the first
  row took the second, and one on the note the first. A click on the note now does what one below the rows does.
- The same holds under a row that is wrapped over several lines. Before, a click on its second line took the next row, and every
  row below was off by as many lines.
- An unreadable `boxes.json` is also named in the title of MODELS, which is all that a collapsed panel shows, and it and an
  unreadable `research_playlists.json` in `fleet status`, `fleet context` and the digest. The `--json` answers of the first two
  hold neither boxes nor playlists and do not name these files.
- A playlist file, or the file of its last checks, that is nested too deeply no longer stops the refresh.
- A target in `dispatch_targets.json` with `"prefix": null` has no prefix. Before, pressing its button ended the monitor. An
  entry whose `prefix` is anything else than text is left out and named, like one without a `cmd`.
- The theme file is written when the theme changes, and again with the next refresh if that failed. Before, it was written at
  the start and with every refresh, once a second, so two monitors also overwrote the theme of each other; now
  only such a second try can still do that. A start without a
  change leaves the file as it is, or absent.
- A pipe in the place of the theme file, or a link to one, no longer holds the start or a refresh of the monitor. It is left as
  it is, and the theme is not saved. A link to a file is still followed.
- Names, titles, briefs, log lines and other text from files and services are now printed as they are in every panel, modal and
  notification. Before, a job named `[B]` was shown without its name, and one named `[/x]` stopped the panels from being updated.
- The dispatch window opens with any preset name. Before, a name with a blank, a bracket, a dot or an accent stopped it.
- One unusable number in `boxes.json`, in a relay file or in an answer of the model server counts as missing and no longer
  takes the other boxes, models, rates or lanes with it.
- `FLEET_LINK_IP` is compared with whole addresses: `192.0.2.2` no longer matches `192.0.2.20`.
- `health_path` is no longer in the example `boxes.json`. It is still accepted, but nothing reads it.
- A state file that holds a list, or a number with thousands of digits, counts as unreadable and no longer stops the
  monitor: the focus lock, the alert and trigger files, dispatch, rating, event and research request records, and
  `presets.json`, which is left as it is.
- **Default changed:** no service is probed unless `FLEET_TUI_SERVICES` names one. The old default
  listed two services (`hermes-gateway`, `openrgb-server`) that most machines do not run, so a fresh
  monitor showed them DOWN. HEALTH, `fleet status`, the context dump and the digest now say
  `none set up` and name the variable. To keep the old rows, set
  `FLEET_TUI_SERVICES='["hermes-gateway", "openrgb-server"]'`.
- `fleet preflight` warns about `hermes-gateway` only when that variable lists it; an unprobed service
  is not reported as down.
- ✓ ack on a dependency, curation, backup or supply-chain flag replaces the file in one step. If that fails, for
  example because the disk is full, the file and the inbox item stay as they were; before,
  a cut file was left. A newer alert that is written meanwhile is kept, and ack clears nothing then; only one written in
  the moment between the last comparison and the replace is lost. Owner, group and mode stay as they were, and if the
  system refuses that, ack clears nothing: a file of another user can no longer be acknowledged. ACLs are not kept.
  The folder of the flag must be writable too, as the new file is made there; before, a writable file was enough.
- ✓ ack on an automation, GitHub or hive alert clears nothing if the file changed while the ack was at work; before, the
  new line was cleared unseen. A line written after the window was opened and before the button is pressed is still cleared.
- When ✓ ack leaves an alert as it is, the window says `not cleared` and why: the file cannot be read or written, its folder
  is not writable, its owner cannot be kept, or the alert changed meanwhile. Before, it said `nothing to clear`, which now
  only stands for a file without an alert.
- **Default changed:** the `bridges:` row probes and shows only bridges that are set up: `PC` with
  `FLEET_PC_IP` or `FLEET_LINK_IP`, `telegram` with `hermes-gateway` in `FLEET_TUI_SERVICES`, `codex`
  with a `codex_link.json` file. Before, a fresh monitor called the first two down and pinged a
  documentation address to find out. With none set up there is no row. With only one of the two `PC`
  addresses set, only that half is probed, and the row says `not set` for the other.
- The POSTURE title also shows its `attn` mark when a backup or supply flag file is there and could not be read.
- The POSTURE panel shows a pending supply-chain alert without a scan log too; before, it said only `no scan log`.
- A backup, supply-chain or upstream log that is there and cannot be read, or that is no UTF-8 text, is named in POSTURE
  as such; before, it looked like none, or like `upstream: all current`. The curation window says the same of the pass log
  and the trigger file.
- HEALTH says `Xid: could not be read` for a GPU log that is there and cannot be read, or that lies in a folder that may not
  be searched; before, it said `none`. A byte that is no UTF-8 does not make the GPU log unreadable. A line that names its
  error before `KERR` is shown with both, cut in between if it is long; before, only what follows `KERR` was shown.
- A pipe or a device in the place of any file that a refresh reads no longer holds the refresh: the logs, `jobs.json`, the
  dispatch files, `boxes.json` and its relay files, `paths.json` and the others count as files that cannot be read. An
  output of a dispatch that cannot be read costs its row only the last lines; before, it cut the list off there.
- The MODELS panel says `1 background-agent file could not be read` for a `ledger_path` that is there and cannot be read;
  before, it looked like one without agents.
- The text filter of the operations list looks at each row as it is drawn: a job that became late since the last read is
  found by `overdue`.
- The digest counts overdue jobs, and those whose state could not be read, in its line about jobs. It does not count
  paused ones.
- The digest says `services: could not be read` when the health snapshot fails, instead of `all up`.
- The POSTURE panel says `backup flag could not be read` or `supply flag could not be read` for a damaged flag file.
  Before, it showed no pending alert.
- One unusable line in the automation alerts, or one unusable entry in `jobs.json`, costs only itself: before, a line
  without `job` stopped the panels, and a number of more than 4,300 digits emptied the JOBS panel. The inbox detail
  counts the lines it could not read and quotes the first five, because ✓ ack clears them with the rest.
- A scheduled job whose next run is more than fifteen minutes past is marked `overdue` in the JOBS panel and the ops list;
  before, it stayed OK. The mark stands beside a status such as `failed` or `cancelled`. A paused job, one without a
  schedule or a next run, and a crontab line are never overdue; a schedule the monitor cannot read does not count as none.
- A paused job says `paused`, and its windows show its next run only as the recorded time. One whose `enabled` is neither
  `true` nor `false` says `state could not be read`; before, a quoted `"false"` counted as enabled.
- A time more than a minute in the future is `not measured`: before, a dispatch from such a file was 0 seconds old, and a
  playlist was `checked just now`. A dispatch that ended up to 60 seconds before it began counts as 0 seconds; one
  that ended earlier than that is not measured. The dispatch window says `time not measured` for them. After the clock
  is set back by more than a minute, times from before say so too until it has caught up, and a late job is marked only
  then; the age of the last read does not depend on the clock.
- A `codex_link.json` that cannot be read, or whose port is no number, is reported in the `bridges:` row as
  `codex settings could not be read`, and nothing is probed. Before, the default port was probed, even if the file
  said `"enabled": false`. This includes an empty file; write `{}` for the defaults.
- A group in `dispatch_targets.json` that is no object costs only itself, and the dispatch window, its legend and
  `fleet targets` name it. Before, it stopped all three, and `fleet preflight` let every target pass. The same holds for
  a group whose `targets` are no list or whose `name` is a list or an object, and for a single entry that is no object
  or whose `id` or `cmd` is missing, empty or no text: the other entries of its group stay. Before, an entry without
  `id` stopped `fleet targets`, and the button of one without `cmd` ended the monitor. An entry with a `cmd` and no `id`
  had a button named `?` that worked; it needs an `id` now.
- A quoted boolean is no longer taken for true. A tool call whose `success` is neither `true` nor `false` is listed in the
  failures window as `outcome unknown`; before, `"false"` counted as a success and `null` as a failure. A critical
  capability whose `available` is neither is shown as `unknown`. A `codex_link.json` whose `enabled` is neither counts as
  settings that could not be read, and nothing is probed; before, `"enabled": "false"` was probed.
- `▶ hand off` works again when the action queue holds a line that is no JSON object. Such a line stays where it is,
  unchanged; before, it stopped every later hand-off or was dropped. The queue is replaced in one step, so an interrupted
  write no longer loses it.
- A damaged alert no longer looks like no alert. An automation alert file without one usable line gives an inbox item that
  counts and quotes its lines. A backup, supply-chain, dependency, curation or Telegram flag file that holds no readable
  JSON object, and any alert file that may not be opened (the GitHub, hive, rejects and HF ones too), gives an item that
  names the file and the reason; so does a pipe or a device in the place of an alert file (a link to `/dev/null` too), and
  neither the inbox nor ack waits for it; ✓ ack leaves such a file as it is. Missing and empty files stay silent. Quotes
  leave out the spaces around a line.
- The status of a scheduled job is read the same way by the alert, the digest, the JOBS panel and the ops list. `error`,
  `failed`, `delivery_failed` and `blocked_config` are failures, in upper or lower case; before, only `fail` was, so a
  job that ended in `error` raised no alert and had no mark. `delivery_queued` and `cancelled` have marks of their own
  (`»`, `×`), a status the monitor does not know is shown as `??` with its word
  (also `false`, `0` or `true`), and a job without a recorded status stays blank.
- The `dev` extra now brings PyYAML, which the guard tests import.
- One refresh runs at a time. Before, a slow one got a second one beside it every second, and could put its older data
  over the newer. A read that never returns therefore stops all later ones, until a restart; the line above the panels then
  says `STALE`. A panel whose data cannot be drawn says so and names the reason, and the others are updated; before, it
  and every panel below it kept the old text without a word.
- The port of the `codex` bridge is compared whole: port 80 is no longer found in 8080.
- The stated Textual minimum is now 8.2.8, the only version this TUI has been tested with; it was 0.60.
- The passback list marks a file as new when its content has changed since it was last seen, whatever its time says.
  Before, a file replaced by one of the same or an older time was never marked, and one that was only touched was. The
  first start after the update shows the same marks as before; opening the list once records the contents.
  Only a regular file is read: a link to a device, or a pipe, is listed by its name and cannot hold the monitor up.
  A file is read in full only when it is new to the running monitor or was written since the last refresh.
  **Going back** to an earlier version: remove `~/.fleet_tui/passback_seen.json` first. An earlier version expects times
  there and shows an empty passback list when it finds the new entries. Without the file it shows every passback as new
  once, and opening the list marks them as seen. An update later keeps those marks.
- The dispatch list shows how a job ended: `done`, `FAILED` with the exit code, `PARTIAL`, or `unknown`.
  Before, a finished job was `done` whatever its exit code was. A job from before this change has no
  recorded code and shows `unknown (no exit status recorded)`. New jobs also write a `.rc` file.
- The monitor also reads the receipts that a wrapper made from `templates/dispatch-wrapper.sh.template` writes.
  The wrapper writes one `<output>.receipt.json` for each run; append each one as a single line to the file that
  the box's `receipts_path` names. `tui/README.md` has the command and the fields.
- The MODELS panel counts the receipt, download and agent rows it could not use. A receipt with a
  negative or fractional size, or with `true` as its exit code, is one of them; before, it was shown
  with a changed value. One undecodable byte no longer empties a whole file.
- `fleet summarize` says how much it read of an output with text beyond the first 16,000 characters, which are all the model gets: in the
  first line of the summary, and as `chars_read` and `chars_total` in the `.actions.json` file and the `--json` result.
  Its status is then `partial` or `blocked`, never `ok`; `needs_owner` and `needs_feedback` are `true` or `null` (not
  known), and the suggested next step is to read the rest. Before, such a summary looked complete. The command prints how
  much was read, too. A long output of few words is still skipped as short; the answer says that none of its characters
  were read, with `chars_read` 0.
- A line above the panels gives the time of the last good read. When none has come for ten seconds, which is ten refreshes,
  it says `STALE` and how old the values are; before, the panels kept them without a word. A refresh that fails is named
  there with its reason and no longer ends the monitor.
- `~` in the paths of `boxes.json` stands for the home directory.
- HEALTH says `critical: could not be read (fleet-doctor --json)` when that program may not be run, takes too long, prints no
  JSON or no list of capabilities, or lists one without a name or a `kind`. Its exit status is not looked at. The dot in the title is
  yellow then, and while the state of a critical capability is unknown, unless an alert makes it red.
  Without a `fleet-doctor` on `PATH` it says `critical: not checked, fleet-doctor is not installed`, and the dot is gray.
  Before, there was no line at all, as after an answer without a critical capability, and an answer that was a list
  stopped the monitor.
- A lane, download, model or receipt name that comes from outside keeps its brackets and backslashes, and a line
  break in it no longer starts a new row.

## v4.0 — 2026-08-22 — Generalized multi-box fleet monitor

- Added `boxes.json` configuration with a zero-config single `local` default, relay paths, and per-device badge/color/power-cap labels. The shipped example contains dGPU, iGPU, and eGPU labels without assuming any particular hardware.
- Added pure, safe-default readers and renderers for per-box receipt grids, relay model rows, sidecar states, serving-only throughput, background-agent ledgers, downloads, and admission-lane unions.
- Receipt rows reserve the model cell before truncating a filename, preserve a right-flush size/date tail, use KB/MB bands, and escape untrusted receipt paths once. `_pad_markup` now preserves markup at exact visible width.
- All box identity and device metadata now comes from configuration or recorded ledger fields; no deployment identity is encoded in the TUI.

## v3.45 — 2026-08-08 — HEALTH panel gains RAM + swap (the swap half is the point)

- [feat] `sources/health.py`: new `read_meminfo()` parsing `/proc/meminfo` (4s cache, file read, no
  subprocess) + six new `HealthSnapshot` fields — `ram_used_gb/ram_total_gb/ram_pct` and
  `swap_used_gb/swap_total_gb/swap_pct`. Rendered under `disk:` as
  `ram: 9.2/30.3GB (30%)` / `swap: 6.8/8.0GB (85%)`.
- [feat] **Swap thresholds are deliberately TIGHTER than RAM's** — swap red at 75%/yellow at 50%,
  RAM red at 90%/yellow at 75%. Reason, recorded so nobody "tidies" them into agreement: the box
  OOM-killed an application on 2026-08-08 while RAM sat at ~24% and swap at ~86%. **A RAM-only
  readout would have shown green through the entire incident.** `test_incident_state_is_not_all_green`
  replays those exact numbers and fails if the panel renders all-green.
- [fix] Used RAM is `MemTotal - MemAvailable`, never `MemTotal - MemFree`. This box routinely holds
  ~19GB of page cache the kernel returns on demand; a MemFree-based figure would have read ~93% while
  21GB was genuinely available, training the owner to ignore the row.
- [infra] NO RAM temperature field, by design. This machine has no DIMM sensor — hwmon exposes only
  `k10temp`, `nvme` and two NICs, and the `jc42` SPD driver is absent. The owner asked for one; the
  honest answer is the hardware cannot provide it, and a CPU-derived stand-in would be acted on as
  real. `test_no_fabricated_ram_temperature` asserts the field stays absent.
- [infra] `tests/test_ram_monitor.py` — 15 orchestrator-authored tests, hermetic (fixture text, never the
  live `/proc/meminfo`).
- [fix] Local lane truncated `widgets/format.py` from 683 to 428 lines while adding the rows, silently
  dropping 11 functions (`format_models`, `format_cloud_legs`, the whole ops family). Caught by the
  full-suite gate, restored from git, rows re-applied by hand. Its `health.py`/`models.py` work was
  correct and kept.

## v3.44 — 2026-08-08 — MODELS panel names WHICH codex variant is running (Sol / Terra / Luna)

- [feat] `sources/cloud_legs.py`: new `read_codex_procs()` / `build_codex_rows()` / `codex_status()`,
  mirroring the kimi variant reader. The ☁ CLOUD section now shows **"codex Sol"**, **"codex Terra"**,
  **"codex Luna"** with **"fleet dispatch"** vs **"interactive session"**, replacing the flat
  `codex (session)` row. Owner-reported: the fleet runs codex under several profiles and the panel
  could not tell them apart, so moving the gh-watch cron off Sol/xhigh onto Terra/high was invisible.
  The variant IS the task type — Sol at xhigh is the most expensive configuration on the box.
- [feat] Reasoning effort is surfaced when the wrapper sets it (`codex Sol · fleet dispatch · xhigh`),
  which is what distinguishes `codex-research` (`-p terra` PLUS an xhigh override) from `codex-terra`.
- [fix] HONESTY RULE, gated by test: effort is shown ONLY when `-c model_reasoning_effort=` is literally
  on the argv. Profile-based wrappers leave effort in a toml this reader never opens, so it prints NO
  effort rather than guessing "terra means high" — the toml can be edited, and a row that invents an
  unobserved value is worse than one that stays quiet. Likewise `-p terra` is reported as a PROFILE and
  never upgraded to the claim "the model is gpt-5.6-terra".
- [fix] `-p` means PROFILE in codex, not print. The kimi and claude readers in this same module treat
  `-p` as print mode; copying that here would consume the profile value as a flag, losing the variant
  and mislabelling the row. Mode comes from an exact `exec` token instead.
- [fix] Invocation match mirrors the kimi rule — `basename(argv[0]) == "codex"` or a later token
  containing `/` whose basename is `codex` — so `grep -r codex .` is not counted as a codex process.
- [infra] `tests/test_codex_model_variant.py` (20 tests, orchestrator-authored). Every cmdline fixture was
  read from /proc on 2026-08-08, not invented. Mutation-proven: inventing an effort, ignoring `-p`, and
  substring-matching the program name each turn the suite red on the specific test written for them.
- [fix] Hermeticity: `test_app.py::test_gather_data` and `test_kimi_variant_wiring.py` now stub
  `codex_status` too. The new reader opened a seam they did not patch, so they had begun reading the
  LIVE process table — passing or failing on whatever happened to be running on the box.

## v3.43 — 2026-07-28 — MODELS panel names WHICH Kimi is running (K3 vs K2.7 Code)

- [feat] `sources/cloud_legs.py`: new `read_kimi_procs()` / `build_kimi_rows()` / `kimi_status()` +
  `_iter_proc_cmdlines()` seam. The MODELS panel now shows **"kimi K3"** or **"kimi K2.7 Code"** with
  activity **"fleet dispatch"** vs **"interactive session"**, replacing the flat `kimi (session)` row.
  K3 is selected only by an explicit `-m k3`, so the generic row hid whether the K3 trial was actually
  exercising K3 — it wasn't (see the wrapper fix below).
- [fix] Detection reads the INVOCATION argv, not the matched pid's. Measured live: `pgrep -x kimi-code`
  matches a process whose entire argv is `kimi-code` — the `-m`/`-p` flags live on the launching wrapper
  (`timeout 600 …/kimi -m k3 -p …`, comm=`timeout`). Reading the matched pid's cmdline finds no flags and
  would report every run as default-model/interactive, i.e. the exact bug this closes.
- [fix] Invocation match is `basename(argv[0]) in (kimi, kimi-code)` OR a later token containing `/` whose
  basename is `kimi`. A bare `kimi` token that is not argv[0] is an ARGUMENT — `grep -r kimi ~`
  must not register as a running leg. Mode uses exact token equality (`-p`/`--print`), never substring:
  `--json-path` contains `-p`.
- [infra] `cloud_snapshot()` substitutes the model-specific rows for the generic kimi row, degrading to the
  old row if detection returns nothing or raises — the panel must never die.
- [infra] Gates: `tests/test_kimi_model_variant.py` (16) + `tests/test_kimi_variant_wiring.py` (6). Suite 346 green.

## v3.40 — 2026-07-14 — HEALTH `loaded:` counts sidecars

## v3.42 — 2026-07-16
- MODELS panel now shows **Bonsai-Ternary-27B** as a loaded sidecar (:8100) with VRAM + in-flight, whenever `bonsai-serve` is running (on-demand). One-line SIDECARS addition; inherits the existing sidecar VRAM/busy detection.
- **[fix]** HEALTH's `loaded:` line now includes llama-server **sidecars** (gemma4-vision `:8336`, GLM `:8090`), matching the MODELS panel. Previously it read only ollama `/api/ps`, so it showed `loaded: none` while a resident sidecar was holding VRAM (the owner saw gemma4 loaded in MODELS + ~0.3 GB on the GPU, but HEALTH said nothing loaded). `build_snapshot` gained a `sidecars=` param (backward-compatible default); `snapshot()` passes `modelstate.read_sidecars()`. New test asserts a sidecar is counted in `loaded`. (Context: gemma4-vision runs `--sleep-idle-seconds 600`, so it's usually asleep at ~0.3 GB residual, reloading on demand — not pinned.)

## v3.39 — 2026-07-14 — Sidecar in-flight accuracy fix
- **[fix]** A llama-server **sidecar** (gemma4-vision `:8336`, GLM `:8090`) no longer shows **IN-FLIGHT** from *global* GPU busyness. Previously every loaded sidecar was marked `busy = gpu_busy` (any GPU >20% util), so an idle resident sidecar looked "in-flight" whenever *anything else* used the cards — the owner spotted gemma4-vision falsely in-flight while another workload's eval was using the GPUs. Now `_sidecar_busy(port)` checks for an **ESTABLISHED TCP connection on the sidecar's own port** (a client mid-request) — the honest per-sidecar signal — cached ~2s, safe-False on error. Ollama-model in-flight detection (real `/api/ps` + gpu_busy) is unchanged. New tests: idle sidecar stays not-busy under `gpu_busy=True`; a sidecar with a live request shows busy even when the GPU is idle.

## v3.38 — 2026-07-13 — Codex-PC-Link disabled (owner-parked)
- **[change]** The **Codex-PC-Link** bridge (v3.37) is **disabled** by owner request — codex remote only works desktop-client↔desktop-client, so the SSH-tunnel link isn't usable for now. Added an `enabled` flag to `~/.fleet_tui/codex_link.json` (now `false`); when disabled, `codex_link.read_status()` returns `state:"disabled"` and **short-circuits with zero ss/curl probing**, and the `bridges:` line **omits the codex segment entirely** (not shown as a dead "off"). Flip `enabled:true` to restore it later. New tests: `test_disabled_short_circuits` (no probing when disabled) + `format` bridges omit-when-disabled/show-when-up. Test suite made hermetic via an autouse enabled-config fixture (older codex_link tests no longer read the real config).

## v3.37 — 2026-07-13 — Codex-PC-Link bridge status
- **[feature]** The **HEALTH** panel's `bridges:` line now shows the **Codex-PC-Link** status alongside PC + Telegram: `codex↔WinPC ●up/○down/—off`. It reflects Fleet's SSH tunnel to the Windows box's codex app-server — **up** = the forwarded port is listening AND the app-server `/readyz` returns 200; **down** = tunnel up but app-server not ready; **off** = tunnel down. Pure read-only status (never opens/closes the tunnel). Source `sources/codex_link.py` (headless, subprocess-cached ~12s per the refresh-loop rule); config `~/.fleet_tui/codex_link.json` (`{port, host_label}`, defaults 4500/WinPC). 6 hermetic tests. Existing `bridges:` assertions unaffected (substring checks).

## v3.36 — 2026-07-13 — Research Playlists panel (replaces FOCUS on the main view)
- **[feature]** New **RESEARCH PLAYLISTS** panel above HEALTH on the Fleet tab. One clickable row per
  research playlist (default: the owner's "AI Stuff" YouTube playlist). Clicking `▶ check <name>` writes a
  check-request intent to `~/.fleet_tui/research_requests/` + fires a Telegram confirmation — the TUI does
  NOT run the check (not an orchestrator); the request surfaces to the orchestrator, who runs the check→stage flow.
  Files: config `~/.fleet_tui/research_playlists.json`; source `sources/research_playlists.py` (pure readers
  + thin request-writer, mirrors `dispatch.py`); formatter `format_research_playlists`; new `Playlist`
  model; last-checked stamped in a sidecar state file. 6 hermetic tests.
- **[change]** The **FOCUS** panel is removed from the main Fleet view (per owner: hidden unless accessed via
  the menu). Focus is functionally unchanged — the `f` key still toggles focus mode, and the focus modal
  (palette/help) now shows the live CURRENT status. Updated the two integration tests that queried `#focus`.

## v3.35 — 2026-07-11 — in-flight modal: label sidecars as SERVICES, not "no linked dispatch"
- **[fix]** Owner-reported: the v3.34 in-flight modal's **▶ watch output** button never appeared and every
  local row read **"busy — no linked TUI dispatch"**. Root cause was a DESIGN GAP, not a matching bug — the
  join was verified correct end-to-end (a real `fleet-model-dispatch <model>` TUI dispatch DOES link, cmd →
  `dispatch.recent()` → non-None `base` → watch button, for local AND cloud). The real problem: the
  persistent **vision sidecar** `gemma4-e4b-q4-k-m (:8336)` (and the GLM `:8090` sidecar) are loaded
  ModelStates flagged `busy` by the GLOBAL gpu-util flag, so they entered the list, could never match a
  dispatch, and got mislabeled as stalled tasks — dominating the modal so no `base`/watch ever showed.
- **[fix]** `sources/inflight.build_inflight` now detects a sidecar (name ends `(:<port>)`) and emits a
  `kind:'service'` entry with an accurate label (`vision service (:8336)` / `GLM service (:8090)` / generic
  `llama-server service (:<port>)`) — never "no linked TUI dispatch". The genuinely-untracked busy local
  fallback copy is now accurate: **"loaded · GPU active · no linked TUI dispatch"** (busy is a global flag,
  not proof this model is computing a task). Real dispatch-linked rows (local + cloud) still carry `base` and
  get the ▶ watch button.
- **[feat]** `InFlightTasksModal` renders a service row distinctly (⚙ glyph, no "→ dispatch" arrow, a
  "persistent service — always loaded; no task to watch" note) so it never implies a watch button.
- Local-lane (`aider-edit`/qwen3-coder) wrote the `sources/inflight.py` logic; the orchestrator authored the spec, the
  non-gameable test gate, adjudicated, and did the `app.py` wiring. Full suite green (7 new inflight cases) +
  live-rendered demo confirming the sidecar-as-service label and a watch button on a real dispatch.

## v3.34 — 2026-07-11 — click an in-flight model → see what task it's working on
- **[feat]** Owner ask: clicking the MODELS panel body now opens an **IN-FLIGHT** modal showing what each
  busy model/leg (local OR cloud) is working on — the dispatch **title** it was given + its full brief (the
  inline cloud line truncates at 60 chars; this shows it whole). A dispatch-linked row gets a **▶ watch
  output** button (opens the live output). New pure join `sources/inflight.build_inflight` correlates a busy
  local model to its dispatch by the target in its cmd (`fleet-model-dispatch <model>`); a busy model with
  NO linked TUI dispatch is reported HONESTLY (no fabricated title — gpu-busy is global). When nothing is
  in-flight, the body click still opens the on-disk inventory (also on `m`). `dispatch.recent()` now exposes
  `cmd`; `cloud_legs` exposes the dispatch `base`. 298 tests green (11 new) + live-verified.

## v3.33 — 2026-07-11 — sidecars report REAL VRAM + keep their family color (fix the "gray + 0GB")
- **[fix]** The owner saw the gemma4 vision sidecar as **gray at 0GB**. Two causes, both fixed: (1) the new
  `_sidecar_vram_mb` reader took only the FIRST `nvidia-smi` compute-app row, but a sidecar spanning BOTH
  cards lists the same pid twice (live :8336 = 148 + 146 MiB) → it now **sums all rows for the pid(s)**
  (0.1→0.3GB, ~½ undercount gone); (2) the port-tagged name `gemma4-e4b-q4-k-m (:8336)` overflowed the
  kanban's 30-col cell, so `_pad_markup` dropped the family color + truncated the GB → `_clean_model_name`
  now **strips the redundant GGUF dash-quant when a `(:port)` suffix follows** (`gemma4-e4b (:8336)`), so it
  fits and stays **[green]** with `0.3GB` shown. ollama colon-quants (`:Q4_K_M`) untouched.
  Local-lane first-pass VRAM reader, orchestrator-adjudicated/hardened + gated (multi-GPU-sum + fit/color tests).
  Full suite 287 green + live-verified. (owner-reported)

## v3.22 — 2026-07-07 — fix ssd2 temp clipping
- **[fix]** The POSTURE panel shrank HEALTH's vertical share so the 2nd SSD temp (ssd2) clipped below the
  fold. Combined cpu·ssd·ssd2 onto one dense row + HEALTH 2fr→3fr so all sensors stay visible. (owner-reported.)

## v3.32 — 2026-07-11 — show llama-server sidecars as loaded local models
- **[fix]** The models panel only read ollama /api/ps, so the gemma4 vision snap (`llama-server` on :8336)
  and the GLM :8090 sidecar were invisible — the owner saw sustained GPU utilization with "no local models
  loaded". Added `read_sidecars()` (queries :8336/:8090 /v1/models, safe []-on-error) + a backward-compatible
  `sidecars` arg to `build_model_states`; sidecars now show as loaded (`<id> (:<port>)`, busy-flagged).
  Local-lane built, orchestrator-gated (8 tests) + live-verified. Full suite 281 green. (owner-reported)

## v3.31 — 2026-07-08 — detect cloud legs by real process name (kimi = `kimi-code`)
- **[fix]** A running kimi leg was invisible in the MODELS ☁ CLOUD section — the kimi CLI runs as process
  `kimi-code`, but `external_cloud_procs` did `pgrep -x kimi` (exact name). Added `SESSION_PROCS` mapping
  each leg to its real process names (kimi → `kimi`+`kimi-code`); now a live kimi leg shows. (owner-reported;
  local-lane built, orchestrator-gated + live-verified against a running kimi. 26 cloud-legs tests, full suite green.)

## v3.30 — 2026-07-08 — cloud legs: don't count the orchestrator + show "Claude (model)"
- **[fix]** The interactive orchestrator (this session's bare `claude`) was being shown as a running
  "claude (session)" — because "claude" was added to the shared markers that `external_cloud_procs` pgreps.
  Split out `SESSION_MARKERS` (codex/grok/kimi, no claude) so a bare `claude` is never counted as a leg.
- **[feat]** Running Claude legs now display with the model tag: **`Claude (Opus 4.8)` / `Claude (Sonnet 5)`**
  (dispatch legs) and `Claude (<model>) · worker` (external `claude -p` workers) — so you see which model is
  in use, only when a leg is actually running. (local-lane built, orchestrator-gated + adjudicated. 269 tests.)

## v3.29 — 2026-07-07 — MODELS panel shows running Claude worker legs + model
- **[feat]** The ☁ CLOUD sub-section now surfaces running **Claude worker legs** and *which model*:
  `claude-opus`/`claude-sonnet` dispatches show by leg name; external `claude -p` workers show as
  `claude <Opus 4.8|Sonnet 5|Haiku 4.5> (worker)` (model parsed from `--model`). Extends
  `sources/cloud_legs.py` (local-lane built, orchestrator-gated).
- **[fix]** Worker detection is **token-based** (`-p`/`--print` as a standalone token) — a substring check
  false-flagged the orchestrator (whose cmdline carries `--json-path`/`--spawned-by`). Adjudication catch;
  regression-tested. 266 tests green.

## v3.28 — 2026-07-07 — register Claude worker legs in the dispatch registry
- **[feat]** Added `claude-opus` (Opus 4.8) + `claude-sonnet` (Sonnet 5) subscription worker legs to the
  dispatch registry (`sources/targets.py`) so they're selectable in the dispatch box; also registered in
  the model-delegation routing skill with a ToS/volume guardrail. (Haiku: no standing leg — free local
  owns the cheap lane.)

## v3.27 — 2026-07-07 — right-click closes any pop-up; curation log ordered by date
- **[feat]** Right-click anywhere in a modal now **closes it** (new `FleetModal` base — every pop-up
  inherits it), so the whole TUI is operable with just the mouse (left-click acts, right-click closes) —
  no reaching for Esc. Left-click still leaves interactive modals open.
- **[fix]** The curation log showed passes in file order (not chronological) and surfaced two malformed
  ledger entries (the `PASS 0 system-init` marker + a `<ISO timestamp>` format-template) at the top. Now
  it sorts by **date, newest first**, and skips non-dated entries. (Duplicate pass *numbers* like two
  `PASS 63` are a ledger-data quirk — reused counters between NO-OP cron passes and CHANGE passes — not a
  display bug; date-ordering makes it read correctly regardless.)

## v3.26 — 2026-07-07 — curation log + trigger, alert hand-off, Ops-click fix
- **[fix]** Clicking a task in the Ops list was **broken** whenever a filter was active — the click
  handler indexed the raw `_data['ops']` while the panel renders the *filtered* list, so it selected the
  wrong row. Now it indexes the same visible (filtered) list. Regression-tested. (owner-reported)
- **[feat]** **Curation log** (key **`C`** / palette): a `CurationModal` showing recent curation passes
  (pass #, date, CHANGE/NO-OP, headline + what each applied) from `CURATION_LEDGER.md`, plus a
  **▶ Trigger curation pass** button that flips the gated `.trigger` to pending so the next orchestrator
  turn runs a full pass. New pure `sources/curation.py`. (codex research wave #8.)
- **[feat]** **Alert hand-off** — every pending INBOX item gets a **▶ hand off** button that routes the
  alert to the orchestrator: it queues the alert to `~/.claude/curation/.action_requests`,
  which the `curation_reminder` hook now drains into the next orchestrator turn so the orchestrator actions/routes
  it. New pure `sources/actions.py` (deduped queue). Ack now also covers automation/hive/backup/supply.
- **[infra]** New gates `tests/test_curation_source.py`, `tests/test_actions.py`, + Ops-click regression;
  254 tests green; modals + hand-off pilot-verified.

## v3.25 — 2026-07-07 — Ops keyboard navigation (finishes roadmap wave 6c)
- **[feat]** Ops master-detail selection, driven by the on-screen Run/Output buttons.
  ⚠ **NOT IN THIS EXPORT:** the `j`/`k`/`↑`/`↓`/`Enter` keyboard navigation described in the original
  entry is *specified but unshipped here* — `fleet_tui/app.py` carries the `# Ops-tab keyboard
  navigation` comment with no `Binding` entries after it, and `tests/test_ops_keynav.py` is not
  present. Implement both before relying on the keys.
- **[infra]** Gated in `tests/test_ops_keynav.py` (nav clamps, filter-aware, tab-scoped, Enter drill);
  live keypress-verified. 246 tests green. This closes the last deferred TUI roadmap item — **all
  8 waves + 6a/6b/6c shipped.**

## v3.24 — 2026-07-07 — Trends axis labels
- **[qol]** Both Trends plots now label their axes: y-axis `util %` / `°C`, x-axis
  `← older   samples (~1s each)   newer →` so the time direction + units are explicit at a glance.

## v3.23 — 2026-07-07 — inbox HF summary + screenshot legibility
- **[fix]** INBOX no longer floods with the raw HF-watch digest (stray JSON + markdown). `hf_item` now
  renders a **clean summary** — latest scan header + a bullet list of the model names flagged for eval —
  never the raw `### SIGNAL`/```json``` dump. (Regression from the v3.12 HF-path fix; owner-reported.)
- **[fix]** Screenshots (`s`) were "jagged": the Trends plots used plotext **braille** markers (U+2800),
  which no common monospace font has → every plot point rendered as a tofu box. Switched to `marker="sd"`
  (block-element chars ▀▄▚ that Fira Code / DejaVu do cover). Also `_tighten_svg` now injects
  **`DejaVu Sans Mono`** into the SVG font fallback (Fira Code wasn't installed → offline viewers fell
  back to a font without box/block glyphs). Result: clean crisp plots + borders in any viewer.



## v3.21 — 2026-07-07 — phone/browser view (wave 8)
- **[feat]** `./serve.sh` (`fleet_tui/serve.py`, `textual-serve`) serves the TUI over HTTP so it opens in
  a **local browser** at `http://127.0.0.1:8011` by default. Each browser session
  spawns its own `python -m fleet_tui`; remote access requires explicit configuration.
- **[infra/security]** The server binds `127.0.0.1` (loopback only) by default and has no authentication.
  Host/port are environment-overridable. Set `FLEET_TUI_SERVE_HOST=0.0.0.0` explicitly for all
  interfaces; configure a host firewall for trusted clients and add authentication before admitting untrusted clients.
  The package does not provision or verify network restrictions. Historical test count: 242.


## v3.20 — 2026-07-07 — Trends tab: live GPU/CPU sparkline plots (wave 7)
- **[feat]** New **Trends** tab with two live `textual-plotext` charts — **utilization %** (gpu0/gpu1/cpu,
  0-100) and **temperature °C** — over a rolling ~90-sample window (1 sample/refresh). Given the freeze
  history, watching util/temp climb is genuinely useful. Plots redraw only while the Trends tab is active
  (and on switch-to), so cost stays near-zero elsewhere.
- **[infra]** `textual-plotext` **1.0.1 confirmed compatible with our Textual 8.2.8** (grok's "stale 2023"
  info was outdated — a fresh release exists); smoke-tested import+mount+render before integrating.
  Added `textual-plotext>=1.0` + `pyte>=0.8` (embedded terminal, was undeclared) to `pyproject.toml`.
  History sampling never touches the cosmetic frame path. 239 tests green; live plot render verified.

## v3.19 — 2026-07-07 — declutter the footer legend
- **[qol]** The bottom hotkey legend overflowed (19 bindings → some never showed). Now only the 7
  highest-traffic keys are visible in the footer (`? d i p / q Ctrl+\``); every other key stays fully
  active but hidden from the footer — the complete reference lives in the `?` help overlay and the
  Ctrl+P command palette. Converted the binding list to `Binding(..., show=False)` form.

## v3.18 — 2026-07-07 — CPU load %, and cosmetics wired into the new sections
- **[feat]** HEALTH CPU line now shows a **load %** beside the temp (`cpu 67°C 10%`), matching the GPU
  util format + the same `_pct_color` bands. Dependency-free `/proc/stat` delta reader (no subprocess).
- **[feat]** Cosmetics now cover the v3.12–3.17 additions: new **`posture`** per-panel animation gate
  (the POSTURE `● attn` chip breathes when there's attention, toggle in the `c` menu) + a new recolorable
  **`attn`** color slot driving the POSTURE alert/CRITICAL markup + the attn chip. Cosmetics menu builds
  its panel-animation rows dynamically from `CATS` (so future panels auto-appear).
- **[fix]** Header attention counter kept plain-text — confirmed the Header sub-title renders Rich markup
  literally, so no `[color]` tags there (documented inline).
- **[infra]** 239 tests green; cosmetics-defaults + menu-render verified live.

## v3.17 — 2026-07-07 — filter-as-you-type on the Ops list
- **[feat]** Press **`/`** → jump to Ops + focus a live filter box; typing narrows the task list by
  case-insensitive substring over title/detail/id (compose with the existing `F` category filter). The
  active filter shows as a cyan `/needle` chip in the TASKS title; `Enter` releases focus so single-key
  bindings work again. `sources/ops.filter_ops()` gained an optional `text=` arg (pure, tested).
  (Roadmap wave #6b; grok's "filter-as-you-type" — the signature ops-TUI pattern both legs flagged.)
- **[infra]** Text-filter logic gated in `tests/test_stale_and_filter.py`; 239 tests green; live pilot
  confirmed `/` focuses the box, switches tabs, and the title chip renders.

## v3.16 — 2026-07-07 — Ctrl+P command palette = full fleet-action surface
- **[feat]** Broadened the Ctrl+P command palette from 3 focus entries to a **16-command
  fuzzy-searchable control surface** (`FleetCommands` provider): inbox, passback, alerts, failures,
  dispatch, jobs, model warm/unload/inventory, ops filter, refresh, terminal, screenshot, focus,
  cosmetics — each with a one-line description. Every entry invokes an *existing gated action* (the
  palette adds discovery, not capability), so nothing has to be memorized — especially valuable on
  phone / textual-web. (Roadmap wave #6a; grok landscape #1.)
- **[infra]** `FocusCommands` → `FleetCommands`; integration test broadened to assert the full set
  discovers with help + fuzzy-search still resolves focus. 238 tests green.

## v3.15 — 2026-07-07 — the peer orchestrator passback inbox + header attention counter
- **[feat]** New `sources/passback.py` + **PassbackModal** (key **`p`**): the peer orchestrator→Fleet passback files
  (the two peer-message globs) newest-first with an unread `●` marker;
  opening the modal marks them seen. Seen-state lives in `~/.fleet_tui/passback_seen.json` — the passback
  files themselves are never touched. (Roadmap wave #5.)
- **[qol]** **Header attention counter** — the Header sub-title now shows a single-glance
  `⚠N partialN fbN pbN` (alerts / degraded dispatches / feedback-due / new passback), or `✓clear` when
  nothing's pending, before the theme name. Updates every refresh. (Roadmap wave #4 / codex QoL #1.)
- **[infra]** passback source local-lane-built + orchestrator-gated (`tests/test_passback.py`); wiring +
  counter orchestrator-authored (`tests/test_passback_wiring.py`). Caught + fixed a `w`-key collision
  (warm-model already owned it → passback moved to `p`). 238 tests green; live pilot verified.

## v3.14 — 2026-07-07 — POSTURE panel (backup / supply-chain / upstream)
- **[feat]** New Fleet-tab **POSTURE** panel (new `sources/posture.py` + `format_posture()`): last-good
  backup (repos + mirror), last-abort reason, latest supply-chain scan (alerts/hooks/new), and upstream
  drift (count behind + CRITICAL items with local→latest). Title shows a `● attn` chip when a backup/supply
  alert is pending or an upstream CRITICAL is behind; body click opens the INBOX to clear the alert.
- **[infra]** Source built by the local lane (qwen3-coder), orchestrator-authored gates
  (`tests/test_posture.py` + `tests/test_format_posture.py`), the orchestrator adjudicated (hardened `_read_json`
  against valid-but-non-dict JSON per the never-crash contract) and wired the panel. 231 tests green;
  live-render verified against the real ledgers. (Roadmap wave #3.)

## v3.13 — 2026-07-07 — dispatch PARTIAL/degraded status is first-class
- **[feat]** `sources/dispatch.py` now detects the `<out>.PARTIAL` marker the cloud-leg wrappers
  (codex-fleet / grok-dispatch) drop when a run produced output but the worker exited rc≠0. `recent()`
  and `full_output()` carry a `partial` bool; a degraded run renders `⚠ PARTIAL (rc≠0 — UNVERIFIED)`
  in the dispatch list and a full banner in the output modal — no longer silently shown as `✓ done`.
- **[infra]** Marker convention confirmed against the live wrappers + dispatch dir before locking the
  parser (both `<base>.out.PARTIAL` and a bare `<base>.PARTIAL` are accepted; presence is the signal).
  orchestrator-authored gate `tests/test_dispatch_partial.py`; 221 tests green. (codex research leg wave #2.)

## v3.12 — 2026-07-07 — INBOX surfaces ALL fleet alert channels
- **[feat]** `sources/inbox.py` now reads every fleet alert channel, not just 2 of them: the new
  `.automation_alert` fail-loudly channel (JSON-lines), `.backup_alert`, `.supply_chain_alert`,
  `.hive_drift_alert`, and `.telegram_trigger` — surfaced crit-class first. Closes the gap where a
  week of new fail-loudly plumbing was invisible to the always-on monitor. (Both TUI research legs
  independently ranked this the #1 gap.)
- **[feat]** Generic per-source `ack()` extended: alert files truncate, JSON triggers flip
  `pending=false`; `telegram` is deliberately read-only (the orchestrator owns clearing that trigger).
- **[fix]** `HF_DIGEST` pointed at a non-existent path (`~/fleet_optests/HF_WATCH_DIGEST.md`);
  repointed to the live `~/.claude/curation/HF_WATCH_DIGEST.md`, so the HF-watch inbox item
  works again. (Found by the codex research leg.)
- **[infra]** Built via the local-lane loop (orchestrator spec + orchestrator-authored pytest gate →
  qwen3-coder → adjudicate → wire); 216 tests green, live-smoke verified.

## v3.11 — 2026-07-06 — MODELS inventory modal
- **[feat]** Click an idle MODELS panel → installed-models inventory modal.

## v3.10 — 2026-07-06 — dispatch Clear-done
- **[qol]** Dispatch box: "Clear done" button; fixed recents-list crowding.

## v3.8–3.9 — 2026-07-04 — embedded terminal + control-plane
- **[feat]** Embedded `pyte`-backed PTY terminal, `Ctrl+`` toggle (replaces the retired tmux bottom pane).
- **[fix]** Empty-terminal regression — a leftover `compose()` child masked `render()`; removed it,
  added a regression guard (`tests/test_terminal.py`).
- **[infra]** `run.sh`/`restart.sh` retired tmux respawn — TUI runs directly so relaunch always loads
  fresh code (fixes the stale-code-pinned-across-relaunch problem).
- **[feat]** Model warm button (7c); dispatch presets as one-click buttons (7b); hermetic-tests conftest.
- **[fix]** Stale-run detection wired; the Ops filter (was a latent no-op) now works.

*(Earlier history — fleet CLI backlog #39–42, first-cut embedded terminal — predates this changelog;
see `git log` in the repo. This file is the going-forward record from v3.12 onward, with the recent
waves backfilled for continuity.)*
