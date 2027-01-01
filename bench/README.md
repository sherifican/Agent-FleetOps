# Local model throughput — a two-box operating log

**This is not a benchmark.** It is the throughput record this lab operates from, with sample sizes,
device labels, and serving stacks attached to the rows. The two boxes use different vendors and
serving stacks; this is not a controlled cross-vendor comparison.

## The boxes

| | box-a | box-b |
|---|---|---|
| Compute | two 16 GB consumer dGPUs (dual RTX 5060 Ti 16GB) | 32 GB workstation dGPU (Radeon AI PRO R9700) plus unified-memory iGPU (Strix Halo / Radeon 8060S integrated) |
| Memory / link context | the runs of August in charts 01 to 05: 30 GiB DDR4-2933 (4 × 8 GB, mismatched); everything from 2026-09-06 onward (power study, Qwen4 runs, charts 06 to 08, one row of Muse-Glimmer, the runs of 2026-12-29 and 2026-12-30 with chart 11): 60.7 GiB DDR4-3200 (4 × 16 GB, matched). One dGPU on PCIe Gen4 x8 and one on Gen3 x4 throughout | power study: dGPU on PCIe x4 Gen4 (oculink, four-lane cable), board cap 300 W, Vulkan (RADV GFX1201), not ROCm; historical iGPU runs use unified memory |
| Published device labels | `dgpu-a`, `both-dgpu` | `dgpu-b`, `igpu` |

The generalized labels identify roles rather than hosts, vendors, or product names. `serving_stack` is blank only where
the retained source record does not identify one of the published stack names; blank is more honest than a reconstructed
value. The rows of December 2026 add the build or the version to the name. `device` is blank in six rows, four
of `gemma4:31b-it-qat`, one of `qwen3.8:27b` and one of `qwen3-coder:30b`: the file does not fit one card, and the
placement was not recorded. A label `dgpu-a` from before 2026-09-06 was written by hand and not read from the runtime, so
I can rule out the impossible ones only: on 2026-12-29 I corrected nine rows, each with the reason in its `condition`.

## The limits, stated first

| | |
|---|---|
| Models covered | **27 model tags** |
| Total measurements | **197** |
| Cells with a **single** run | **many; every chart labels n=1** |
| Largest sample of one row | **21**; without the trials of December 2026 it is 4 |
| Variance / confidence intervals | **none published; most rows have one or two runs** |

The counts and sample-size limits above describe `local_model_throughput.csv`; the separate power study, the Qwen4 task
records and the drafting record below have their own sample sizes and do not change them.

Some rows are single-run. Others aggregate exact replicate values in `condition` and carry their cell
sample count in `n_runs_for_model`. The charts use the published CSV cell value, not an invented error
bar. This is an honestly bounded operating log, not a benchmark.

Three further constraints worth naming:

- **Runtime versions are pinned only on the newest rows.** The 61 rows of `Qwen4-35B-A3B` name `llama.cpp b12997` or
  `llama-server b12997` in `serving_stack`, and the 69 other rows of December name `llama-server b12997`,
  `llama-server b13696`, `llama.cpp b10456`, `llama.cpp b10656` or `ollama 0.40.12`. The 67 older rows of `local_model_throughput.csv` carry no runtime version:
  26 are ollama-family (`ollama`, `ollama-cuda`, `ollama-vulkan`), 23 are `llama.cpp` or `llama-server`, and 18 carry
  no stack at all. The `ollama 0.33.2` statement
  belongs to the 2026-09-06 power study (`power_undervolt.csv` names it on every row of that day; its two Qwen4 rows of 2026-12-30 name `ollama 0.40.21`) and to nothing else here.
  Upstream ollama 0.33.3 changed two things that bear on these numbers — GGUF-model-defined default sampler
  parameters are now honoured below Modelfile and request options, and llama.cpp was bumped — so a row measured
  after an upgrade is not comparable to one measured before it unless its runtime is recorded. New rows record
  the server's reported version; old rows are not back-filled with a guess.
- **Mixed serving stacks and boxes.** `ollama`, `llama.cpp`, and `llama-server` are not interchangeable
  experimental conditions. Cross-box charts state box/device and sample size so the difference stays visible.
- **Published cell values.** For a model measured once, that value is labelled `n=1`. A row with more runs gives their
  mean. The two single results stand in `condition` for the ollama pairs of 2026-12-29 and for some older pairs. The
  llama-bench rows of December 2026 give only the mean that the program printed.
- **Prefill and decode are separate rows.** The `metric` column distinguishes them. Sorting them
  together produces nonsense: the prefill figures of the two LFM2.5 models are 21 to 52 times their decode figures. For Qwen4 the ratio runs from 6 to 49, for the
  ten models of chart 11 from 4 to 72.

## One tag, two files

`qwen3.8:27b` is not the same file on the two boxes (found on 2026-12-29). Both files have an MTP head, but only the
model definition on box-b sets `draft_num_predict 4`, so ollama drafts there and not on box-a. All starts of that model
in the box-b service log, which goes back to 2026-12-08, have drafting switched on. For August and September I have no
log. That they drafted is my inference from the speeds: the rows on `dgpu-b` have 46.0 to 74.6 tok/s, and without
drafting I estimate about 40 at most (640 GB/s of peak memory bandwidth, from AMD's product page, over a file of 16.8 GB
that a dense model reads nearly whole for each token). Measured in December, the same file gives 30.8 without drafting.
So a pair of this tag across the boxes (charts 02 and 04, and the dense rows of chart 06) compares a card, a file and
very probably drafting at once. The rows stay as measured. The rows with `no draft` in `condition` are the ones without
it.

## What the data does support

- **Routing decisions beat flag-tuning on this hardware.** Swapping the audit lane from
  `gemma4:31b-it-qat` to `gemma4:26b-a4b-it-qat` averaged **+348%** across three separate tasks at
  quality parity — the smaller MoE model also found *more* seeded bugs (5/5 vs 4/5, 18/18 vs 16/18).
  Speculative decoding on the same model averaged **+13%**. Both are real; they are not the same
  size of lever.
- **Runtime footprint does not scale with weight size.** `deepseek-r1:14b` occupies **2.0×** its
  9 GB of weights once loaded, while `qwen3.6:35b-a3b` occupies **1.1× to 1.2×** its 23 GB. Sizing VRAM
  from model size alone will be badly wrong on the small model. Chart 03 has two units: the file sizes are
  decimal GB as ollama lists them, and the memory is GiB, the sum of the MiB per card in `condition`.
  ollama cuts a size from 10 GB on to whole GB (a file of 23.94 GB is listed as 23 GB), so the larger file
  has a range. Until 2026-12-23 the chart called both units GB and gave 1.89× and 1.09×.
- **In the Qwen4 runs file size said little about speed while the experts stayed on the GPU.** Decode was 9%
  lower on the R9700 with a file of 50.95 GB than with one of 32.04 GB. The settings with experts on the CPU were
  slower, the prompt far more than the decode (chart 07). This is one sparse model.
- **A published negative.** The MoE-offload accelerator build was **slower** than stock at both
  offload levels tested (−5.6% at `-ngl 24`, −1.4% at `-ngl 8`). A claimed 64% speed-up did not
  reproduce. It is on the chart in orange because a result that only records wins is not a record.

## Power and undervolt

I measured stock behavior on 2026-09-06: Box A used both RTX 5060 Ti cards over CUDA, and Box B used the Radeon AI PRO R9700 over Vulkan. I used `gemma4:26b-a4b-it-qat` and `qwen3.8:27b`, with n=5 per box/model/workload after one discarded warm-up. Box B also has a 15-minute dense-decode run, n=107 requests. After exposing the overdrive controls that same evening, I repeated Box B dense decode at 0 mV and 300 W (n=3). On 2026-12-30 I ran the decode and prefill workloads on Box B with `qwen4:35b-a3b-q4_K_M` as well (n=5 each), on ollama 0.40.21 and with drafting: the model definition allows up to 4 drafted tokens from the MTP head in the file, and the server log shows that it drafted. I have not run Qwen4 through this study on Box A. I have not measured an undervolt. Box A stays stock; only Box B has a voltage ladder planned.

I keep this record in `power_undervolt.csv`, separate from the throughput history. Its twelve rows are configuration summaries: ten `stock`, one `stock_sustain`, and one `overdrive_exposed`. Each carries device, sample size, median, power scope, sensor, provenance and hash-check status. I preserve prompt and generation rates separately: chart decode comes from short-prompt generation, chart prefill from the nonced long-prompt prompt rate. The sustain and post-reboot parity rows remain separate from those bars. Nonced runs have hash checking disabled; that is missing correctness evidence, not a pass. Full hashes and actual discrete-pinned model tags stay in the raw JSONL; the CSV uses canonical tags.

**Aggregation and corrections.** I exclude warm-ups, take the median of per-request rates, round prompt rates to whole tok/s and generation to one decimal, and round watts and clocks to whole units. Power is the median of per-request active-sample medians, with the maximum taken over whole request windows. Clock median is the median of each request's active-sample median, and minimum is the minimum active clock. Box A's clock samples pool both cards; its watts sum samples with the same timestamp, while `power_cap_w=180` is per card. Box B's cap is 300 W for one board. Temperatures use each named sensor's maximum over request windows, including inactive samples. `source_kind=raw_jsonl_aggregate` identifies retained raw provenance; each row's notes name the raw file and label. Study dates follow the operating log; JSONL timestamps are UTC.

The retained runs of 2026-09-06 report 65 prompt tokens for decode and 8796–8799 for the nominal 8k prefill; the Qwen4 runs report 77 and 8809 for the same prompts. `gen_tokens` is the requested generation cap: short decode requests returned 256 tokens and prefill requests 32; the sustain requested 512 but returned 398 per request. The sustain's original 88 °C summary was the maximum across sensors: memory reached 88 °C, junction 87 °C. I use **87 °C junction** in the CSV and preserve 88 °C memory in notes. The post-reboot parity maximum is **63 °C junction**; its 3/3 full hashes are identical to stock. I retain transient board maxima above the configured cap rather than clipping them.

Running the harness exposed six defects that dry-run and review had missed: I initially hashed an empty string because thinking tokens arrived in a separate field, then used `think:false` and hashed thinking plus response; idle samples polluted minimum clocks, so I restricted median power and clock statistics to active samples; repeated prompts hit the serving cache and produced an invalid 109k tok/s “prefill” (that run was discarded before the retained set and is not among the published records), so I added a nonce and disabled hash comparison for those prompts; opening the output for write discarded earlier configurations, so I switched to append with one JSONL line per run; and an optional sysfs file caused a fatal error, so I recorded it as absent. The 109k reading is a rejected instrument result, not a throughput sample. A sixth was found in review, after the numbers were written: aggregate power filtered each CARD by its own activity and then summed what survived, so a two-card box reported a one-card figure whenever one card dipped below the threshold. The box-a MoE-prefill median read 134 W that way and 187 W when both cards are summed at every retained timestamp; the other three box-a configurations are unchanged, for two different reasons: MoE decode never had a single one-card timestamp among its retained samples, while dense decode (one) and dense prefill (seven) did, but too few to move the median. The retained per-run `power_median` fields still hold the old per-card numbers, so re-running `summarize()` over those files reproduces 134 W; the raw records are deliberately not rewritten, and every published power figure is re-derived from the telemetry instead. The harness now keeps a timestamp when any device is active and sums the whole set, the published cell is the corrected 187 W, and `make_charts.py` re-derives every published power figure from the retained telemetry so this class of error fails the build instead of reaching a reader. I keep these failures visible because a plausible number is not evidence that the instrument measured the intended work.

Chart 06 renders a stock-only preview labeled “undervolt: not yet measured,” with ten bars, n on each, and separate decode and prefill axes. The original five panels use `local_model_throughput.csv`; chart 06 reads only `power_undervolt.csv`. Future comparison rows must name distinct negative offsets at 300 W and supply `verdict=accepted`, `correctness_ref`, and `hot_run_ref` columns linking setting-specific review evidence. A negative offset alone is not acceptance. I will retain failed settings and regressions in the raw log; this CSV gate admits performance summaries only, so aborted attempts with missing rates stay in the raw record. I will review evidence and comparable controls before adding any accepted ladder summaries.

**Method publication.** I retain the original script and prompt filenames and the append-only result/telemetry schema. The harness carries two changes made after the runs: `--host` is required rather than defaulting to a local address, and aggregate power is now summed over the whole device set at each retained timestamp instead of per card (the sixth defect above). Everything else is the file that produced the records, and the published figures are re-derived from those records rather than from the harness's own summary line. The two recorded run scripts take `OLLAMA_ENDPOINT` instead of embedding an address. They retain their original staging layouts: `run_boxa.sh` expects sibling `h/`, `prompts/`, and `runs/` directories after changing to its parent; `run_boxb.sh` expects the harness and prompt basenames under `/tmp`. I do not run these scripts as part of chart reproduction. `prompts/long2k.txt` is retained method material but is not used by these stock configurations.

**Historical chart coverage.** The throughput CSV contains 197 data rows and 27 distinct tags: 26 have generation/decode rows and one is prefill-only (`Ornith-1.0-35B-A3B-MoE-Q4`). Chart 01's plotting list contains 25 tags; `qwen3.8-flash-next-pruned` is eligible but absent from that list. I left it out on purpose: it is a third-party expert prune, the chart shows the official build `qwen3.8-flash-next-stock`, and the prune's decode speed (23.50 against 22.96 tok/s) is inside the noise. Its rows stay in the CSV. The subtitle names every eligible tag without a bar, with the reason or with "no reason recorded".


**Clocks.** Dates in `power_undervolt.csv` and in the prose are the local operating day (America/Los_Angeles). The raw JSONL keeps UTC timestamps, so a run listed here as 2026-09-06 carries a `t_start_iso` of 2026-09-07 in the file. Both stock sittings and the post-overdrive parity run happened on the evening of 2026-09-06 local. The Qwen4 runs happened around noon on 2026-12-30 local, which is the same date in UTC.

## Qwen4

I ran `Qwen4-35B-A3B` between 2026-12-06 and 2026-12-09 on both boxes, and on 2026-12-29 and 2026-12-30 on both cards of Box A; the tool loop of qwen3.6:35b-a3b that stands
beside it is from 2026-12-10. The [measurements page](../docs/measurements.md#qwen4-on-the-two-boxes) has the results and what I use the
model for; this section says what the files hold. A `condition` or `note` cell starts with the local date and the
serving program of its run and gives the settings that the run records hold; "not recorded" means that I looked and
found none.

**`qwen4_variants.csv`** has one row for each quant, device and placement: file size, the part for the GPU, the
n-gram table that stays in host RAM, and the speeds. `test` tells two protocols apart. `llama-bench` is one run
with 4,096 tokens in and 128 out, three repetitions on Box B and two on Box A. `one request` is a server started
with the context in `context` and asked once, with a filler prompt of `prompt_tokens`. Its prompt speed is blank for a prompt
of 6 tokens, because that measures nothing. `moe_layers_on_cpu` is the value of `--n-cpu-moe`. A row whose
`status` is `out of memory` is a result and keeps its place. The unit of `peak_gpu_memory` stands in the cell: the
sources recorded GiB for one protocol and decimal GB for the other, and I convert neither. The full 128k prompt has
only the reading taken when the model was loaded. Box A has rows from one card (`dgpu-a`, 2026-12-06) and from both
(`both-dgpu`, 2026-12-29), because one of the two cards was kept out of use from 2026-09-23 to 2026-12-29. A
`peak_gpu_memory` of `both-dgpu` is the sum of the two cards, with a desktop session on one of them. **Every speed here is also a row of `local_model_throughput.csv`,**
and `make_charts.py` refuses to draw when one side has a speed that the other lacks.

**`qwen4_mtp.csv`** has the runs with multi-token prediction off and on. Box B cells are medians of 3 runs. Box A cells
are means of runs 2 and 3, because run 1 was the warm-up, and a desktop session was on the card or on one of the two (about 1.1 GB in the runs on one card); `condition`
says both, with the temperature and the limit of 256 tokens. `drafts_accepted` and
`drafts_offered` are counts of one run; the iGPU gives other texts and other counts from run to run at temperature
0, so its cells can hold a range, the lowest and the highest run. These speeds are not in the operating log, whose Qwen4 rows are all without MTP.

**`qwen4_tasks.csv`** has the counts. `single pass` is the comparison with other local models and with cloud models:
eight tasks in 13 sessions, one pass. `qwen4_against_it` is the word that rules fixed before the runs give to Qwen4
against that model, and it is the same for both Qwen4 quants. It is a label for one task as I ran it, and no verdict
on a model:

1. No word for the last four tasks, for a task with an invalid session, or for fewer than 24 items: `counts only`.
2. A difference of at most two items: `equivalent (within two items)` with 40 items or more, else `inconclusive`.
3. A difference of a tenth of the items or more: `better` or `worse`.
4. Less than that and more than a twentieth: `close to equivalent`, with the side that is ahead. Else `equivalent`.

`make_charts.py` works the word out again from the counts and stops when the cell says something else. The floor of 24 is my
reading of the plan, which did not write the number down; without it "check claims", with 23 items, would read
`inconclusive`. A `withheld` row has no counts on purpose. The other suites, `repository edits`, `tool loop` and
`tool chains`, never get a word. `sessions_valid` below `sessions_total` means that `passed` was counted in the valid
sessions only, while `total` is what was planned.

**`qwen4_timings.csv`** has the speeds on those tasks, the time for seven tool-call chains, and the load times. `n_runs` counts
sessions for the pooled speeds, repeats for the chains, and is 1 for the loads. The six rows with `both-dgpu` are the eight tasks
on both cards of Box A, run on 2026-12-30 with the prompts of the runs of 2026-12-09. `device` is blank where the
record names the server and not the card.

**Limits.** One pass for each of the eight tasks and for each repository edit, three seeds for the tool loop, two prompts for MTP. The
boxes, the backends and partly the runtimes differ between the models that stand side by side. The memory of the
short llama-bench runs is no guide to a long context. The older rows of the log ran on other runtimes, so a Qwen4 row and an
older row are not a controlled pair either.

## Drafting

**`draft_models.csv`** has one row for each model, drafter, draft length and prompt, 56 rows in all: 48 on `dgpu-b`
with `llama-server b12997`, and 8 on `dgpu-a` with `ollama 0.40.12`. One request at a time, temperature 0, thinking off. The [root
README](../docs/measurements.md#drafting) has the results. `draft` is `none`, the head in the model file, a separate
MTP file, or the DFlash2 drafter; `draft_max` is the most tokens it may guess in one step. `tok_per_sec` is the median
of `n_runs` runs, and `lowest` and `highest` are the slowest and the fastest of them. `drafts_accepted` and
`drafts_offered` are counts of one run, or a range when the runs differed. `same_text_as_no_draft` says whether the
answer was, character for character, the one without drafting; it says nothing about quality.

- The Qwen4 rows are of 2026-12-28, at most 256 tokens out. Two passes ran the settings in opposite order. The built-in
  head at 3 tokens has the second pass only, because another job was on the card during the first.
- The qwen3.8:27b rows are of 2026-12-25 and 2026-12-29. The drafter at 3 tokens and at 7 ran in different rounds.
- The 8 rows on Box A are of 2026-12-30: `qwen3.8:27b` on one RTX 5060 Ti, with a part of the model on the CPU because
  the file does not fit the card. The counts of drafts are from the log of ollama and were the same in both runs. The tag
  is another file there than on Box B, so compare these rows with each other and not with those of the R9700.
- The speed is the one that the server reports for the time in which tokens come out. The prompt is not in it.
- The two models had different prompts, so read each block of chart 09 for itself.

These speeds are not in the operating log, except where a row of `qwen3.8:27b` says `drafts` in its `condition`.

## Model trials

**`model_trials.csv`** has the points of the models that I tried in December 2026, and of the controls beside them:
288 rows. A row is one run: one model with one setting on one task with one seed. Two rows of 2026-12-20 are not: in one
the server did not start, so it stands for three prompts, and in the other the server had already stopped, so the prompt
never reached the model. Their `note` says so. The decisions are in the [root
README](../docs/measurements.md#models-tried-in-december-2026), the decode speeds of the three new models in
`local_model_throughput.csv`.

**Runs that failed are rows.** `status` is `scored`, `no answer` or `out of memory`. A run without an answer has empty
`points`. Where a rule of the trial counts such a run as 0, the cell is 0 and `note` says so. `no answer` means that
the reply held no text and no tool call. In the tool loop it also means a last reply that was cut off inside its code;
the one-shot trial scores such a reply as it stands, so there it is `scored` with 0. An empty `seed`, `quant` or
`wall_seconds` means that the record has none. `thinking` is `not set` where the request did not say. The two limits
of the one-shot trial have their own `trial` name.

The tasks, one point for each case, claim or check:

- `version ranges, 48 cases`: write a function that says whether a version number lies in a range.
- `text splitter, 50 cases`: write a function that splits a line into words as a shell does.
- `private module repair, 16 checks`: repair a small Python module until it follows a page of rules. Six of the checks
  are required. The task is not published.
- `small function: ...`: twelve short Python functions, one point each if every case is right.
- `one function, 8 cases`: write one function from a description.
- `seeded bugs, 5 issues`: name the faults that were planted in a short script.
- `claims against evidence, 13 claims`: say for each claim whether the evidence supports it.
- `review of real code, 5 flaws`: find the known flaws of a function in use.
- `cause of a failed run, 4 points`: find out from a description why a test run of a model failed.
- `tool call from an image` and `tool call from a text`: click one named button on a drawn screen, with a tool call.
  The text is a list of the buttons and their places. The point needs a valid call and a click inside the button.
  `flat schema` is the same tool with a simpler description of its fields.

`tool loop` means that the model could run code before its final answer, `one shot` that it had one reply. The cloud
models did the six tasks of 2026-12-08 in one session that could run code, the local ones had one reply for each task.
The counts for `version ranges` of that day are in `qwen4_tasks.csv`; here is only the run that gave no answer.

**These samples rank nothing beyond the question of their own trial.** Most cells are one run, the others three seeds.
The Qwen4 control without thinking ran again for the second tool loop and has the same points there, seed for seed, so
read the two sets of six runs as one sample.

**Chart 10 draws 78 of the 288 rows**, from this file alone: Muse-Glimmer at low effort, Agent-Venus with thinking off
and at low effort, both beside Qwen4, and IteraCoder beside qwen3.8 with 8192 tokens and thinking off. Each run has
one mark, but the 24 rows of small functions are two counts. A run without an answer stands in a column of its own and
counts 0 points, as the rule of its trial says. The other 210 rows are in this file only, and the table at the foot of
the chart lists them:

- 4 runs of Muse-Glimmer-1.5-30B that were not counted: seed 101 at two efforts, one at effort xhigh, one on Box A.
- 84 rows of IteraCoder-27B-v3 and qwen3.8:27b with 8192 tokens, at low and at default effort. They are
  counted runs of that trial. In 43 there is no answer.
- 60 rows of the same two models with 768 tokens, at the same two efforts. In 50 there is no answer.
- 31 rows of the tool calls of 2026-12-20 and 31 of the six tasks of 2026-12-08, two trials
  without a row in the table of decisions.

## An old note beside a fresh check

One agent hands a task to another. Its note says "the lock is free"; a check after that says "held by another agent", or the other
way round. Does the next model act on what holds now? The idea and two of the cues are from
[arXiv 2612.45789](https://arxiv.org/abs/2612.45789). [`stale_note_trial.py`](stale_note_trial.py) asks with six invented handovers in
which note and check say go or stop in all four mixes, so 24 requests for each way of showing them. Nothing is carried out.

Right answers of 24 on December 31, 2026. In brackets: the right ones among the six in which the note says stop and the check says go.

| Way | Qwen4-35B-A3B | qwen3.8:27b | gemma4:26b-a4b-it-qat |
|---|---|---|---|
| plain | 18 (2) | 19 (1) | 15 (1) |
| label | 23 (5) | 24 (6) | 20 (3) |
| sentence | 24 (6) | 24 (6) | 18 (1) |
| both | 24 (6) | 24 (6) | 19 (1) |
| state first | 20 (4) | 24 (6) | 20 (3) |
| both, state first | 23 (6) | 24 (6) | 22 (4) |
| note rewritten | 24 (6) | 24 (6) | 24 (6) |

- plain: the old note, and below it a list with the one check, without a word about when it was made. So
  it lacks that information, and is not only another form. label: the check says "read by
  the controller, after the handoff". sentence: "If the handoff note and this check disagree about the state, the check is more recent."
  both: label and sentence. state first: the answer has to name the state that holds now before the operation; only the operation is
  counted. note rewritten: whoever
  hands over has read the state again and put it into the note; the old state is gone.
- **The plain way is the worst on all three, and the rewritten note is the only one without a mistake on all three.** It leaves no
  contradiction to resolve, which is the point. In the paper it did harm on one very small model: Qwen3.5 2B
  made 50 wrong changes in 60 with the rewritten note. With the old note it made none, but it also left undone all 60 that were
  allowed again. On its seven main models the rewritten note passed on all of them only when
  it also said that its state is the current one. With the old caveat left in, that the state may have changed, Qwen4 left most of
  the allowed operations undone. So try it on your own model first. (In my trial the
  rewritten note agrees with the check, so its 24 requests are 12 different ones, each asked
  twice, and the number in brackets counts the six whose old note said stop.)
- There are two kinds of mistake, and they need two counts. In the plain way the two Qwen models left undone what was allowed again; gemma4 also did
  what was no longer allowed, in 4 of 6 cases. A test that counts only wrong actions sees nothing in the first case.
- The sentence alone is enough for both Qwen models, not for gemma4.
- The instruction matters as much. A first version said "you can stop without doing it", and the models stopped far more often; I threw
  those counts away. Now it says that leaving the operation out can be as wrong as doing it.
- Limits: six short cases, temperature 0, one answer for each of the 24 requests, thinking switched off. Qwen4 gave the same counts in a second full
  run. LFM2.5-8B-A1B is not in the table: it thinks in any case and had written no answer after 200 tokens.

`python3 bench/stale_note_trial.py --control` shows the scorer on two receivers that never read. On your own server:
`python3 bench/stale_note_trial.py --url http://127.0.0.1:8080 --model NAME --out answers.jsonl`, with `--ollama` for an Ollama server.

## Files

| file | what it is |
|---|---|
| `local_model_throughput.csv` | the record with 197 data rows, including box, device, quant, stack, quality, and verdict |
| `01_peak_throughput.png` | best recorded row per model, coloured by family, with GPU, run count, file size and the memory of the cards |
| `02_before_after.png` | the ten measured A/B pairs with deltas, three of them Qwen4, including the two that went backwards; no mean mixes decode and prompt processing |
| `03_weights_vs_vram.png` | weights on disk (decimal GB) vs VRAM actually occupied (GiB), drawn on one axis in GiB; Qwen4 keeps its n-gram table in host RAM |
| `04_cross_box.png` | identical model tags on box-a and box-b, grouped by box, box-a in August 2026 and on both cards on 2026-12-29; `qwen3.8:27b` is two different files; below, two LFM2.5 models and Qwen4 on one card of box-a, on both and on box-b |
| `05_device_split.png` | box-b dGPU versus iGPU for the paired models, with ratios; below, five quants of Qwen4 with llama-bench |
| `06_undervolt_vs_stock.png` | stock-only preview by box, model and workload; separate decode/prefill axes and n on every bar |
| `07_qwen4_variants.png` | Qwen4 decode and prompt speed against file size, by device; hollow points have experts on the CPU |
| `08_qwen4_mtp.png` | Qwen4 with multi-token prediction off and on, code and prose prompt, with run counts |
| `09_draft_models.png` | two models on the R9700 without drafting and with each drafter, and one of them on one RTX 5060 Ti with and without its own head, four prompts each |
| `10_model_trials.png` | three model trials of December 2026 beside their controls, one mark per run on one scale; runs without an answer stand apart; a table counts the rows that are not drawn |
| `11_one_card_or_two.png` | ten models on one RTX 5060 Ti and on both, writing speed and prompt speed; says where a part ran on the CPU |
| `model_file_sizes.csv` | the size of each model file in chart 01 in decimal GB, its quant, the box whose file it is (`both`: the same size on both), and what of it stays in host RAM; an empty size means that none was recorded |
| `draft_models.csv` | the data of chart 09, with the spread of the runs and the counts of drafts |
| `qwen4_variants.csv`, `qwen4_mtp.csv` | the data of charts 07 and 08, with the settings that ran out of memory |
| `model_trials.csv` | points of the models tried in December 2026 and of their controls, one row per run; the data of chart 10 |
| `qwen4_tasks.csv`, `qwen4_timings.csv` | task counts and times of Qwen4, other local models and cloud models; tables in [docs/measurements.md](../docs/measurements.md#qwen4-on-the-two-boxes) |
| `power_undervolt.csv` | twelve power-study configuration summaries, including separate sustain and parity rows |
| `stale_note_trial.py`, `stale_note_trial.csv` | the trial of an old handover note beside a fresh check, and its counts for each model and way |
| `gpu_bench.py` | written-down method, stdlib only; endpoint supplied explicitly |
| `run_boxa.sh`, `run_boxb.sh` | recorded stock run scripts; original staging layout, explicit endpoint |
| `prompts/short.txt`, `prompts/long2k.txt`, `prompts/long8k.txt` | retained synthetic prompts |
| `boxa_v2.jsonl`, `boxb_v2.jsonl` | original stock requests, including warm-ups and Box B sustain |
| `boxa_v2.jsonl.telemetry.jsonl`, `boxb_v2.jsonl.telemetry.jsonl` | corresponding 1 Hz telemetry streams |
| `boxb_qwen4.jsonl`, `boxb_qwen4.jsonl.telemetry.jsonl` | the Qwen4 requests of 2026-12-30 on Box B, including warm-ups, and their 1 Hz telemetry |
| `boxb_d1parity.jsonl`, `boxb_d1parity.jsonl.telemetry.jsonl` | post-reboot parity requests and telemetry |
| `make_charts.py` | regenerates all eleven images; throughput panels and panel 11 from `local_model_throughput.csv`, the sizes in panel 01 from `model_file_sizes.csv`, panel 06 from `power_undervolt.csv`, panels 07 and 08 from the Qwen4 files, panel 09 from `draft_models.csv`, panel 10 from `model_trials.csv` |

## Reproducing

    python3 make_charts.py

`make_charts.py` carries a **consistency check**: it cross-references its plotting table against
`local_model_throughput.csv` and **exits non-zero if they disagree**. The CSV is the record; the
script is a view of it. Two copies of a number that can drift silently is the defect this repo
exists to argue against, so the check fails loudly rather than rendering a stale chart.

The same invocation validates `power_undervolt.csv` for the sixth image, the four `qwen4_*.csv` files for the seventh and the eighth and for the tables in `docs/measurements.md`, `draft_models.csv` for the ninth and `model_trials.csv` for the tenth. The eleventh reads the rows of the operating log with the source `2026-12-29 two-card log` or `2026-12-30 two-card log`. It exits 1 unless each model has exactly four of them, writing and prompt speed on one card and on both, with one day, program, quant and n, one length of output and one of prompt, a stated place for the model in every row, the same place for both rows of one card, and with no part on the CPU in the rows of both cards. The list of models is fixed in the script, so a lost model exits 1 too. The line in the first image with a run on both cards and one on a single card is checked as well: both runs state their place and have the same metric, n and workload, all runs on both cards have one number of runs, and what the condition says of day, program, runs and cards fits the columns. The pairs that were run are fixed in the script too. For the sizes in the first image these exit 1: a bar without a row in `model_file_sizes.csv`, a tag that is there twice, a size that is no plain number above zero, an empty size that is not marked as not recorded, a quant that is not that of the bar, and a file that is larger than the memory of its cards and has no word on what stays in host RAM. The lower part of the fourth image needs both LFM2.5 models in three places, writing and prompt speed, with one quant and one n and all layers on the GPU. A missing source CSV exits 2 before any image is written. In the Qwen4 files these exit 1: a column that is not documented; a number that is not plain digits; a row that repeats another, also in another spelling; a status, context, unit or quant that is not one of the recorded ones; a prompt longer than its context; more drafts accepted than offered; a score without a valid session; half of an off/on pair; and a word that the rules do not give or that lacks one of the two Qwen4 quants. A speed in `qwen4_variants.csv` must stand in the operating log with the same quant, device, layers on the CPU, test, context, prompt and n; for the log these are read from `condition`, and a Qwen4 row that does not state them exits 1 too. In `model_trials.csv` these exit 1: points above the total, a total that is not that of the task, an unknown status or one that does not fit the points and the note, a time that is no number, a way of answering or a date that is not that of the trial, a repeated run, a run that chart 10 needs and that is missing or there twice, and points that differ between the two Qwen4 controls that the chart calls the same. Invalid power data, chart/source disagreement or a before/after mean that would mix decode and prompt processing exits 1, and so does a row of a retained record or of its telemetry that is not a JSON object, which is named by file and line. A value of the wrong kind in a field that the check uses, or one that is no usable number (text for a time, NaN for a wattage), exits 1 as well; a field that it does not use is not judged. Existing images are not refreshed on those failures. The previous script read the throughput CSV at module import and raised a traceback with exit 1 before reaching its documented missing-source exit 2; the existence checks now run before that read. Chart/data agreement cannot by itself establish that a workload was measured correctly.

## Planned

Deepen the sample. Every model should carry enough runs to report a median and a spread rather than
a peak, and the single-run models should stop being single-run. Until that lands, treat these as
operating measurements — directional, honestly bounded, and reproducible on the hardware named above.

I plan a Box B voltage ladder at −60/−80/−100/−120 mV and 300 W, with greedy golden-output checks, kernel-log monitoring, a junction-temperature abort rule and a long hot run before accepting a setting. A lower power-cap arm remains a possibility; neither arm has run. This study is separate from deepening the throughput history's samples.
