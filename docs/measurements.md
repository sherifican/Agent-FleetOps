# Measured on two boxes

This page is a part of the [README](../README.md#measured-on-two-boxes), moved here in the same words. Only the links were adjusted.

**What you'd actually need to reproduce this.** The tier that matters is VRAM, and it is a cliff
rather than a slope — a model either fits or it doesn't:

- **One 16 GB card is not sized from weight files.** On Box A, named models in this band have weight
  files of 5.2–15.6 GB: LFM2.5-8B (5.2), Ornith-9B (5.6), gemma4:12b (7.6), deepseek-r1:14b (9.0),
  LFM2.5-24B (14.5), gemma4:26b-a4b-it-qat (15.6). Do not infer 16 GiB fit or KV-cache headroom from those sizes — the
  third chart is the evidence: a 9 GB file (`deepseek-r1:14b`) occupies **17.0 GiB** loaded. Use the
  CSV's measured loaded footprint at the intended context length. `gemma4:26b-a4b-it-qat` is the
  largest model that I have measured whole on one of these cards: on 2026-12-29 llama-bench held all of
  it there and wrote 117.48 tok/s, with 15,529 MiB of the card in use (the memory is from my run notes,
  not in these files). ollama 0.40.12 put a part of the experts of 5 layers on the CPU there and wrote 76.09 tok/s. The one-card
  label of the August rows was written by hand, and I have no record of the placement behind it. The review leg is re-derived as hardware and roster change (best model
  on the fastest capable GPU, never pinned to one tag). This export does not establish a general
  minimum configuration.
- **The second 16 GB card** is what this dual-5060-Ti box needed for the ~18–23 GB-weight MoEs.
  `qwen3.6:35b-a3b` is 23 GB of weights and occupies **25.1 GiB** loaded (CSV split 13675 / 12025
  MiB). That measured footprint exceeds one 16 GiB card; the third chart plots it. Same two-card
  pattern, different totals: Ornith-35B 11839 / 11323 MiB; GLM-4.7-Flash 11447 / 10789 MiB.
  `qwen3-coder:30b` (18.56 GB), `gemma4:31b-it-qat` (18.85) and `qwen3.8:27b` (17.11) do not fit one
  card either. A single 32 GB card is a different layout. On decode the two-card rows of the sparse
  models land at ~96–157 tok/s, those of the two dense models at ~21–23. With a part on the CPU each of
  them also runs on one card, more slowly ([one card or two](#one-card-or-two)). The other Box A rows of
  the two dense models, at 18–21, have no recorded placement.
- **Correction, 2026-12-29: this page said that `qwen3-coder:30b` and `gemma4:31b-it-qat` ran on one
  card.** They cannot have: a card reports 16,311 MiB, and their files are larger. Nine rows of the log had
  the label `dgpu-a` wrongly. Three now say `both-dgpu`, because their notes record both cards. The
  other six have no device any more: four of `gemma4:31b-it-qat`, one of `qwen3.8:27b` and
  `qwen3-coder:30b` at 35.6 tok/s. Nobody recorded where those runs were placed: on both cards, or with
  a part on the CPU. No speed has changed.
- **Runtime overhead does not scale with weight size.** The third chart's three rows add about 2.2, 8.6
  and 2.8 GiB on top of files of 7.6, 9.0 and 23.94 GB respectively (decimal GB, converted before the
  subtraction; ollama cuts the last one to 23) — the largest file there carries less than half the
  overhead of the 9 GB one. Budget it per model from the log; it is not a percentage.
- **CPU is not the bottleneck** for GPU-resident inference; it matters for loading and for the
  orchestration around the models. System RAM matters more than core count. The throughput runs of
  August were measured with 32 GB, which was adequate but not generous once several services and a browser
  were running alongside; this box now has 64 GB, and everything measured from 2026-09-06 on was taken on that.
- Model weights are large. Hundreds of GB of models and working state on the internal NVMe here (not inventoried in this export).
- **Box A is an AM4 board (MSI B550 Tomahawk Max)** feeding one card at **PCIe 4.0 x8** and the
  other at **PCIe 3.0 x4**. Every **box-a** number in the charts was measured through exactly those
  links. The memory behind them is not one configuration: the Box A numbers of August in charts 01–05 come
  from the mismatched 32 GB kit at 2933 MT/s. The power study with chart 06, the Qwen4 runs with charts 07 and 08, and
  the runs of 2026-12-29 and 2026-12-30 (in charts 01, 04, 07, 08 and 11) ran on the matched 64 GB kit at 3200 MT/s (the hardware table gives both, with the 2026-09-06 boundary); the cross-box and
  device-split panels also carry box-b values, which run on that machine's own unified-memory path.
  This log has no x16 or different-platform control, so it cannot say what the links do or do not
  slow, and it cannot call the VRAM cliff the only gate. VRAM is the hard fit/no-fit cliff on this
  log. RAM, serving stack (CUDA vs Vulkan/RADV), and which device the run landed on also move the
  rates.

This operating log now records `box-a` and `box-b`: different vendors, serving stacks, and device
paths. Every CSV row has `box`, `device`, `quant`, `serving_stack`, `quality_score`, `verdict` columns —
many values are blank, because a blank is more honest than a value reconstructed after the fact —
and `n_runs_for_model` so the sample size stays attached to the number. Some rows are single-run.
This is not a controlled cross-vendor benchmark; it is a transparent record for operating decisions,
with its limits visible.

**Best recorded row per model** — each row names **the GPU that measurement actually ran on**,
then quantisation and run count. The text in or beside a bar gives the size of the model file and the memory of the
card or cards of that run, 16 GB, 32 GB or, on the integrated GPU of Box B, the 122 GiB that it shares with the CPU. Where a
part of the file stays in the RAM of the host, the bar says so. For two of the tags I recorded no size. The sizes are in
[`model_file_sizes.csv`](../bench/model_file_sizes.csv). Placement is a property of the run rather than of the model:
ollama packs by free VRAM at load time, so a model small enough for one card may still be split
across two. Measured 2026-08-22 on Box A: `ornith:9b` is 5.6 GB and fits one card comfortably, yet
loaded as 5435 / 5315 MiB across both, while `lfm:8b` at 5.2 GB stayed on a single card.

The bars are 25 of the 27 tags in the operating log, each with its own prompt, serving stack and
run count, so the order of the bars is no ranking of models. The bar of `qwen3.8:27b`, 86.05 tok/s, is a run
with drafting; without it the same file gives about 31 on that card ([why](#drafting)). Three bars are
trials of December 2026: `Agent-Venus-35BA3B` and `IteraCoder-27B-v3`, which I did not adopt, and
`Muse-Glimmer-1.5-30B`, which I keep in reserve. The bar of `Qwen4-35B-A3B` is its
fastest run without multi-token prediction: 93.7 tok/s with the UD-IQ2_XXS quant on both RTX 5060 Ti (n=2).
On the R9700 the best is 89.5 with UD-IQ4_XS (n=3). A yellow line under a
name gives a run of that model on both RTX 5060 Ti and one on a single card, with the same quant and program, where I have
such a pair. The pairs are of 2026-12-29, that of LFM2.5-24B is of 2026-12-30, and the one-card run of Qwen4 is older, of 2026-12-06.
Eight bars are runs of these two days too. A white line under seven of them gives the best result from before 2026-12-29, so nothing
older is lost: 230 for LFM2.5-8B, 135.5 for `qwen3-coder:30b` and 115 for Ornith-35B, for example. LFM2.5-24B has no older run.
The runs of Qwen4 with prediction are faster and stand in chart 08, and its speeds on real tasks stand in
[their own table](#qwen4-on-the-two-boxes), because each has a condition of its own.

![Bar chart of the best recorded decode speed of 25 local models, each with its GPU, quant, run count, file size and the memory of its cards: LFM2.5-8B leads at 307.2 tokens per second on the R9700, LFM2.5-24B follows at 207.8, Qwen4-35B-A3B stands at 93.7, qwen3.8:27b with drafting at 86.05, the bf16 gemma4 31b ends at 3.6; a line under twelve of the names gives a run on both RTX 5060 Ti of Box A and one on a single card, and a line under seven gives the best result from before 2026-12-29](../bench/01_peak_throughput.png)

### One card or two

I ran ten models on one RTX 5060 Ti and on both, nine on 2026-12-29 and LFM2.5-24B on 2026-12-30, with the same file and the same
workload in each pair (128 tokens out, a prompt of 4,096 tokens; llama-bench, llama.cpp b10456, two repetitions). Five of them fit one card. For those the
second card adds little to the writing speed, 1.03 to 1.14 times, and more to reading the prompt, 1.65 to 1.71 times. The other
five do not fit. On one card a part of them ran on the CPU, the smallest part that loaded of those I tried. There both
cards write 1.7 to 3.3 times as fast and read 3.7 to 12.1 times as fast. A desktop was open on the card of the one-card runs.
Charts 07 and 08 compare Qwen4 on one card and on both too, but their runs on one card are older (2026-12-06 and
2026-12-09), and chart 08 has another workload: a code and a prose prompt, 256 tokens out. The log also has five models on one card and on both with ollama 0.40.12.
One of them, `qwen3.6:35b-a3b`, is not in this chart: this build of llama.cpp did not load ollama's file of it.
This chart (llama.cpp b10456) and charts 07 and 08 (b12997) come from two builds, so do not compare a speed of one with a speed of the other.
The two cards have unequal links, PCIe 4.0 x8 and 3.0 x4, and the runs on one card used the one with 3.0 x4. I have not measured what that costs a model that is split over both.

![Ten models on one RTX 5060 Ti and on both, writing and prompt speed: gemma4 12b, gemma4 26b, LFM2.5-8B, LFM2.5-24B and Ornith-9B fit one card and write at nearly the same speed on two; qwen3-coder 30b goes from 75.7 to 156.6 tokens per second, qwen3.8 27b from 9.8 to 22.6 and gemma4 31b from 6.4 to 21.1](../bench/11_one_card_or_two.png)

**Before / after.** Seven A/B pairs, grouped by what actually changed between the two runs: the model, a flag on one
model, or the device it landed on. The deltas below are the ones the chart already shows. The first two groups hold the
rest constant as far as the log says; where the `gemma4:31b-it-qat` runs were placed is not recorded. The device row does
not, and I say below what else changed. The pairs of Qwen4 with prediction off and on are not among them; they have
chart 08 to themselves.

Model-swap (30.7B dense → 25.2B MoE): **+376.2%** / **+373.7%** / **+295.1%** tok/s on 18-issue
corroborate (21 → 100), the 9.3K-tok artifact (19 → 90), and the 5-seeded-bug review (20.4 → 80.6).
Group mean **+348.3%**. Seeded-bug recall on the two sets the chart labels: 18/18 vs 16/18 and 5/5 vs
4/5; the long-artifact row is quality parity. Auditor wall-clock on the 5-bug set: 41.2s → 20.5s.

Same-model tuning, three rows: **+13.1%** speculative decoding on qwen3-coder:30b (95.6 → 108.1
tok/s, n=2, same prompt), and **−1.4%** and **−5.6%** on llama.cpp `pp2048` prefill (stock vs
MoE-offload accelerator, -ngl 8 and 24). The first is a decode row and the other two are prompt
processing, so the group has no mean. The claimed offload win did not reproduce. The two red rows
stay red.

The device row is its own group: the same prompt and the same tag on another box. `qwen3.8:27b` runs
21.8 → 74.6 tok/s (**+242.2%**) from two 16 GB cards over PCIe to a single 32 GB card.

**Correction, 2026-12-29.** Until this date I wrote here that nothing about the model or its flags had changed. That was
wrong. The two boxes hold two different files under the tag `qwen3.8:27b`, and the model definition on Box B tells
ollama to draft up to 4 tokens with the MTP head of the file; the definition on Box A does not. I have no log of the
August run. That it drafted is my inference from its speed: AMD gives 640 GB/s as the peak memory bandwidth of this
card, the file has 16.8 GB, and a dense model reads nearly all of it for each token, so I estimate at most about 40
tok/s without drafting. Measured in December without drafting, the same file gave 30.8 tok/s ([chart
09](#drafting); other prompts, another server). So the +242% compares a card, a file and very probably
drafting at once, and I cannot say how much each of them gave. The same holds for **every** comparison of this tag
between the boxes on this page: chart 04, and the dense rows of the power study.

The model-swap group's mean tok/s lift (~4.5×) is larger than that spec-decode lift (~1.13×) by about
4×. The two interventions did not share a task set; that comparison is the chart's group split.

The lane has since been re-derived on newer hardware under the standing rule: the best model on the fastest capable GPU,
thinking on for audit passes. The current pick is a different dense model from the 30.7B replaced above — a dense 27B.
On the same review prompt, same discrete card, measured 2026-08-29 20:31: 58.8 tok/s (dense 27B) vs 62.2 tok/s (25.2B
MoE tagged `26b`), within ~6%, timed with the serving runtime's per-run stats (e.g. `ollama run <tag> --verbose`). The
run count on those CSV rows is blank because it was not recorded. That ~6% is this audit prompt only. The
best decode rows of the log on the same card have the MoE at 109.0 tok/s and the dense model at 86.05 — a different
condition, 1.27×. With reasoning enabled, seeded-bug review on this pair scored 5/5 and the run surfaced seven further
real bugs, at 1.8–4.6× wall time. The 86.05 of the dense model is with drafting, and judging by its speed so is the
58.8: I estimate at most about 40 tok/s without it (see the correction above). The dense model is the slower of the two
on the audit prompt and is the audit pick on that quality result, not on speed. The 31b→26b A/B rows above are the
evidence the routing-swap first rested on; they are a different dense model.

A record that only keeps its wins is not a record.

Three of the pairs are Qwen4-35B-A3B. The UD-IQ4_XS file ran at 57.8 tok/s on one 16 GB card on 2026-12-06, with the
experts of 12 layers on the CPU, and at 93.07 tok/s on both cards on 2026-12-29, with all layers on them: 61.0% more. The
day, the placement and the state of the box differ as well as the number of cards, so this is not the gain from the
second card alone. Drafting with MTP on the R9700 takes UD-Q6_K from 85.1 to
120.9 tok/s on the code prompt (+42.1%) and from 84.9 to 104.4 on the prose prompt (+23.0%).

![Ten before and after pairs in tokens per second: three model swaps gained 295 to 376 percent, a move to one 32 GB card, with another file and very probably drafting, 242 percent, Qwen4 on both 16 GB cards instead of one, on another day and with another placement, 61 percent, speculative decoding 13 percent for qwen3-coder and 42 and 23 percent for Qwen4 on code and on prose, and two offload builds lost 1.4 and 5.6 percent](../bench/02_before_after.png)

**Weights vs VRAM actually occupied.** Runtime footprint does not scale with weight size —
`deepseek-r1:14b` occupies **2.0×** its 9 GB of weights once loaded, while `qwen3.6:35b-a3b`
occupies **1.1× to 1.2×** its 23 GB. Sizing VRAM from model size alone goes badly wrong on the small model.
The file sizes are decimal GB as ollama lists them, the memory is GiB, and the ratios compare the two in
one unit. The larger file has a range because ollama cuts a size from 10 GB on to whole GB.
This panel is box-a-only. The first three models are from one ollama bake-off. The fourth, Qwen4 UD-IQ4_XS, goes the
other way: its file has 32.04 GB (29.84 GiB), and it took 20.79 GiB on the two cards. It runs on llama.cpp and leaves its
n-gram table, 10.73 GiB, in host RAM on purpose. So size the cards for this model without the table, and the RAM with it.
The 20.79 GiB is the peak of both whole cards at a context of 32,768 tokens, with a desktop session on one of them; the
[context table](#qwen4-on-the-two-boxes) has the other contexts.

![Weights on disk against VRAM occupied for four models on Box A: qwen3.6:35b-a3b 23 GB against 25.1 GiB, deepseek-r1:14b 9 GB against 17 GiB, gemma4:12b 7.6 GB against 9.3 GiB, Qwen4-35B-A3B UD-IQ4_XS 32.04 GB against 20.79 GiB, because its n-gram table stays in host RAM](../bench/03_weights_vs_vram.png)

**Cross-box.** The headline comparison places identical model tags on Box A and Box B. The bars do not turn differing
stacks into a controlled benchmark. Box A has three bars for each model. The yellow bar is a run on both cards of
2026-12-29, with ollama 0.40.12 and all layers on the two GPUs. The green bar is the same requests on one card that day,
where a part of each of the four models was on the CPU. The grey bar is a run of August 2026. Of the grey ones only `gemma4:26b-a4b-it-qat` has a device in the log, one card. The files of
the other three do not fit one card, and the placement of these runs was not recorded. The 35.6 of `qwen3-coder:30b` is
one run. One day earlier the same tag gave 128.1 there on both cards, also with ollama, so this pair does not show that
Box B is faster. Against both cards of Box A, Box B is behind on the two sparse models, 105.2 to 109.48 and 111.7 to
135.4, and ahead on the two dense ones, 28.25 to 21.4 and 46.0 to 22.48. The runs of Box B are four months older, with
an older ollama and other prompts. The tag `qwen3.8:27b` stands for two different files, and only
the one on Box B is set to draft (see the correction above), so its pair says little about the cards. I have not
compared the files of the other three pairs. `Muse-Glimmer-1.5-30B` also ran on both boxes, 34.61 tok/s on Box B and
11.53 on Box A. It is not in the chart, because a part of the model was on the CPU on Box A. Qwen4 has no
ollama pair, so it is in the lower part of the picture. The pair of `gemma4:26b-a4b-it-qat` in this chart is about ollama, not about the card:
ollama put a part of the model on the CPU on one card. With llama-bench it fits one card, and the second card adds 6% ([chart 11](#one-card-or-two)).

The lower part of the picture has the two LFM2.5 models and Qwen4, each time the same file on one RTX 5060 Ti, on both and on
the R9700. The LFM2.5 models first (llama-bench, 2026-12-29 and 2026-12-30, two repetitions). The R9700 writes fastest: 307.2 tok/s with the 8B model and 207.8 with
the 24B one, against 286.6 and 185.8 on both cards of Box A and 250.5 and 174.9 on one. Both cards of Box A read a prompt
fastest: 13,654 and 6,038 tok/s, against 8,895 and 4,534 on the R9700 and 8,261 and 3,606 on one card. Box A ran llama.cpp
b10456 over CUDA and Box B b10656 over Vulkan, so these are speeds of the two setups and not of the cards alone.

Qwen4 UD-IQ4_XS ran on llama.cpp b12997 in all three places. Both cards of Box A and the R9700 are close when it writes, 93.07 and
89.52 tok/s, and the R9700 reads a prompt faster, 3,690 against 3,026. One card of Box A gives 57.8 and 382: the model does not fit
it, and the experts of 12 layers are on the CPU. The runs on one card are from 2026-12-06 and those on both from 2026-12-29, so
read the difference as one between two setups. The picture rounds these speeds to whole numbers. With decimals, chart 02 has the
writing speeds of one card and of both, and chart 05 that of the R9700.

![Generation speed of four model tags on Box A and on Box B, with run counts: both cards of Box A lead on the two sparse models, 109.48 against 105.2 for gemma4 26b and 135.4 against 111.7 for qwen3-coder, and Box B leads on the two dense ones; one card of Box A with a part of the model on the CPU gives 76.09, 5.19, 66.92 and 9.88; of the August runs on Box A the log names a device for gemma4 26b only; the 46.0 against 21.2 of qwen3.8 27b is two different files, one of them set to draft. Below, the two LFM2.5 models, Box A on llama.cpp b10456 with CUDA, Box B on b10656 with Vulkan: the R9700 writes fastest, 307 and 208 tokens per second against 287 and 186 on both cards of Box A, and both cards read a prompt fastest, 13,654 and 6,038 against 8,895 and 4,534; Qwen4 UD-IQ4_XS writes 93 on both cards, 90 on the R9700 and 58 on one card with the experts of 12 layers on the CPU, and reads a prompt at 3,026, 3,690 and 382](../bench/04_cross_box.png)

**Box B, its card against its processor graphics.** Four models, each measured on both of Box B's GPUs in one sitting by the same harness — same
prompt, context pinned on both devices, model unloaded in between so the second reading cannot silently reuse the first
device. Each bar states its sample size. Both bars of `qwen3.8:27b` are the same file with the same settings.

Qwen4 was measured on the same two GPUs months later with another tool, so it has a picture of its own below them. Four quants are
1.65 to 1.79 times as fast on the discrete GPU, much like the two sparse models above. Q8_0 is only 1.08 times as fast there: it
does not fit the card whole, and the experts of 8 layers are on the CPU.

![Decode speed of four models on the discrete and on the integrated GPU of Box B, two repetitions each: the two sparse models are 1.63 times as fast on the discrete GPU, the two dense ones 2.30 and 2.36 times; below, Qwen4-35B-A3B with llama-bench, three repetitions: four quants are 1.65 to 1.79 times as fast on the discrete GPU, and Q8_0, which does not fit it whole, 1.08 times](../bench/05_device_split.png)

`bench/device_split_bench.py` is the written-down method for those eight cells — the originals came from an ad-hoc command on the second box, and this file is that protocol recorded so the comparison can be re-run rather than taken on trust. It drives one model onto each GPU through `options.main_gpu`, discards a warm-up so model-load time is not counted as decode rate, and **asks the runtime to unload between devices** — without that, the second request quietly reuses the copy already resident on the first device and the run reports that device twice, which is the exact failure the benchmark exists to detect. ⚠ **That unload is requested, not verified:** `unload()` runs `ollama stop` with `capture_output=True` and never inspects its return code, and `one_rep()` asks for `options.main_gpu` without observing where the model actually ended up. If a stop fails silently, both bars can measure the same device — the failure this method is meant to prevent. Check the unload, or confirm residency per device, before trusting a fresh run.

`bench/make_charts.py` regenerates all eleven images from the CSVs in `bench/`, and **fails closed** before rendering:
exit 1 on chart/data disagreement or invalid power-study, Qwen4, drafting or model-trial data, exit 2 when a source CSV
is absent — unverifiable is not the same as clean. Panel 10, the [model trials](#models-tried-in-december-2026), comes
from `bench/model_trials.csv` alone. Panel 11 needs four rows for each of its models, from one card and from both, with the
same program, quant, run count and workload, and each of them has to say where the model was. The same holds for the pairs in
chart 01.

### Power before tuning: stock measurements, undervolt pending

I wanted to know whether undervolting could make inference faster, cooler and quieter than stock or overclocking, and whether MoE and dense models would respond differently. I measured stock first. **I have not applied an undervolt, and I have neither tried nor planned an overclock.**

I used [`gpu_bench.py`](../bench/gpu_bench.py), stdlib Python against ollama's generate API, with `think:false`, temperature 0 and seed 0. Each short test has **n=5 after one discarded warm-up**; throughput is the median. The retained runs report 65 prompt tokens for decode and 8796–8799 for the nominal 8k prefill (77 and 8809 with Qwen4, whose runs came later and have their own table below). A per-run nonce was added after a repeated prompt was served from cache at 109k tok/s. That run was discarded before the retained set, so it is not among the published records; the fix it forced is. I sampled telemetry at 1 Hz; median power and clock statistics use active samples only (GPU utilization ≥10%), while maximum power and temperature use the entire request window. Hashes cover thinking plus response. Nonced prefill has no hash comparison, not a passing correctness check.

I ran `gemma4:26b-a4b-it-qat` (MoE, 25.2B total / 4B active, QAT) and `qwen3.8:27b` (dense, Q4-class) on both boxes using ollama 0.33.2. Both Box A cards carried each model over CUDA. Box B used discrete-card-pinned aliases over Vulkan (RADV GFX1201), not ROCm, not CUDA: discrete R9700 on PCIe x4 Gen4 (oculink — the cable is limited to four lanes), not the iGPU unified-memory path. Its integrated GPU was excluded. These are operating measurements from different devices and stacks, not a controlled vendor comparison.

Box A's memory changed before this study: it now carries 4 × 16 GB at 3200 MT/s (64 GB) where the
throughput charts above were measured on a mismatched 4 × 8 GB kit running at 2933 MT/s (32 GB). Every Box A
measurement dated 2026-09-06 or later, this study included, is on the 64 GB configuration. On 2026-12-29 I
ran nine of the older models again on the new memory (chart 11), but not the rest of the older log, so do not read a difference between this section and
chart 01 as an effect of anything I changed on the GPUs.

The dense model of this study is not one file. `qwen3.8:27b` on Box A and on Box B are two different files, and only the
one on Box B is set to draft with its MTP head (found on 2026-12-29). I have no server log of that day, but 53.5 tok/s
is above the 40 or so that I estimate for this card without drafting. So the dense decode rates of the two boxes, 23.0
and 53.5 tok/s, do not compare the cards, and the watts of the dense decode on Box B are very probably watts with
drafting. Each box against itself, which is what the study is for, is not affected.

**Box A: 2 × RTX 5060 Ti 16 GB, stock, 2026-09-06.** Watts below are the **sum of both cards**, each capped at 180 W. Rates are tok/s; clock is MHz; temperature is the maximum reported GPU temperature.

| Configuration / requested generation cap | n | Prompt median | Generation median | W median / max | Max °C | Clock median / min | Hashes |
|---|---:|---:|---:|---:|---:|---:|---|
| MoE decode / 256 | 5 | 2114 | 106.4 | 146 / 149 | 53 | 2790 / 2752 | 5/5 identical |
| Dense decode / 256 | 5 | 350 | 23.0 | 190 / 196 | 69 | 2782 / 2745 | 5/5 identical |
| Dense prefill 8k / 32 | 5 | 1294 | 22.2 | 307 / 328 | 84 | 2745 / 2677 | n/a: nonce |
| MoE prefill 8k / 32 | 5 | 4214 | 87.2 | 187 / 250 | 76 | 2767 / 2700 | n/a: nonce |

I recorded `clocks_event_reasons=0x0` in every Box A sample across these configurations. Dense 8k prefill was the nearest to its limits: maximum per-card draw 165 W against 180 W, maximum temperature 84 °C and fans reaching 100% (n=5). I saw no reported throttle reason in this sweep; that is not a claim about every possible workload. **I will leave Box A unchanged.**

**Box B: Radeon AI PRO R9700 32 GB, stock, 2026-09-06, Vulkan (RADV GFX1201), not ROCm.** Watts are discrete-board power against a 300 W cap. Temperatures are **junction** readings, not directly comparable to Box A's GPU temperature. Rates are tok/s; clock is MHz.

| Configuration / requested generation cap | n | Prompt median | Generation median | W median / max | Max junction °C | Clock median / min | Hashes |
|---|---:|---:|---:|---:|---:|---:|---|
| MoE decode / 256 | 5 | 1921 | 110.0 | 227 / 231 | 52 | 3394 / 3259 | 5/5 identical |
| Dense decode / 256 | 5 | 466 | 53.5 | 300 / 304 | 73 | 2751 / 2541 | 5/5 identical |
| Dense prefill 8k / 32 | 5 | 880 | 70.7 | 299 / 303 | 87 | 2655 / 2154 | n/a: nonce |
| MoE prefill 8k / 32 | 5 | 3385 | 101.1 | 287 / 300 | 82 | 2850 / 1603 | n/a: nonce |
| Dense decode, 15-minute sustain / 512 | 107 | 426 | 48.5 | 299 / 316 | 87 | 2656 / 519 | 107/107 identical |

In that Box B sustain run (n=107 requests), first-minute decode was 48.61 tok/s at 2684 MHz and last-minute decode 48.49 tok/s at 2656 MHz. Junction temperature peaked at 87 °C; memory temperature reached 88 °C, and the recorded maximum fan speed was 3273 rpm. The original summary took the maximum over all sensors and called it 88 °C; I keep the junction and memory readings separate here. I saw essentially flat first-to-last-minute throughput over those 15 minutes. The sustain requested up to 512 generated tokens and returned 398 in each retained request, versus 256 in each short decode request. It used longer generations than the short decode test, so I do not call their different medians thermal droop. Repeated hashes establish output repeatability for this prompt, not general model accuracy.

On the evening of 2026-09-06 I rebooted Box B with `amdgpu.ppfeaturemask=0xfff7ffff`, adding only the overdrive bit `0x4000` to the previous `0xfff7bfff`. This exposed `pp_od_clk_voltage`: `OD_VDDGFX_OFFSET` stayed at **0 mV** (available range −200..0), and `OD_SCLK_OFFSET` stayed at **0 MHz** (−500..+1000). The reported maximum cap rose from 300 to 330 W; the applied cap stayed **300 W**. The kernel logged “Overdrive is enabled.” I changed access to the controls, not voltage, clocks or the applied power cap.

My Box B dense-decode parity check after that reboot (n=3, 256 generated tokens per run) recorded **54.1 tok/s (53.9–54.1)**, prompt median 444 tok/s, 299 W median / 308 W maximum and clock 2790 MHz median / 2496 minimum, with maximum junction temperature **63 °C**. All 3/3 golden hashes were identical to stock. That is consistent with retained stock behavior in this check; it is not an undervolt gain or a statistical equivalence test.

**Box B with Qwen4, stock, 2026-12-30.** I ran the same two workloads with `qwen4:35b-a3b-q4_K_M` (MoE, 35B total / 3B active), the whole model on the discrete card, the voltage offset at 0 mV and the cap at 300 W. Two things differ from the September table: the server is ollama 0.40.21 over the same Vulkan driver, and **drafting was on**. The model definition allows up to 4 drafted tokens from the MTP head in the file, and the server log shows drafting in these runs. So this is not a like-for-like comparison with `gemma4:26b-a4b-it-qat`, which ran without a draft.

| Configuration / requested generation cap | n | Prompt median | Generation median | W median / max | Max junction °C | Clock median / min | Hashes |
|---|---:|---:|---:|---:|---:|---:|---|
| Qwen4 MoE decode / 256 | 5 | 960 | 86.9 | 217 / 221 | 53 | 3209 / 2917 | 5/5 identical |
| Qwen4 MoE prefill 8k / 32 | 5 | 3036 | 87.7 | 284 / 330 | 71 | 2854 / 2571 | n/a: nonce |

Two of the 1 Hz readings in this telemetry file are above the 300 W cap, 302 W and 330 W; I keep them rather than clip them. I have not run Qwen4 through this study on Box A.

**My reading of the September runs, not a tuning result:** batch-1 decode is expected to be memory-bandwidth-bound, while long-prompt prefill is more compute-bound. MoE decode touches fewer active bytes per token, so I expect less sensitivity to core voltage and clock than dense. The stock data makes dense work on Box B the useful candidate: dense decode sat at 300 W median versus MoE decode at 227 W (n=5 each), and its long prefills approached the cap. MoE prefill's 287 W median / 300 W maximum (n=5) does not establish that it was continuously cap-bound. The sustained dense run reached 87 °C junction and 88 °C memory, with essentially flat first-to-last-minute throughput.

**My expectation, without undervolt samples:** I expect little or no speed change on Box A. On Box B, a voltage offset at the same 300 W cap might retain speed with less heat and fan demand, or help a workload constrained by that cap. No acoustic measurements were taken. A speed benefit needs a binding limit; even an efficiency benefit needs power draw to reduce. This is not evidence for a fleet speed upgrade.

My planned Box B ladder is −60/−80/−100/−120 mV at 300 W, with greedy golden-output checks, kernel-log monitoring, a junction-temperature abort rule and a long hot run before accepting a setting. Silent output corruption matters even when nothing crashes. A lower power-cap arm is only a possibility; neither arm has run. Box A stays stock.

![Stock decode and prefill speeds of a sparse and a dense model on both boxes and of Qwen4 on Box B, ten bars with n=5 each. The two Qwen4 bars are from 2026-12-30, on ollama 0.40.21 with MTP drafting on. Undervolt not yet measured](../bench/06_undervolt_vs_stock.png)

Chart 06 reads `bench/power_undervolt.csv`: one panel per box, with separate decode and prefill facets and sample sizes on every bar. Today it shows ten stock bars, two of them Qwen4 on Box B from 2026-12-30, on ollama 0.40.21 and with drafting from the MTP head of its file on, and “undervolt: not yet measured”; Box A is marked “stock only; no tuning planned.” I keep the sustain and post-reboot parity rows in the CSV, outside the plot. Actual comparison bars require measured ladder rows with setting-specific correctness and hot-run acceptance evidence.

I list the six instrument defects exposed by running the harness in [bench/README.md](../bench/README.md#power-and-undervolt).

### Qwen4 on the two boxes

In December 2026 I put `Qwen4-35B-A3B`, a sparse model with about 3B active parameters, through the
questions I ask before a model gets work here: how fast it is, what fits, what it can do beside my
other local models and beside cloud models, and what I then use it for. **These are operating
measurements, not a benchmark.** Every task below ran once unless the text gives a count, the two boxes
differ in vendor, memory and backend, and the serving stack differs even inside one box.

Three terms: a **quant** is one compressed version of the model's weights. The **iGPU** is the graphics unit
inside the processor of Box B, which shares the system memory. **Layers on the CPU** means that the expert parts
of that many layers stay in system memory and are computed by the processor, because the graphics card is full.

**Why Box A has rows for one card and for both.** Box A has two RTX 5060 Ti. One of them dropped off the bus four times
in September while models ran, so I kept it out of use from 2026-09-23 to 2026-12-29. The Qwen4 runs of early December
are therefore from one card with 16 GB, with part of the model on the CPU for all but the smallest quant. On 2026-12-29
I ran the same program with the same settings on both cards and put the results beside the old ones. No card failed in
these runs. I have not found the cause of the drops, and one afternoon does not show that they are over.

**Speed by quant and device.** The file grows from 32.0 GB to 51.0 GB between UD-IQ4_XS and UD-Q6_K, and
decode falls by 9% on the R9700 and by 11% on the iGPU. The settings with experts on the CPU read their
prompt far more slowly: Q8_0 with the experts of 8 layers on the CPU reads a prompt at 449 tok/s on the R9700,
where the quants that fit read at 3,385 to 3,690. The iGPU holds Q8_0 whole and reads it at 1,272. On one
16 GB card UD-IQ4_XS needs the experts of at least 12 layers on the CPU: of the numbers I tried, 12 was the
lowest that ran (57.8 tok/s decode, 382 tok/s prompt). With 14, 16 and 20 it ran too, slower on both counts;
with 8 or 10 it runs out of memory. Each of these is one llama-bench run of three repetitions
on Box B and two on Box A. Box B was idle before the runs, and for UD-Q4_K_M I have no record of that.
Box A was quiet for UD-IQ4_XS, except in the failed try with 8 layers (that one is from my run notes, not in
these files); for UD-IQ2_XXS no quiet box is recorded. In the runs of 2026-12-29 a desktop session was on one of the cards.

**What the second card brings.** Both cards of Box A together hold all layers of UD-IQ4_XS; its n-gram table stays in the
host's RAM, as it does on one card. It decodes at 93.07 tok/s and reads a prompt of 4,096 tokens at 3,026 (2026-12-29),
against 57.8 and 382 on one card with the experts of 12 layers on the CPU (2026-12-06). UD-IQ2_XXS fits on one card, and
there the second one changes little: 93.67 against 86.59 tok/s decode, 2,805 against 2,598 prompt. I also repeated the runs on one card that day, and the picture is the same: 63.64 and 393 for UD-IQ4_XS, 89.13 and 2,612 for
UD-IQ2_XXS (from my run notes, not in these files). So with this workload the second card helped much for the quant
that does not fit one card, and little for the one that does.

![Two panels of Qwen4 speed against file size in four places. Decode: the R9700 stays between 81.5 and 89.5 tokens per second from IQ4_XS to Q6_K, the iGPU between 48.3 and 54.3, one RTX 5060 Ti reaches 86.6 with IQ2_XXS and 57.8 with IQ4_XS, both RTX 5060 Ti together 93.7 and 93.1. Prompt processing: about 3,400 to 3,700 on the R9700, about 1,200 to 1,300 on the iGPU, 2,805 and 3,026 on both RTX 5060 Ti, and only 382 and 449 where experts run on the CPU](../bench/07_qwen4_variants.png)

**Multi-token prediction (MTP)**, where the model drafts its next tokens itself. On the R9700 it makes the code prompt
1.39× to 1.42× as fast and the prose prompt 1.14× to 1.25×; on the iGPU the factors are 1.42× and 1.18×. On the R9700
the model kept 71% to 72% of its drafts on code and 46% to 57% on prose; two prompts do not show whether that is why
prose gains less. On one card of Box A, MTP ran only with the experts of 15 or 16 layers on the CPU, and without it 13 were enough.
Against the best setting without it, the gain there is 26% on code and 6% on prose. That card was not quiet: a desktop
session held about 1.1 GB of it, and 12 layers on the CPU, which fit on a quiet card, did not fit. On both cards all layers of UD-IQ4_XS fit with MTP: 137.1 tok/s
against 90.8 on code and 121.2 against 92.2 on prose, 1.51× and 1.31×, with 72% and 56% of the drafts kept. **MTP changes the
text of the answer, at temperature 0 too, and I have not measured whether it changes the quality.** I leave it off for
work. One code prompt and one prose prompt are the whole sample. A newer file for the prediction, on four prompts, is
under [drafting](#drafting).

![Bar chart of Qwen4 with multi-token prediction off and on, for a code prompt and a prose prompt. R9700: about 86 off, 120 to 121 on for code and 99 to 108 on for prose. iGPU: 46 off, 65.4 and 54.4 on. One RTX 5060 Ti: 56.7 and 56.6 off with 13 layers on the CPU, where prediction does not fit; best with prediction 71.2 and 60.1. Both RTX 5060 Ti: 90.8 and 92.2 off, 137.1 and 121.2 on](../bench/08_qwen4_mtp.png)

**Context that fits.** One request per row with a filler prompt, 2026-12-06, 2026-12-09 for the longest on Box B, and
2026-12-29 for both cards of Box A. In the longest on Box B the model also recalled 3 of 3 planted facts. The memory of
both cards is their sum, with the desktop session in it. With a prompt of only 6 tokens the R9700
decoded at 64.9 tok/s at a context of 65,536 and at 66.5 at 131,072. I have no such run at a smaller context, so
these two do not show what a large context costs.

| Where and quant | Layers with experts on the CPU | Context | Prompt tokens | Prompt tok/s | Decode tok/s | GPU memory |
|---|---:|---:|---:|---:|---:|---|
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 12 | 16,384 | 14,011 | 1,013.6 | 56.2 | 15.17 GiB |
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 12 | 32,768 | out of memory | | | |
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 14 | 32,768 | 30,011 | 923.2 | 52.4 | 14.76 GiB |
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 12 | 65,536 | out of memory | | | |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 32,768 | 14,011 | 3,638.2 | 86.1 | not recorded |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 32,768 | 30,011 | 3,641.6 | 86.3 | 20.79 GiB |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 65,536 | 60,011 | 3,580.1 | 78.6 | 21.86 GiB |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 131,072 | 125,011 | 3,332.4 | 71.2 | 24.01 GiB |
| Box B, R9700, UD-Q6_K | 0 | 16,384 | 14,011 | 3,538.3 | 77.2 | not recorded |
| Box B, R9700, UD-Q6_K | 0 | 32,768 | 30,011 | 3,407.2 | 75.6 | 29.29 GB |
| Box B, R9700, UD-Q6_K | 0 | 65,536 | 60,011 | 3,076.4 | 62.6 | 30.33 GB |
| Box B, R9700, UD-Q6_K | 0 | 131,072 | 125,756 | 1,965.7 | 61.1 | 32.33 GB when loaded |
| Box B, iGPU, Q8_0 | 0 | 32,768 | 30,011 | 1,117.2 | 42.0 | not recorded |
| Box B, iGPU, Q8_0 | 0 | 65,536 | 60,011 | 948.5 | 38.9 | not recorded |

**What it can do: eight small tasks, one pass each** (2026-12-09, no tools; the local models with thinking off and at
temperature 0, the cloud models through their own command-line tools, where the temperature is not recorded). The
local quants were q4_K_M for qwen3.8 and qwen3.6 and q4_0 for gemma4, on ollama; Qwen4 ran on llama-server. GPT-6.2
Sol and Grok 4.7 ran at high effort, Claude Fable 5.2 at low. This is a table and not a chart, because most
columns are too small or too full to compare models on. The order of the rows is no ranking, and there is no total.

The rules below the table turn some of the counts into a word. **Such a word is what my scoring rule gives for one
scenario, and no verdict on a model.**

| Model | Code from a spec | Fix a reported fault | Check claims | Action items to JSON | Find seeded bugs | Long document | Word problems | Format rules |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen4-35B-A3B UD-Q6_K, Box B | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 5/6 | 6/8 |
| Qwen4-35B-A3B UD-IQ4_XS, Box A | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 6/6 | 6/8 |
| qwen3.8:27b, Box B | 91/91 | 29/29 | 23/23 | 65/72 | 5/6 | 9/10 | 6/6 | 7/8 |
| qwen3.6:35b-a3b, Box A | 91/91 | 29/29 | 23/23 | 64/72 | 4/6 | 10/10 | 6/6 | 6/8 |
| gemma4:26b-a4b-it-qat, Box A | 91/91 | 29/29 | 22/23 | 62/72 | 5/6 | 10/10 | 6/6 | 6/8 |
| GPT-6.2 Sol, cloud | 91/91 | 29/29 | 23/23 | 36 counted in the 1 valid session of 2; 72 planned | 6/6 | 10/10 | 6/6 | 8/8 |
| Grok 4.7, cloud | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 6/6 | 7/8 |
| Claude Fable 5.2 (low effort), cloud | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 6/6 | 8/8 |

**Where Qwen4 lost in this table.** Format rules: both quants kept 6 of 8, as did qwen3.6:35b-a3b and
gemma4:26b-a4b-it-qat; qwen3.8:27b and Grok 4.7 kept 7, GPT-6.2 Sol and Claude Fable 5.2 all 8. Word problems:
UD-Q6_K solved 5 of 6 and every other row 6.

I fixed the rules for a word before the runs. The last four columns carry counts only, and so does
"check claims", whose 23 items are one below the floor of 24. For the other three the rules give these words:

- **Action items to JSON** is the only task where the rule gives better or worse. Qwen4 has 8 items of 72 more
  than qwen3.6:35b-a3b and 10 more than gemma4:26b-a4b-it-qat, which the rule calls "better"; 7 more than
  qwen3.8:27b, "close to equivalent (ahead)"; and as many as Grok 4.7 and Claude Fable 5.2, "equivalent (within
  two items)". The two sessions of the task read the same message, so this is one scenario scored twice.
- **Code from a spec** is "equivalent (within two items)" for every pair, and **fix a reported fault** is
  "inconclusive" for every pair. Every model in the table is at the maximum of both, so that says something about the
  tasks and not that the models are equal.
- **GPT-6.2 Sol has no word for the action items.** One of its two sessions called a tool, which the rules
  did not allow, so its 36 come from the other session alone and cannot be read against the 72 of the others.
- **Gemini 4 Carbon is left out.** It ran the same tasks, but 10 of its 13 sessions left no trace that shows
  whether it used a tool, so I withhold every comparison with it.

**Where it lost outside this table.** Editing a small repository through an agent, six edits with hidden tests: both
Qwen4 quants got 3 of 6 edits through, qwen3.8:27b got 4 of 6. Of the 95 hidden cases UD-Q6_K passed 85, UD-IQ4_XS 75
and qwen3.8:27b 92. (2026-12-09, through aider, thinking off, temperature 0; Qwen4 on llama-server, qwen3.8:27b as
q4_K_M on ollama.) With parallel tool calls allowed, UD-Q6_K finished 6 of 7 tool-call chains, because it made two
calls where the task allows one; with them off in a rerun of that one chain, it finished 7 of 7. qwen3.8:27b
finished 7 of 7 without that switch.

**One hard function, with and without a tool to test it.** The task is a matcher for version ranges with
48 hidden cases. The one-shot column ran at temperature 0 and the seeds at 0.7, all with thinking off. Qwen4 and
qwen3.8:27b (q4_K_M) ran on llama-server, qwen3.6:35b-a3b (q4_K_M) on ollama. The seeds show how far one run can
be from the next, which is the best warning about every single-pass count above.

| Model | One shot, no tool | Test tool, seed 1 | Seed 2 | Seed 3 |
|---|---:|---:|---:|---:|
| Qwen4-35B-A3B UD-Q6_K, Box B | 30 | 39 | 48 | 47 |
| Qwen4-35B-A3B UD-IQ4_XS, Box A | 47 | 47 | 48 | 43 |
| qwen3.8:27b, Box B | 30 | 48 | 19 | 0 |
| qwen3.6:35b-a3b, Box A | not recorded | 14 | 45 | 28 |

The 0 is a run that printed a tool call where the code was due. GPT-6.2 Sol and Grok 4.7, both at high effort,
got 48 of 48 in one session each, but they could run their code, so they belong beside the tool
columns and not beside the first one. A second function, a text splitter with 50 cases, separated nobody
with the tool: every local run got 50. Without it qwen3.6:35b-a3b got 38 and the others 50.

**Speed on those eight tasks**, pooled over the 13 sessions of each model. Decode counts only the time
in which tokens come out; whole request also counts the prompt and the runner. The runtime differs inside
each box, so neither column isolates the model, and the records of 2026-12-09 on Box A name the server and not the card. Quants
and settings are those of the eight tasks. The rows with both cards are from 2026-12-30, the others from 2026-12-09.
On Box A the model was loaded before the first question in all of them.

| Where | Model | Runtime | Decode tok/s | Whole request tok/s |
|---|---|---|---:|---:|
| Box B, R9700 | Qwen4-35B-A3B UD-Q6_K | llama-server | 76.2 | 65.2 |
| Box B, R9700 | qwen3.8:27b | ollama | 79.9 | 58.8 |
| Box A | Qwen4-35B-A3B UD-IQ4_XS, 13 layers on the CPU | llama-server | 53.1 | 30.1 |
| Box A, both RTX 5060 Ti | Qwen4-35B-A3B UD-IQ4_XS, all layers on the GPUs | llama-server | 84.3 | 71.0 |
| Box A | qwen3.6:35b-a3b | ollama | 50.2 | 24.5 |
| Box A, both RTX 5060 Ti | qwen3.6:35b-a3b | ollama | 108.2 | 89.3 |
| Box A | gemma4:26b-a4b-it-qat | ollama | 68.3 | 47.8 |
| Box A, both RTX 5060 Ti | gemma4:26b-a4b-it-qat | ollama | 101.9 | 87.1 |

On both cards the whole request ran at 71.0 tok/s against 30.1 for Qwen4, 89.3 against 24.5 for qwen3.6:35b-a3b
and 87.1 against 47.8 for gemma4:26b-a4b-it-qat. Three weeks lie between the two sets of runs, the older records name no
card, and Qwen4 had the experts of 13 layers on the CPU then, so the difference is that of the two setups and not of the
second card alone. The answers are not the same texts either: read these as speeds only.

On the R9700, Qwen4 decodes at 76.2 tok/s against 79.9 for the dense qwen3.8:27b, and its whole request runs at 65.2
against 58.8: behind on one count, ahead on the other, on two different runtimes. ollama drafted for the dense model
there and Qwen4 ran without prediction. In another test, without drafting on either side and with many turns, seven
tool-call chains took 125.9 s with UD-Q6_K and 300.9 s with qwen3.8:27b, on the same card and the same llama.cpp build,
though with a different quant (q4_K_M; sums of mean times, 3 repeats, 2026-12-07). The UD-Q6_K sum takes the chain that
did not finish from its rerun with parallel calls off.

UD-IQ4_XS ran the same seven chains on Box A, with parallel calls off:

| Date | Cards | Experts on the CPU | One pass |
|---|---|---|---:|
| 2026-12-30 | both RTX 5060 Ti | none | 122.4 s |
| 2026-12-30 | one RTX 5060 Ti | 12 layers | 173.9 s |
| 2026-12-07 | one RTX 5060 Ti | 12 layers | 287.0 s |

All 21 chains of each run finished. The two runs of 2026-12-30 are the comparison to use: the second card, which also
takes the 12 layers off the CPU, saved 51.5 s of 173.9. The one-card run of 2026-12-07 had the same layer split,
context size and task settings, but it used the other card, which also drives the desktop, and it took 113.1 s longer.
I did not find out why, so I don't count that difference as a gain from the second card.

**What I use it for.** Thinking off, MTP off, no tools:

- **UD-Q6_K on the R9700** is my first choice for reading supplied text: extraction, questions about a
  document, checking claims against a source. It also drafts code in batches where a test decides.
- **UD-IQ4_XS on one 16 GB card** takes the overflow of the same work. Its server starts with the
  experts of 14 layers on the CPU, because 12 leaves no room beside a desktop session (from my notes on the
  server, not in these files).
- **One short code job goes to qwen3.8:27b** unless Qwen4 is already loaded. From an empty card it took 15.3 s
  with qwen3.8:27b on ollama and 20.6 s with Qwen4 on llama-server, both with the files not cached, one run
  each. Loading is most of that: 9.9 s and 13.6 s.
- **Repository edits and everything with tools stay with other models.** qwen3.8:27b was ahead at the
  edits, and I have no production runner that repairs a tool call which was cut off.

No local answer is final here, whichever model wrote it: a cloud model or a test checks it. The counts, speeds
and conditions are in `bench/qwen4_variants.csv`, `bench/qwen4_mtp.csv`, `bench/qwen4_tasks.csv` and
`bench/qwen4_timings.csv`; [bench/README.md](../bench/README.md#qwen4) says how to read them.

### Drafting

Drafting means that something fast guesses the next tokens and the model checks the guesses in one step. The guess comes
from the model's own multi-token head (MTP) or from a separate draft model. Chart 09 has two models on the
R9700, each without drafting and with several drafters, on four prompts, and one of them on Box A as well. One request
ran at a time, at temperature 0 and with thinking off. A cell is the median of six runs, of three or, on Box A, of two; `bench/draft_models.csv` has the lowest and the highest
run as well.

![Decode speed of two models on the R9700 without drafting and with each drafter, on four prompts. Qwen4-35B-A3B: 84.1 to 84.9 tokens per second without, up to 145.4 on code, 112.4 on prose, 164.0 on an edit and 168.4 on JSON with the newer MTP file. qwen3.8:27b: 30.7 to 30.8 without, 87.1 on code with its own head at 4 tokens and 109.0 with DFlash2 at 7. The same tag, but another file, with ollama on one RTX 5060 Ti and a part of the model on the CPU: 5.2 to 5.4 without a draft and 14.1 of 19.9 GB on the card; 13.7 on code, 8.0 on prose, 15.7 on the table and 13.7 on math with its own head at 4 and 12.2 of 19.6 GB on the card](../bench/09_draft_models.png)

**Qwen4-35B-A3B, UD-Q6_K.** The publisher has a separate MTP file of 2026-12-07. Used with up to 3 drafted tokens it is
the fastest setting on all four prompts: 1.22× the built-in head at 2 tokens on code, 1.08× on prose, 1.20× on the edit
and 1.31× on JSON. The built-in head gets slower at 3 tokens, the separate file faster. The file costs about 1.5 GB more
memory on the card than the built-in head. With a context of 32,768 and a prompt of about 27,900 tokens it fits and the
model recalled 3 of 3 planted facts. With a context of 131,072 neither fits beside the model: a part went to system
memory, and a prompt of about 122,000 tokens was not read within the time that I gave it, 15 minutes with the head and
11 to 12 with the file. Without drafting the same prompt was read at about 1,950 tok/s and the answer came at 64 to 68.
I tested no context between these two (memory and long prompts are from my run notes, not in these files).

**qwen3.8:27b, q4_K_M.** The model has an MTP head in its file, and ollama on Box B uses it with up to 4 tokens. The
speeds of this paragraph are from llama-server and not from ollama. There the head at 4 tokens has 1.59× to 3.20× the speed without
drafting. The separate DFlash2 drafter is only 1.02× to 1.05× as fast as the head at the same 3 tokens. At 7 tokens it
beats the head at 4 on code, table and math, by 1.19× to 1.36×, and loses on prose, 0.91×; these two ran on different
days. I first compared DFlash2 with no drafting at all, which made it look far better than it is against what the server
did already. I keep the head.

**qwen3.8:27b on one RTX 5060 Ti.** The file does not fit this card, so ollama 0.40.12 left a part of it on the CPU, and
the two settings differ in more than the draft. Without drafting 14.1 of 19.9 GB were on the card; with the head at 4
tokens, set in the request, it was 12.2 of 19.6 GB. The setting with the head ran at about 2.5 times the speed of the one
without on code, 1.5 times on prose, 3.0 times on the table and 2.7 times on math, with the same prompts as above. It
kept 38% of the drafts on prose and 83% to 100% on the other three. The prompt was read more slowly, at 70% to 76% of the
speed without drafting (from my run notes, not in these files). The prompts were short, and with a long one the slower
reading can cost more than the drafts give; I have not measured that.

**Limits.** Drafting can change the text at temperature 0. With Qwen4 the edit and the JSON came out the same as without
drafting, and the code and the prose did not, with every drafter. With qwen3.8:27b all four texts were the same at 3
tokens; at 4 and at 7 some were not, and on Box A only the prose differed. I did not score the answers. Four prompts for
each model are the whole sample, the
two models had different prompts and contexts, and a server with several requests at once is not measured.

### The boxes

Published so a reader can size their own hardware against the numbers. **Box A is deliberately
mismatched, mainstream, lane-starved hardware** — that is the point, not an apology.

#### Box A — where the original charts were measured

| | |
|---|---|
| **GPU** | 2 × NVIDIA RTX 5060 Ti, **16 GB GDDR7 each (32 GB total)**, one of them kept out of use from 2026-09-23 to 2026-12-29 · Blackwell, compute capability **12.0 (sm_120)** · driver 595.84 (stock power study, 2026-09-06; earlier charts recorded 595.71.05; the runs of 2026-12-29 and 2026-12-30 had 595.112.07), CUDA 13.2 toolkit (one llama.cpp binary in the log was built against 13.3) |
| **CPU** | AMD Ryzen 7 5800XT — 8 cores / 16 threads, rated boost 4.8 GHz (≈4.97 GHz observed under PBO) |
| **Motherboard** | MSI MAG B550 TOMAHAWK MAX WIFI — **AM4**, a mainstream 2020-era board. One GPU runs at **PCIe 4.0 x8**, the other at **PCIe 3.0 x4** (chipset slot). Neither gets a full x16 link. |
| **RAM** | **64 GB DDR4 (60.7 GiB usable) + 8 GB swap — 4 × 16 GB, all four DIMMs running at 3200 MT/s** (`MemTotal 63665876 kB`; `dmidecode` reports Speed and Configured Memory Speed 3200 for every slot, measured 2026-09-07). **This is the configuration for every measurement dated 2026-09-06 or later, which is the power study with chart 06, the Qwen4 runs with charts 07 and 08, one row of `Muse-Glimmer-1.5-30B`, the runs of eleven models on 2026-12-29 (in charts 01, 04, 07, 08 and 11), and those of LFM2.5-24B (charts 01, 04 and 11) and of the eight tasks on 2026-12-30.** Before that it was 32 GB (30 GB usable) as 4 × 8 GB settling at **2933 MT/s**, deliberately mismatched: 3 × DDR4-3200 CL16 single-rank + 1 × DDR4-3000 CL15 dual-rank, so the controller ran below both kits' ratings. **Every Box A row in `bench/local_model_throughput.csv` except those of `Qwen4-35B-A3B`, the one of `Muse-Glimmer-1.5-30B` (2026-12-25) and those dated 2026-12-29 or 2026-12-30, and with them the August share of Box A in charts 01–05, was measured on that older mismatched kit**; the older Box A source rows that carry a date fall between 2026-08-21 and 2026-08-23, all before the memory change; the rest of the older log is undated in the CSV itself. The Qwen4 rows of that file on this box are dated 2026-12-06 (one card) and 2026-12-29 (both cards), the runs of chart 08 2026-12-09 and 2026-12-29, and all ran on the 64 GB kit, which matters for them, and for Muse-Glimmer, because a part of the model runs from host RAM. Box B rows are a different machine and are unaffected by this box's memory. Both configurations are stated because the memory changed between the two sets of numbers. |
| **Storage** | 2 TB internal NVMe for models and working state; 1 TB USB-attached NVMe for backups |
| **OS** | Ubuntu 26.04 LTS, kernel 7.0.0-31-generic |
| **GPU power** | Applied stock limit 180 W per RTX 5060 Ti; both cards remain stock |
| **Serving stack** | ollama 0.33.2 over CUDA (stock power study, 2026-09-06); llama.cpp b12997 over CUDA (Qwen4, 2026-12); llama.cpp b13696 (Muse-Glimmer-1.5-30B, 2026-12-25); llama.cpp b10456 and ollama 0.40.12 (one card against both, 2026-12-29 and 2026-12-30) |

#### Box B — the second box (added 2026-08-22)

| | |
|---|---|
| **APU** | AMD Ryzen AI MAX+ 395 ("Strix Halo") — 32 threads, with integrated **Radeon 8060S** graphics |
| **Discrete GPU** | **AMD Radeon AI PRO R9700** (Navi 48, RDNA 4, `gfx1201`) — **~31.9 GiB** usable VRAM (32624 MiB measured; 32 GB SKU) |
| **iGPU** | Radeon 8060S on **unified memory** — the same pool as system RAM, so "VRAM" is an allocation, not a fixed partition |
| **Memory** | **122 GiB LPDDR5-8000**, shared between CPU and iGPU |
| **Chassis** | GMKtec EVO-X3 mini-PC |
| **Serving stack** | ollama 0.33.2 over **Vulkan (RADV GFX1201)** (previously documented 0.32.15) — *not* ROCm, *not* CUDA; a different kernel path from Box A entirely; ollama 0.40.21 over Vulkan for the Qwen4 power runs (2026-12-30); llama.cpp b12997 over Vulkan for Qwen4, the drafting runs and two December trials, b13696 for Muse-Glimmer-1.5-30B, b10656 for the two LFM2.5 models (2026-12-30); ollama 0.40.12 (2026-12) |
| **dGPU link** | PCIe x4 Gen 4 (oculink)|
| **dGPU power** | Applied board cap **300 W** (default 300 W; minimum 210 W); exposed maximum 330 W after enabling overdrive, previously 300 W |
| **Kernel arg** | `amdgpu.ppfeaturemask=0xfff7ffff`; only overdrive bit `0x4000` added to the previous `0xfff7bfff`; voltage offset 0 mV (range −200..0), clock offset 0 MHz, cap 300 W |
| **OS** | Ubuntu 26.04 LTS, kernel 7.0.0-31-generic (Server Edition) |

Server Edition headless setup allows for the maximum amount of resources can be allocated to compute instead of a desktop. Box A controls Box B over ssh.

**Why the two boxes are not a controlled comparison.** They differ in vendor (NVIDIA/CUDA vs
AMD/Vulkan), memory architecture (discrete VRAM vs a unified pool), and serving stack. A row that is
faster on Box B is not evidence that AMD beats NVIDIA — it is evidence that *this model, at this
quantisation, on this stack* ran at that rate. The value of publishing both is the **shape**: which
models tolerate an iGPU, where the dGPU/iGPU gap actually lands, and which quantisations are worth
keeping. Read the `device` and `serving_stack` columns before comparing any two rows.

**The gap splits by architecture, not by size.** Across the four models measured on both devices,
the ratio lands in two tight groups — and they are not the groups you would guess from parameter
count:

| model | params | experts (GGUF metadata) | dGPU / iGPU |
|---|---|---|---|
| `qwen3-coder:30b` | 30.5B | 128, 8 used | **1.63×** |
| `gemma4:26b-a4b-it-qat` | 25.2B | 128, 8 used | **1.63×** |
| `qwen3.8:27b` | 27.3B | none — dense | **2.30×** |
| `gemma4:31b-it-qat` | 30.7B | none — dense | **2.36×** |

The expert counts are read from each model's GGUF metadata, not inferred from its name. The two sparse models carry the
*same* configuration — 128 experts, 8 used — from different vendors, and land on the same ratio to two decimal places;
both dense models sit near 2.3×. `qwen3.8:27b` is set to draft with its MTP head on both GPUs, so its ratio is very
probably one of drafted speeds.

The likely mechanism is that a sparse model does less arithmetic per token, so it is less punished
by the iGPU's weaker compute, while both architectures pay the same memory-bandwidth penalty — but
that is the explanation the numbers *suggest*, not something this benchmark isolates. Two models
per group is thin evidence for a rule. What it is good enough for is a routing default: **if a job
has to run on the iGPU, prefer the sparse model.** I measured a third sparse model later, in another tool and with
no dense model beside it: the four quants of Qwen4 that fit both GPUs whole decode 1.65× to 1.79× as fast on the
discrete GPU. The low end is UD-IQ4_XS, on a box that was idle before the runs. The high end is UD-Q4_K_M, for
which the state of the box is not recorded.

**The iGPU is the interesting result.** A 26B MoE at **67 tok/s on integrated graphics** — using a
slice of the same LPDDR5 the CPU is using — is the row most likely to change what someone buys, because
it needs no discrete card at all.

### Models tried in December 2026

| Model | Question | Points against the control's, seeds 1, 2, 3 | Decision |
|---|---|---|---|
| Muse-Glimmer-1.5-30B | Better than Qwen4 at version ranges? | 42, 48, 47 against 39, 48, 47 of 48 | reserve |
| Muse-Glimmer-1.5-30B | Better than Qwen4 at a module repair? | 15, 15, 15 against 15, 15, 15 of 16 | reserve |
| Agent-Venus-35BA3B | As good as Qwen4 at version ranges? | 44, 37, 46 against 39, 48, 47 of 48 | not adopted |
| Agent-Venus-35BA3B | As good as Qwen4 at a module repair? | 14, 14, 11 against 15, 15, 15 of 16 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at version ranges? | 0, 23, 32 against 46, 44, 43 of 48 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at a text splitter? | 50, 5, 31 against 50, 50, 50 of 50 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at a module repair? | 4, 7, 14 against 15, 15, 11 of 16 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at small functions? | 8 against 9 of 12, one run each | not adopted |

![The points of three model trials, one mark for each run, as a share of the points of its task. The runs of
Muse-Glimmer lie beside those of Qwen4 on both tasks. Agent-Venus with thinking off lies lower than Qwen4 on the
module repair; at low effort both models have two runs in a column of their own for no answer, which counted as none
of the points. With thinking off the runs of IteraCoder spread from none of the points to all of them, and those of
qwen3.8 stay in the upper third. The small functions are one count for each model. The counted runs of IteraCoder and
qwen3.8 at low and default effort are not drawn; a table at the foot counts them and the other rows of the data file
that have no mark.](../bench/10_model_trials.png)

All rows are from the R9700, and I wrote the rules for a decision before the runs. Qwen4 is Qwen4-35B-A3B UD-Q6_K, and
qwen3.8 is qwen3.8:27b. Thinking was off, except for Muse-Glimmer, which ran at low effort. The first two models could
run their code before they answered, IteraCoder had one reply. Muse-Glimmer has no more points than Qwen4 on the
repair, but each of its six runs was faster than every run of Qwen4, so it stays as a reserve. The 0 of IteraCoder is
a reply that opens its code block twice; without the second opening it gets 45, and the decision is the same.

Three seeds on a few small Python tasks answer these questions and no others, and they are no ranking. Runs that gave
no answer count too: at low effort Agent-Venus and Qwen4 each had two of six, and at higher effort Muse-Glimmer had
none that answered. Every run is in `bench/model_trials.csv`, with those of two other trials that are not in this
table; [bench/README.md](../bench/README.md#model-trials) says how to read it.
