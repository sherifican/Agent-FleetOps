#!/usr/bin/env python3
"""Fleet throughput composite via Vega-Lite + vl-convert. MEASURED DATA ONLY."""
import hashlib, json, math, traceback
import csv, os, re, sys, time
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP


def in_line(value):
    """Keep a field on its report line and escape commands for CI logs."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value.replace("\r", "\\r").replace("\n", "\\n"))


def show_crash(kind, error, trace):
    """sys.excepthook: the traceback as Python prints it, but no line of it is a command for a CI log, as in
    display_value. A message can quote a path, and a path can hold a line break. When this fails, Python would print both
    errors as they are, so one line without a word of theirs says that there was one. run_guards.sh knows it by its start."""
    try:
        # Escape frame names after source lookup, before formatting adds its own line breaks.
        report = traceback.TracebackException(kind, error, trace, compact=True)
        pending = [report]
        while pending:
            part = pending.pop()
            for frame in part.stack:
                frame.filename = in_line(frame.filename)
            pending.extend(part.exceptions or ())
            pending.extend(e for e in (part.__cause__, part.__context__) if e is not None)
        text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", "".join(report.format()))
        sys.stderr.write(re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text))
    except BaseException:
        try:
            name = kind.__name__
            name = ": " + name if name.isascii() and name.isidentifier() else ""
            sys.stderr.write("Traceback (most recent call last) could not be shown%s\n" % name)
        except BaseException:
            pass


if __name__ == "__main__":
    sys.excepthook = show_crash

import vl_convert as vlc

# Check every required source before the module-level silicon lookup or rendering.
SOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
for source_name in ('local_model_throughput.csv', 'power_undervolt.csv', 'qwen4_variants.csv',
                    'qwen4_mtp.csv', 'qwen4_tasks.csv', 'qwen4_timings.csv', 'draft_models.csv', 'model_trials.csv'):
    if not os.path.isfile(os.path.join(SOURCE_DIR, source_name)):
        sys.stderr.write(f'make_charts: {source_name} missing; images not refreshed\n')
        sys.exit(2)

LOG = 'local_model_throughput.csv'
# A number in plain digits. Nine digits before the point are more than any cell needs, and keep it finite as a float.
PLAIN_NUMBER = r'[0-9]{1,9}(?:\.[0-9]{1,6})?'


def _invalid(name, message):
    sys.stderr.write(f'make_charts: {name} invalid: {in_line(message)}; images not refreshed\n')
    sys.exit(1)


def _csv_rows(name, wrong_columns):
    """The rows of a CSV, each as wide as its header. WRONG_COLUMNS judges the list of names in the header."""
    try:
        with open(os.path.join(SOURCE_DIR, name), newline='', encoding='utf-8') as fh:
            reader = csv.DictReader(fh)
            if wrong_columns(reader.fieldnames or []):
                _invalid(name, 'the columns are not the documented ones')
            rows = list(reader)
    except (UnicodeDecodeError, csv.Error):
        _invalid(name, 'it cannot be read as a UTF-8 CSV')
    for number, r in enumerate(rows, 1):
        if None in r or None in r.values():
            _invalid(name, f'row {number} is ragged')
    if not rows:
        _invalid(name, 'it has no rows')
    return rows


_inventory = _csv_rows(LOG, lambda names: not set(
    'model tok_per_sec metric n_runs_for_model condition source box device quant serving_stack'.split()) <= set(names))
for _number, _r in enumerate(_inventory, 1):
    if not re.fullmatch(PLAIN_NUMBER, _r['tok_per_sec']) or not float(_r['tok_per_sec']):
        _invalid(LOG, f"row {_number}: tok_per_sec={_r['tok_per_sec'][:40]!r} is no usable number")


BG, FG, MUTED, GRID = "#12141a", "#e8eaf0", "#b4bbcb", "#2a2f3a"
FAM = {"qwen": "#4cc9f0", "gemma": "#b5179e", "ornith": "#f7b801", "lfm": "#43e97b",
       "deepseek": "#f56565", "glm": "#9d8df1", "other": "#7f8794"}

peak = [
    ("LFM2.5-8B-A1B",         307.22, "lfm",     "box-b · dgpu-b · Q4_K_M · MoE A1B"),
    ("LFM2.5-24B-A2B",        207.80, "lfm",     "box-b · dgpu-b · Q4_K_M · MoE A2B"),
    # Ornith-1.0-35B-A3B 199.9 REMOVED 2026-08-23: that figure is llama.cpp `pp2048` = PROMPT
    # PROCESSING, not decode. It sat on this generation axis at ~2x the same model's real
    # decode row (115.0, below). The CSV rows are now metric=prefill; this chart is decode-only.
    ("Ornith-1.0-35B",        132.97, "ornith",  "box-a · both-dgpu · Q4_K_M · MoE A3B"),
    ("qwen3.6:35b-a3b",       114.43, "qwen",    "box-a · both-dgpu · Q4_K_M"),
    ("qwen3-coder:30b",       156.57, "qwen",    "box-a · both-dgpu · Q4_K_M"),
    ("gemma4:26b-a4b-it-qat", 124.54, "gemma",   "box-a · both-dgpu · q4_0-qat"),
    ("Qwen4-35B-A3B",          93.67, "qwen",    "box-a · both-dgpu · UD-IQ2_XXS · MoE A3B · MTP off"),
    ("GLM-4.7-Flash",         105.0, "glm",      "quant unrecorded · vLLM/endpoint probe"),
    ("GLM-4.7-Flash-GGUF",    110.67, "glm",     "box-a · both-dgpu · Q4_K_M"),
    ("Ornith-1.0-9B",          70.12, "ornith",  "box-a · both-dgpu · Q4_K_M · 9B dense"),
    ("qwen3.8:27b-devicepinned", 56.4, "qwen",   "box-b · dgpu-b · device-pinned build"),
    ("gemma4:12b",             54.0, "gemma",    "Q4_K_M · 11.9B dense · max of 3 conditions"),
    ("qwen3.8:27b",            86.05, "qwen",    "box-b · dgpu-b · q4_K_M · ollama drafts with the MTP head"),
    ("Agent-Venus-35BA3B",     76.26, "qwen",    "box-b · dgpu-b · Q6_K · MoE A3B · no draft"),
    ("Muse-Glimmer-1.5-30B",   34.61, "other",   "box-b · dgpu-b · INT4-Q4_K · no draft"),
    ("IteraCoder-27B-v3",      30.7, "qwen",     "box-b · dgpu-b · Q4_K_M · 27B dense · no draft"),
    ("qwen3.8-flash-next-stock", 22.96, "qwen",  "box-b · igpu · official 512-expert release"),
    ("qwen3:14b",             42.49, "qwen",     "Q4_K_M · 14B · ollama"),
    ("deepseek-r1:14b",       42.37, "deepseek", "Q4_K_M · 14.8B"),
    ("muse-glimmer",           33.8, "other",    "box-b · igpu · llama-server spec-decode"),
    ("gemma4:31b-it-qat",     28.35, "gemma",    "box-b · dgpu-b · q4_0-qat"),
    ("Qwythos-9B",             28.0, "other",    "9B · max of 2 context depths (short)"),
    ("gemma4:26b-a4b-it-bf16", 13.0, "gemma",    "box-b · igpu · bf16 · dumped"),
    ("gemma4:31b-it-q8_0",      6.6, "gemma",    "box-b · igpu · q8_0 · dumped"),
    ("gemma4:31b-it-bf16",      3.6, "gemma",    "box-b · igpu · bf16 · dumped"),
]
# Sorted here rather than by hand: when a re-measurement changes a value, a hand-kept order
# silently stops matching the bars. (It did: qwen3-coder went 111.7 -> 135.5 and stayed 5th.)
peak = sorted(peak, key=lambda t: -t[1])
# Why a tag that has a decode row gets no bar. The subtitle names every such tag, also one that is missing here.
LEFT_OUT = {"qwen3.8-flash-next-pruned": "a third-party prune of the official build, which is shown"}

# ---------------------------------------------------------------- silicon labels
# Every bar states the GPU it actually ran on. The mapping is derived from the CSV rather than
# typed into the detail strings, because a hand-kept second copy of the device is exactly the
# drift this file's consistency gate exists to prevent.
#
# ⚠ device is a property of the RUN, not of the model. ollama places by free VRAM at load time,
# so the same model can land on one card or span two on different days — measured 2026-08-22:
# ornith:9b is 5.6 GB and fits one card, yet was split 5435/5315 MiB across both, while lfm:8b
# at 5.2 GB stayed on one. Read each row as "where this measurement ran".
ALIAS = {"Ornith-1.0-35B-A3B": "Ornith-1.0-35B-A3B-MoE-Q4", "qwen3.6:35b-a3b": "qwen3.6:35b-a3b-q4_K_M"}
GPU = {
    ("box-a", "dgpu-a"):    "1× RTX 5060 Ti 16GB",
    ("box-a", "both-dgpu"): "2× RTX 5060 Ti · 32GB",
    ("box-b", "dgpu-b"):    "Radeon AI PRO R9700 32GB",
    ("box-b", "igpu"):      "Radeon 8060S iGPU",
}
# What the cards of a run hold together, as they are sold; the iGPU has no memory of its own and shares the RAM of Box B.
POOL = {
    ("box-a", "dgpu-a"):    (16, "16 GB"),
    ("box-a", "both-dgpu"): (32, "32 GB"),
    ("box-b", "dgpu-b"):    (32, "32 GB"),
    ("box-b", "igpu"):      (122 * 2 ** 30 / 1e9, "122 GiB shared with the CPU"),
}
SIZES = 'model_file_sizes.csv'
# The models of which a part stays in host RAM, with the note that says so and the size of that part in GB. A closed list: the
# note in other words, denied, or beside another model is refused. Sizes: qwen4_variants.csv (10.73 GiB) and the file header.
OFFLOADED = {'Qwen4-35B-A3B': ('the n-gram table of the file stays in host RAM', 11.52),
             'Agent-Venus-35BA3B': ('the per-layer embedding table of the file stays in host RAM', 21.76)}
# A quant as a bar names it: Q4_K_M, UD-IQ2_XXS, INT4-Q4_K, bf16.
NAMED_QUANT = re.compile(r'(?:UD-)?I?Q\d\w*(?:-qat)?|INT\d[\w-]*|(?:bf|fp)\d+', re.IGNORECASE)


def _file_sizes():
    """model -> (quant, box of the file, its size in GB or None, note). A size nobody recorded is said to be missing, never guessed."""
    sizes = {}
    for number, r in enumerate(_csv_rows(SIZES, lambda names: names != ['model', 'quant', 'box', 'file_gb', 'note']), 1):
        known = re.fullmatch(PLAIN_NUMBER, r['file_gb'], re.ASCII) and float(r['file_gb']) > 0
        if not r['model'] or r['model'] in sizes or not r['quant'] or not (known or (not r['file_gb'] and r['note'] == 'not recorded')):
            _invalid(SIZES, f"row {number}: {r['model'][:40]!r} is there twice, or its quant or its size is not usable")
        if r['box'] not in ('box-a', 'box-b', 'both') or ((r['model'] in OFFLOADED or 'host ram' in r['note'].lower()) and r['note'] != OFFLOADED.get(r['model'], ('',))[0]):
            _invalid(SIZES, f"row {number}: {r['model'][:40]!r} does not say whose file it is, or its note on host RAM is none of the known ones")
        sizes[r['model']] = (r['quant'], r['box'], float(r['file_gb']) if known else None, r['note'])
    return sizes


FILE_SIZES = _file_sizes()


def _size_line(model, detail):
    """The size of the model file and the memory of the card or cards of the run that supplies the bar."""
    quant, box, size, note = FILE_SIZES.get(model) or _invalid(SIZES, f'{model} has a bar in chart 01 and no row here')
    r = _BEST[ALIAS.get(model, model)]
    # Without a quant in the log, the one that the bar itself names counts. Where neither names one, the size may not name one either.
    named = [part for part in detail.split(' \u00b7 ') if NAMED_QUANT.fullmatch(part)]
    if quant.lower() not in ({r['quant'].lower()} if r['quant'] else {n.lower() for n in named} or {'not recorded'}):
        _invalid(SIZES, f"{model}: the size is that of {quant}, the bar was measured with "
                        f"{r['quant'] or ' and '.join(named) or 'a quant that nobody recorded'}")
    if r['quant'] and any(n.lower() != r['quant'].lower() for n in named):
        _invalid(LOG, f"{model}: its bar in chart 01 names {' and '.join(named)}, the log has {r['quant']}")
    if box not in ('both', r['box']):
        _invalid(SIZES, f"{model}: the size is that of the file of {box}, the bar was measured on {r['box']}")
    pool, said = POOL.get((r['box'], r['device']), (None, 'card not recorded'))
    split = model in OFFLOADED and note == OFFLOADED[model][0]
    if split and (size is None or size <= OFFLOADED[model][1]):
        _invalid(SIZES, f'{model}: the {OFFLOADED[model][1]:g} GB in host RAM are not a part of a file of {size or 0:g} GB')
    if size is not None and pool is not None and size - (OFFLOADED[model][1] if split else 0) > pool:
        _invalid(SIZES, f'{model}: a file of {size:g} GB does not fit {said}, '
                        + (f'even without the {OFFLOADED[model][1]:g} GB in host RAM' if split else 'and its note does not say what was in host RAM'))
    return (f'{size:.1f} GB' if size is not None else 'size not recorded') + f' / {said}' + (', a part in host RAM' if split else '')


def _silicon():
    """(model -> (GPU string, sample size), model -> the CSV row that supplies its peak figure)"""
    best = {}
    for r in _inventory:
        if r["metric"] not in ("generation", "decode"):
            continue
        v = float(r["tok_per_sec"])
        if r["model"] not in best or v > best[r["model"]][0]:
            best[r["model"]] = (v, r)
    return ({m: (GPU.get((r["box"], r["device"]), ""), r["n_runs_for_model"]) for m, (v, r) in best.items()},
            {m: r for m, (v, r) in best.items()})


_SIL, _BEST = _silicon()


CARDS_SOURCES = ('2026-12-29 two-card log', '2026-12-30 two-card log')      # llama-bench on one card of box-a and on both
R9700_SOURCE = '2026-12-30 R9700 llama-bench log'      # the same two LFM files on box-b
# The logs with runs on both cards of box-a, each with the log of its partner on one card.
PAIR_SOURCES = {**{source: source for source in CARDS_SOURCES}, '2026-12-29 two-card ollama log': '2026-12-29 two-card ollama log',
                '2026-12-29 Qwen4 variant log': '2026-12-06 Qwen4 variant log'}
# What is wrong with the pairs. It is reported after the checks of the single logs, which name such a fault more exactly.
PAIR_FAULTS = []
# What has to be there, so that a lost partner is not a missing line only. The llama-bench pairs are checked at chart 11.
PAIRS_RUN = {('2026-12-29 two-card ollama log', model) for model in (
    'gemma4:26b-a4b-it-qat', 'gemma4:31b-it-qat', 'qwen3-coder:30b', 'qwen3.8:27b', 'qwen3.6:35b-a3b-q4_K_M')}
PAIRS_RUN |= {('2026-12-29 Qwen4 variant log', quant) for quant in ('UD-IQ2_XXS', 'UD-IQ4_XS')}
# A condition of these logs, clause by clause: first the day, the program and its runs, last the cards, and between them the
# workload, the place of the model and clauses of a closed list. Any other word is a fault, so that a run that was set up in
# another way cannot stand beside its partner without a change here.
RUN_FIRST = re.compile(r'(?P<day>\d{4}-\d\d-\d\d) (?:(?P<bench>llama-bench), (?P<reps>\d+) repetitions'
                       r'|ollama requests, (?P<runs>\d+) counted runs (?P<rates>\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)*) tok/s), CUDA')
RUN_CARDS = {'dgpu-a': 'one card, 64 GB of host RAM', 'both-dgpu': 'both cards, 64 GB of host RAM'}
RUN_WORK = re.compile(r'\d+ tokens out|\d+-token prompt|context \d+, \d+ tokens out, thinking off')
RUN_ALSO = {'n-gram table in host RAM', 'MTP off', 'a desktop session on one of the cards', 'quiet box', 'nothing else on the card',
            'no quiet box recorded for this run'}
WHOLE, PART = 'all layers on the GPU', 'a part of the model on the CPU'
QWEN4 = 'Qwen4-35B-A3B'
RUN_EXPERTS = re.compile(r'experts of ([1-9]\d*) layers on the CPU')
RUN_LAYERS = re.compile(r'([1-9]\d*) (?:of ([1-9]\d*) )?layers on the GPU')
# These two lean on the clause before them, so they count only directly after PART.
RUN_PART_ALSO = re.compile(r'(?:it|so) is a part of the experts of ([1-9]\d*) (?:of these )?layers')


def _place(r):
    """(the clauses of the condition that say where the model was, whether a part was on the CPU); no clauses if they do not fit together."""
    parts = r['condition'].split('; ')
    said = [(at, p) for at, p in enumerate(parts) if p in (WHOLE, PART) or RUN_EXPERTS.fullmatch(p) or RUN_LAYERS.fullmatch(p)
            or RUN_PART_ALSO.fullmatch(p)]
    words = [p for _, p in said]
    if words == [WHOLE] or (len(words) == 1 and RUN_EXPERTS.fullmatch(words[0])):
        return words, words != [WHOLE]
    layers = [m for m in map(RUN_LAYERS.fullmatch, words) if m]
    more = [(at, p) for at, p in said if RUN_PART_ALSO.fullmatch(p)]
    fits = (words.count(PART) == 1 and len(layers) <= 1 and len(more) <= 1 and len(words) == 1 + len(layers) + len(more) > 1
            and all(m[2] is None or int(m[1]) < int(m[2]) for m in layers)
            and all(parts[at - 1] == PART and p.startswith('so is') == p.endswith('of these layers') == bool(layers)
                    and (not layers or int(RUN_PART_ALSO.fullmatch(p)[1]) <= int(layers[0][1])) for at, p in more))
    return (words, True) if fits else ([], False)


def _on_cpu(number, r):
    """True if the condition puts a part of the model on the CPU, False if it puts all layers on the GPU, else a fault."""
    words, part = _place(r)
    if not words:
        PAIR_FAULTS.append(f"row {number}: {r['model']} does not say where the model was")
    return part


def _run_said(number, r):
    """The workload that a condition gives, with the state of MTP, after its words were compared with the columns of the row."""
    parts = r['condition'].split('; ')
    said, between = RUN_FIRST.fullmatch(parts[0]), parts[1:-1]
    work = [p for p in between if RUN_WORK.fullmatch(p)]
    known = [p for p in between if p in work or p in RUN_ALSO or p in _place(r)[0]]
    if not said or parts[-1] not in RUN_CARDS.values() or known != between or len(set(between)) != len(between):
        wrong = ['its words']
    else:
        rates = [Decimal(x) for x in (said['rates'] or '').split('/') if x]
        wrong = [name for name, right in (
            ('day', said['day'] == r['source'][:10]),
            ('program', r['serving_stack'].split()[0] == ('llama.cpp' if said['bench'] else 'ollama')),
            ('number of runs', (said['reps'] or said['runs']) == r['n_runs_for_model'] and (not rates or len(rates) == int(said['runs']))),
            ('mean of the runs', not rates or (sum(rates) / len(rates)).quantize(Decimal('0.01'), ROUND_HALF_UP) == Decimal(r['tok_per_sec'])),
            ('cards', parts[-1] == RUN_CARDS.get(r['device'])),
            ('workload', len(work) == 1 and ('prompt' in work[0]) == (r['metric'] == 'prefill')),
        ) if not right]
    if wrong:
        PAIR_FAULTS.append(f"row {number}: {r['model']}: the condition does not fit the row ({', '.join(wrong)})")
    return work, 'MTP off' in between


def _box_a_pairs():
    """model -> [(both, one, a part of the one-card run on the CPU)]: decode, with the same quant and program.

    The single requests of llama-server stay out: their prompts have different lengths, so two of them are no pair."""
    runs = {}
    for number, r in enumerate(_inventory, 1):
        if r['source'] in PAIR_SOURCES and r['box'] != 'box-a':
            PAIR_FAULTS.append(f"row {number}: {r['model']}: {r['box']} in a log of box-a")
        if (r['box'] == 'box-a' and r['metric'] in ('generation', 'decode') and not r['serving_stack'].startswith('llama-server')
                and r['source'] in {*PAIR_SOURCES, *PAIR_SOURCES.values()}):
            runs.setdefault((r['model'], r['source'], r['quant'], r['serving_stack'], r['metric'], r['device']), []).append(
                (r, _on_cpu(number, r), _run_said(number, r)))
    pairs = {}
    seen, paired = set(), set()
    for (model, source, quant, program, metric, device), both in runs.items():
        if device != 'both-dgpu':
            continue
        one = runs.get((model, PAIR_SOURCES.get(source), quant, program, metric, 'dgpu-a'), [])
        if one:
            paired |= {(model, source, quant, program, metric, device), (model, PAIR_SOURCES[source], quant, program, metric, 'dgpu-a')}
            seen.add((source, quant if 'Qwen4' in source else model))
            # Qwen4 ran on one card with several parts on the CPU, and the fastest of them counts. All others ran once a side.
            if len(both) > 1 or (len(one) > 1 and 'Qwen4' not in source):
                PAIR_FAULTS.append(f'{model}: a side of its pair is there twice')
            (b, b_part, b_work), (o, o_part, o_work) = (max(side, key=lambda run: float(run[0]['tok_per_sec'])) for side in (both, one))
            if b_work != o_work:
                PAIR_FAULTS.append(f'{model}: the runs on one card and on both had different workloads')
            if b_part:
                PAIR_FAULTS.append(f'{model}: a part on the CPU although both cards were used')
            if b['n_runs_for_model'] != o['n_runs_for_model']:
                PAIR_FAULTS.append(f'{model}: the runs on one card and on both have different counts')
            pairs.setdefault(model, []).append((b, o, o_part))
    PAIR_FAULTS.extend(f'{source}: {model}, {quant}, {program}, {device or "no device"}: a run with no partner'
                       for model, source, quant, program, _, device in sorted(set(runs) - paired))
    PAIR_FAULTS.extend(f'{source}: no whole pair for {name}' for source, name in sorted(PAIRS_RUN - seen))
    return pairs


BOX_A_PAIRS = _box_a_pairs()
# The subtitle of chart 01 gives one number of runs for all yellow lines, so it has to be the same for all. It gives the first day
# of these runs as well; a line of another day names its own.
_said = {both['n_runs_for_model'] for found in BOX_A_PAIRS.values() for both, _, _ in found}
if len(_said) != 1:
    PAIR_FAULTS.append('the runs on both cards of box-a do not all have one number of runs')
PAIR_RUNS = min(_said, default='')
PAIR_DAY = min((both['source'][:10] for found in BOX_A_PAIRS.values() for both, _, _ in found), default='')


def _pair_line(model, peak_value):
    """The run on both cards of box-a and its partner on one: the pair of the bar itself if it has one, else the faster
    decode pair, and a pair of generation speeds only where there is no decode pair."""
    found = BOX_A_PAIRS.get(ALIAS.get(model, model))
    if not found:
        return ''
    both, one, part = max(found, key=lambda pair: (float(pair[0]['tok_per_sec']) == peak_value, pair[0]['metric'] == 'decode',
                                                       float(pair[0]['tok_per_sec'])))
    day, day_one = both['source'][:10], one['source'][:10]
    return (f"both cards {float(both['tok_per_sec']):g}, one card {float(one['tok_per_sec']):g}"
            + (f' ({day_one})' if day_one != day else '') + (' with a part on the CPU' if part else '')
            + f" · {both['serving_stack'].split()[0]}" + (f' · {day}' if day != PAIR_DAY else ''))


def _earlier_line(model, peak_value):
    """The best row of the same tag from before the runs on both cards, if one of these or a later run supplies the bar now.

    A chart of best results drops an older best without a word when a new one comes in. It is shown here with its own GPU and n."""
    rows = [r for r in _inventory if r['model'] == ALIAS.get(model, model) and r['metric'] in ('generation', 'decode')]
    new = [r for r in rows if r['source'] in {*PAIR_SOURCES, R9700_SOURCE}]
    old = [r for r in rows if r not in new]
    if not old or not any(float(r['tok_per_sec']) == peak_value for r in new):
        return ''
    r = max(old, key=lambda row: float(row['tok_per_sec']))
    return (f"best before {PAIR_DAY}: {float(r['tok_per_sec']):g} on {GPU.get((r['box'], r['device'])) or 'a device that was not recorded'}"
            + (f", {r['quant']}" if r['quant'].startswith('UD-') else '') + f" · n={r['n_runs_for_model']}")


def _detail(model, d):
    """Lead with the silicon, end with the sample size; drop the box·device prefix so it is not stated twice."""
    parts = [x.strip() for x in d.split("·")]
    parts = [x for x in parts if not x.startswith("box-") and x not in
             ("dgpu-a", "dgpu-b", "both-dgpu", "igpu")]
    gpu, runs = _SIL.get(ALIAS.get(model, model), ("", ""))
    if not gpu:
        # Never silently print a model with no device: say it is unrecorded.
        gpu = "device unrecorded"
    return " · ".join([gpu] + parts + [f"n={runs}" if runs else "n not recorded"])


p1 = [{"model": m, "tps": v, "family": f, "detail": _detail(m, d), "pair": _pair_line(m, v),
       "earlier": _earlier_line(m, v), "size": _size_line(m, d)} for m, v, f, d in peak]
if set(FILE_SIZES) != {m for m, *_ in peak}:
    _invalid(SIZES, f"a size without a bar in chart 01: {', '.join(sorted(set(FILE_SIZES) - {m for m, *_ in peak}))}")


# ---------------------------------------------------------------- Qwen4: the checks of its files, before any chart reads them
QWEN4_COLUMNS = {
    'qwen4_variants.csv': 'quant file_gb gpu_part_gib ram_table_gib box device moe_layers_on_cpu test context '
                          'prompt_tokens status decode_tok_per_sec prefill_tok_per_sec n_runs peak_gpu_memory',
    'qwen4_mtp.csv': 'quant box device moe_layers_on_cpu prompt mtp status tok_per_sec statistic n_runs '
                     'drafts_accepted drafts_offered condition',
    'qwen4_tasks.csv': 'suite task model quant ran_on attempt passed total sessions_valid sessions_total '
                       'qwen4_against_it note',
    'qwen4_timings.csv': 'measurement model quant box device serving_stack value unit n_runs condition'}
QWEN4_WHOLE = 'moe_layers_on_cpu context prompt_tokens n_runs passed total sessions_valid sessions_total'.split()
QWEN4_MEASURED = 'file_gb gpu_part_gib ram_table_gib decode_tok_per_sec prefill_tok_per_sec tok_per_sec value'.split()
QWEN4_QUANTS = ('UD-IQ2_XXS', 'UD-IQ4_XS', 'UD-Q4_K_M', 'UD-Q5_K_M', 'UD-Q6_K', 'Q8_0')
QWEN4_PLACES = {('box-a', 'dgpu-a'): 'Box A · one RTX 5060 Ti', ('box-b', 'dgpu-b'): 'Box B · R9700',
                ('box-b', 'igpu'): 'Box B · 8060S iGPU', ('box-a', 'both-dgpu'): 'Box A · both RTX 5060 Ti'}
QWEN4_BACKENDS = {'box-a': 'CUDA', 'box-b': 'Vulkan'}      # the captions name one for each box
QWEN4_CONTEXTS = (16384, 32768, 65536, 131072)
QWEN4_BENCH_PROMPT = 4096
QWEN4_SHORT_PROMPT = 6          # too short for a prompt speed, so its cell stays blank
QWEN4_FAILED = {'qwen4_variants.csv': ('out of memory',),
                'qwen4_mtp.csv': ('out of memory', 'aborted at a memory allocation')}
# Tasks for which the plan, written before the runs, allows a word beside the counts.
QWEN4_WORD_TASKS = ('code from a spec', 'fix a reported fault', 'check claims', 'action items to JSON')
QWEN4_WORD_FLOOR = 24
QWEN4_TASK_QUANTS = {'UD-Q6_K', 'UD-IQ4_XS'}        # a word is the same for both, so it needs both
QWEN4_UNITS = {'single-pass tasks, decode': 'tok/s', 'single-pass tasks, whole request': 'tok/s',
               'tool-call chains, one pass over 7 tasks': 's', 'load, files not cached': 's', 'load, files cached': 's',
               'one short code job, load included, files not cached': 's',
               'one short code job, load included, files cached': 's'}
# What the condition of a Qwen4 row in the operating log says about its placement and its test.
QWEN4_CONDITION = re.compile(
    r'[0-9]{4}-[0-9]{2}-[0-9]{2} (?:llama-bench, (?P<n>[0-9]) repetitions|one request), (?P<backend>CUDA|Vulkan); '
    r'(?:all layers on the GPU|experts of (?P<layers>[1-9][0-9]?) layers on the CPU); n-gram table in host RAM; MTP off; '
    r'(?:context (?P<context>[0-9]{1,9}); prompt of (?P<prompt>[0-9]{1,9}) tokens; .+'
    r'|.+; (?P<bench>128 tokens out|4096-token prompt)(?:; (?:one card|both cards), 64 GB of host RAM)?)')


def _qwen4_rows(name, key, more=lambda row: ()):
    """The rows of a Qwen4 file with their number cells parsed, a blank one as None. KEY names the columns that may not
    repeat; parsed cells are compared, so 8 and 08 are the same. MORE gives what else tells two rows apart."""
    rows = _csv_rows(name, lambda names: names != QWEN4_COLUMNS[name].split())
    seen = set()
    for number, r in enumerate(rows, 1):
        for field in r:
            if field in QWEN4_WHOLE + QWEN4_MEASURED and r[field]:
                whole = field in QWEN4_WHOLE
                if not re.fullmatch('[0-9]{1,9}' if whole else PLAIN_NUMBER, r[field]) or not (whole or float(r[field])):
                    _invalid(name, f'row {number}: {field}={r[field][:40]!r} is no usable number')
                r[field] = int(r[field]) if whole else Decimal(r[field])
            elif field in QWEN4_WHOLE + QWEN4_MEASURED:
                r[field] = None
        if r.get('model', QWEN4) == QWEN4 and r['quant'] not in QWEN4_QUANTS:
            _invalid(name, f"row {number}: unknown quant {r['quant']!r}")
        cell = tuple(r[k] for k in key) + more(r)
        if cell in seen:
            _invalid(name, f'row {number} repeats {cell}')
        seen.add(cell)
    return rows


def _qwen4_need(name, number, r, *fields):
    for field in fields:
        if r[field] is None:
            _invalid(name, f"row {number}: {field}='' is no usable number")


def _qwen4_rounded(cell, places):
    """The cell to PLACES digits after the point, a half rounded up; float formatting writes 54.25 as 54.2."""
    return f'{cell.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP):,}'


def _qwen4_ran(name, number, r, measured):
    """Whether the setting ran. One that failed has nothing in the columns MEASURED."""
    if (r['box'], r['device']) not in QWEN4_PLACES:
        _invalid(name, f"row {number}: {r['box']}/{r['device']} is no published device")
    _qwen4_need(name, number, r, 'moe_layers_on_cpu')
    if r['status'] != 'ok':
        if r['status'] not in QWEN4_FAILED[name]:
            _invalid(name, f"row {number}: unknown status {r['status']!r}")
        if any(r[k] not in (None, '') for k in measured):
            _invalid(name, f'row {number}: a run that failed has no speed, count or memory reading')
    return r['status'] == 'ok'


def _qwen4_log():
    """The Qwen4 rows of the operating log, in the form in which _qwen4_variants lists its own speeds."""
    found = []
    for number, r in enumerate(_inventory, 1):
        if r['model'] != QWEN4:
            continue
        said = QWEN4_CONDITION.fullmatch(r['condition'])
        if not said:
            _invalid(LOG, f"row {number}: the condition does not say placement and test: {r['condition']!r}")
        if said['backend'] != QWEN4_BACKENDS.get(r['box']):
            _invalid(LOG, f"row {number}: {said['backend']} on {r['box']}; the charts name {QWEN4_BACKENDS.get(r['box'])} for it")
        bench = said['bench'] is not None
        if (r['serving_stack'].split()[:1] != ['llama.cpp' if bench else 'llama-server']
                or bench != (said['n'] is not None) or r['n_runs_for_model'] != (said['n'] or '1')
                or bench and said['bench'] != {'decode': '128 tokens out', 'prefill': '4096-token prompt'}.get(r['metric'])):
            _invalid(LOG, f'row {number}: metric, n or serving stack is not that of the condition')
        found.append((r['quant'], r['box'], r['device'], int(said['layers'] or 0), 'llama-bench' if bench else 'one request',
                      None if bench else int(said['context']), QWEN4_BENCH_PROMPT if bench else int(said['prompt']),
                      r['metric'], Decimal(r['tok_per_sec']), int(r['n_runs_for_model'])))
    return found


def _qwen4_variants():
    """The speeds here and the Qwen4 rows of the operating log are the same measurements, one for one."""
    name = 'qwen4_variants.csv'
    setting = ('quant', 'box', 'device', 'moe_layers_on_cpu', 'test', 'context', 'prompt_tokens')
    rows = _qwen4_rows(name, setting)
    here = []
    for number, r in enumerate(rows, 1):
        ran = _qwen4_ran(name, number, r, ('decode_tok_per_sec', 'prefill_tok_per_sec', 'n_runs', 'prompt_tokens',
                                           'peak_gpu_memory'))
        _qwen4_need(name, number, r, 'file_gb', 'gpu_part_gib', 'ram_table_gib')
        if r['test'] not in ('llama-bench', 'one request'):
            _invalid(name, f"row {number}: unknown test {r['test']!r}")
        bench = r['test'] == 'llama-bench'
        if r['context'] not in ((None,) if bench else QWEN4_CONTEXTS):
            _invalid(name, f"row {number}: context {r['context']} is not one of this test")
        if not ran:
            continue
        _qwen4_need(name, number, r, 'decode_tok_per_sec', 'n_runs', 'prompt_tokens')
        if r['prompt_tokens'] != QWEN4_BENCH_PROMPT if bench else not 0 < r['prompt_tokens'] <= r['context']:
            _invalid(name, f"row {number}: a prompt of {r['prompt_tokens']} tokens does not fit the test or its context")
        if (r['prefill_tok_per_sec'] is None) != (not bench and r['prompt_tokens'] == QWEN4_SHORT_PROMPT):
            _invalid(name, f'row {number}: a prompt speed is missing, or stands beside a prompt of {QWEN4_SHORT_PROMPT} tokens')
        if r['peak_gpu_memory'] and not re.fullmatch(PLAIN_NUMBER + ' (GiB|GB)( when loaded)?', r['peak_gpu_memory']):
            _invalid(name, f"row {number}: peak_gpu_memory={r['peak_gpu_memory']!r} is no size in GiB or GB")
        here += [(*(r[k] for k in setting), metric, r[f'{metric}_tok_per_sec'], r['n_runs'])
                 for metric in ('decode', 'prefill') if r[f'{metric}_tok_per_sec'] is not None]
    log = _qwen4_log()
    for only, where in ((Counter(here) - Counter(log), 'not in the operating log'),
                        (Counter(log) - Counter(here), 'only in the operating log')):
        for quant, box, device, layers, test, context, prompt, metric, speed, n in only:
            _invalid(name, f"{test}, {layers} layers on the CPU, {f'context {context}, ' if context else ''}prompt of {prompt} "
                           f"tokens: {quant} {box} {device} {metric} {speed} {n} is {where} "
                           f"({len(here)} speeds here, {len(log)} in the operating log)")
    if len({(r['quant'], r['file_gb'], r['gpu_part_gib'], r['ram_table_gib']) for r in rows}) != len({r['quant'] for r in rows}):
        _invalid(name, 'one quant has two sizes')
    if {(r['box'], r['device']) for r in rows if r['test'] == 'llama-bench' and r['status'] == 'ok'} != set(QWEN4_PLACES):
        _invalid(name, 'a device has no llama-bench run to draw')
    return rows


def _qwen4_drafts(cell):
    """A count of drafts, or the lowest and the highest of several runs, as (low, high). None if it is neither."""
    count = re.fullmatch('([0-9]{1,9})(?:-([0-9]{1,9}))?', cell)
    ends = count and (int(count[1]), int(count[2] or count[1]))
    return ends if ends and ends[0] <= ends[1] else None


def _qwen4_mtp():
    name = 'qwen4_mtp.csv'
    setting = ('quant', 'box', 'device', 'moe_layers_on_cpu')
    rows = _qwen4_rows(name, setting + ('prompt', 'mtp'))
    for number, r in enumerate(rows, 1):
        ran = _qwen4_ran(name, number, r, ('tok_per_sec', 'statistic', 'n_runs', 'drafts_accepted', 'drafts_offered'))
        if r['prompt'] not in ('code', 'prose') or r['mtp'] not in ('off', 'on'):
            _invalid(name, f'row {number}: unknown prompt or MTP setting')
        if not r['condition']:
            _invalid(name, f'row {number}: no condition')
        if not ran:
            continue
        _qwen4_need(name, number, r, 'tok_per_sec', 'n_runs')
        if (r['statistic'], r['n_runs']) != (('mean', 2) if r['box'] == 'box-a' else ('median', 3)):
            _invalid(name, f'row {number}: the statistic or n is not that of the recorded protocol')
        cells = r['drafts_accepted'], r['drafts_offered']
        if [bool(cell) for cell in cells] != [r['mtp'] == 'on'] * 2:
            _invalid(name, f'row {number}: draft counts belong to the runs with MTP, and to all of them')
        if r['mtp'] == 'on':
            accepted, offered = map(_qwen4_drafts, cells)
            # The runs of a range are not paired, so only low with low and high with high can be compared.
            if not accepted or not offered or accepted[0] > offered[0] or accepted[1] > offered[1]:
                _invalid(name, f'row {number}: {cells[0]} accepted of {cells[1]} offered')
    if len(rows) != 4 * len({tuple(r[k] for k in setting) for r in rows}):
        _invalid(name, 'a setting lacks a prompt or one side of the pair')
    if all(r['status'] != 'ok' for r in rows):
        _invalid(name, 'no setting ran, so there is nothing to draw')
    return rows


qwen4_variants, qwen4_mtp = _qwen4_variants(), _qwen4_mtp()


# The runs that charts 02 to 05 show, and what their captions say about them: the day and the repetitions of llama-bench for
# each place, the one request whose memory chart 03 shows, and the condition of the drafting pairs of chart 02.
QWEN4_BENCHED = {("box-a", "dgpu-a"): ("2026-12-06", "2"), ("box-a", "both-dgpu"): ("2026-12-29", "2"),
                 ("box-b", "dgpu-b"): ("2026-12-06", "3"), ("box-b", "igpu"): ("2026-12-06", "3")}
_q4_day, _q4_n = ({device: said[i] for (_, device), said in QWEN4_BENCHED.items()} for i in (0, 1))
for _said, _places in ((_q4_n, ("dgpu-a", "both-dgpu")), (_q4_n, ("dgpu-b", "igpu")), (_q4_day, ("dgpu-a", "dgpu-b", "igpu"))):
    if len({_said[d] for d in _places}) != 1:
        _invalid(LOG, f"the captions of charts 04 and 05 give one day or one n for {', '.join(_places)}, the runs have several")
BOX_A_BOTH_GIB = 2 * 16311 / 1024      # nvidia-smi: 16311 MiB for each card
QWEN4_VRAM_RUN = {"day": "2026-12-29", "context": 32768, "prompt": 30011}
QWEN4_DRAFTED = ("2026-12-09 llama-server b12997; context 16384; thinking off; temperature 0; at most 256 tokens out; "
                 "median of runs 1 to 3; state of the box not recorded")


def _qwen4_bench(metric, box, device, quant, layers=0):
    """The one llama-bench row of Qwen4 in the log for a place, a quant and the number of layers with their experts on the CPU."""
    placed = f"experts of {layers} layers on the CPU" if layers else WHOLE
    found = [r for r in _inventory if (r["model"], r["metric"], r["box"], r["device"], r["quant"]) == (QWEN4, metric, box, device, quant)
             and re.match(r"\S+ llama-bench, ", r["condition"]) and placed in r["condition"].split("; ")]
    if len(found) != 1 or found[0]["serving_stack"] != QWEN4_BUILD:
        _invalid(LOG, f"{len(found)} llama-bench rows of {QWEN4_BUILD} for {QWEN4} {quant} {metric} on {box}/{device}, {placed}; the charts need one")
    if (found[0]["condition"][:10], found[0]["n_runs_for_model"]) != QWEN4_BENCHED[box, device]:
        _invalid(LOG, f"{QWEN4} {quant} {metric} on {box}/{device}: the captions say {QWEN4_BENCHED[box, device]}, the row says otherwise")
    return found[0]


def _qwen4_file(column):
    """One cell of the request that chart 03 shows: UD-IQ4_XS on both cards of box-a, whole, with one context and one prompt."""
    want = ("UD-IQ4_XS", "box-a", "both-dgpu", 0, "one request", QWEN4_VRAM_RUN["context"], QWEN4_VRAM_RUN["prompt"], "ok")
    found = [r for r in qwen4_variants if tuple(r[k] for k in (
        "quant", "box", "device", "moe_layers_on_cpu", "test", "context", "prompt_tokens", "status")) == want]
    if len(found) != 1 or not re.fullmatch(r"[0-9]+\.[0-9]+( GiB)?", str(found[0][column])):
        _invalid("qwen4_variants.csv", f"chart 03 needs the {column} of one request, {QWEN4_VRAM_RUN}, for UD-IQ4_XS on both cards of box-a")
    if column == "peak_gpu_memory" and float(found[0][column].removesuffix(" GiB")) > BOX_A_BOTH_GIB:
        _invalid("qwen4_variants.csv", f"chart 03: {found[0][column]} is more than the {BOX_A_BOTH_GIB:.3f} GiB of both cards of box-a")
    said = f"; {WHOLE}; n-gram table in host RAM; MTP off; context {QWEN4_VRAM_RUN['context']}; prompt of {QWEN4_VRAM_RUN['prompt']} tokens; "
    logged = [r["condition"] for r in _inventory if (r["model"], r["quant"], r["box"], r["device"]) == (QWEN4, *want[:3]) and said in r["condition"]]
    days = {c[:10] for c in logged}
    if days != {QWEN4_VRAM_RUN["day"]}:
        _invalid(LOG, f"chart 03 says {QWEN4_VRAM_RUN['day']} for the memory of {QWEN4}, the log says {sorted(days)}")
    if not all(f"{said}a desktop session on one of the cards; " in c for c in logged):
        _invalid(LOG, f"chart 03 says that a desktop session was on one of the cards for {QWEN4}, a row of the log does not")
    return str(found[0][column]).removesuffix(" GiB")


def _qwen4_draft(prompt, mtp):
    """The speed of UD-Q6_K, whole on the R9700, with drafting off or on, under the condition that chart 02 was made for."""
    found = [r for r in qwen4_mtp if (r["quant"], r["box"], r["device"], r["prompt"], r["mtp"], r["status"]) == ("UD-Q6_K", "box-b", "dgpu-b", prompt, mtp, "ok")
             and r["moe_layers_on_cpu"] == 0 and r["condition"] == QWEN4_DRAFTED]
    if len(found) != 1:
        _invalid("qwen4_mtp.csv", f"chart 02 needs one row of UD-Q6_K, whole on the R9700, for {prompt} with MTP {mtp}: {QWEN4_DRAFTED}")
    return float(found[0]["tok_per_sec"])


QWEN4_BUILD = "llama.cpp b12997"
QWEN4_ONE_CARD_LAYERS = 12      # the fastest setting of UD-IQ4_XS on one card
_drafts = {(prompt, mtp): _qwen4_draft(prompt, mtp) for prompt in ("code", "prose") for mtp in ("off", "on")}


def _logged(model, metric, box, device, *clauses):
    """The speed of the one log row of this model and place with all these clauses in its condition. A clause is
    the whole text between two semicolons: a number or a word inside a longer one does not count."""
    found = [r for r in _inventory if (r["model"], r["metric"], r["box"], r["device"]) == (model, metric, box, device)
             and set(clauses) <= set(r["condition"].split("; "))]
    if len(found) != 1:
        _invalid(LOG, f"chart 02 needs one {metric} row of {model} on {box}/{device or 'no device'} with {', '.join(map(repr, clauses))}, the log has {len(found)}")
    return float(found[0]["tok_per_sec"])


def _gemma(large, small):
    """31b against 26b-a4b in one bench, each with its result there. Where 31b ran was not recorded."""
    return (_logged("gemma4:31b-it-qat", "generation", "box-a", "", *large),
            _logged("gemma4:26b-a4b-it-qat", "generation", "box-a", "dgpu-a", *small))


def _ornith(layers, *builds):
    stock, accelerated = (_logged("Ornith-1.0-35B-A3B-MoE-Q4", "prefill", "box-a", "dgpu-a", "llama.cpp pp2048", f"-ngl {layers}", build)
                          for build in builds)
    if accelerated > stock:
        _invalid(LOG, f"chart 02 says that the accelerator build won nothing at -ngl {layers}, the log has {accelerated:g} after {stock:g}")
    return stock, accelerated


# The log gives no card for 31b: its weights do not fit one of them, and where the rest was is not recorded.
_GEMMA_PLACES = "card not recorded → one RTX 5060 Ti"
_LONG = "long-artifact bench: 9.3K-tok input", "num_ctx 16384"


ab = [
    ("gemma4 31b→26b-a4b · 18-issue corroborate", *_gemma(("corroborate bench: 16/18",), ("corroborate bench: 18 seeded issues", "18/18 recall")), "swap", f"{_GEMMA_PLACES} · found 16/18 → 18/18"),
    ("gemma4 31b→26b-a4b · 9.3K-tok artifact", *_gemma(_LONG, (*_LONG, "quality parity with 31b")), "swap", f"{_GEMMA_PLACES} · quality parity"),
    ("gemma4 31b→26b-a4b · 5-seeded-bug review", *_gemma(("auditor bench: same 5-seeded-bug review", "4/5"), ("auditor bench: 5-seeded-bug code review", "5/5 + 4 bonus")), "swap", f"{_GEMMA_PLACES} · found 4/5 → 5/5"),
    ("qwen3-coder:30b · spec-decode ngram-mod",
     *(_logged("qwen3-coder:30b", "generation", "box-a", "both-dgpu", *clauses)
       for clauses in (("llama.cpp --spec-type none (baseline)",), ("llama.cpp --spec-type ngram-mod", "same model/prompt as baseline row"))),
     "tune", "both RTX 5060 Ti · same model + same prompt"),
    ("Ornith-35B-A3B · MoE accel (-ngl 8) · PREFILL pp2048", *_ornith(8, "STOCK build", "ACCELERATOR build (tie with stock)"), "tune", "one RTX 5060 Ti · claimed win did NOT reproduce"),
    ("Ornith-35B-A3B · MoE accel (-ngl 24) · PREFILL", *_ornith(24, "STOCK build", "MoE-offload ACCELERATOR build (~6% slower than stock)"), "tune", "one RTX 5060 Ti · claimed win did NOT reproduce"),
    ("qwen3.8:27b · 2×16GB over PCIe → one 32GB card",
     *(_logged("qwen3.8:27b", "generation", *place, "2026-08-21 same-prompt device matrix") for place in (("box-a", "both-dgpu"), ("box-b", "dgpu-b"))),
     "place", "two RTX 5060 Ti → R9700 · other file, likely drafting"),
    (f"{QWEN4} UD-IQ4_XS · one RTX 5060 Ti → both",
     float(_qwen4_bench("decode", "box-a", "dgpu-a", "UD-IQ4_XS", QWEN4_ONE_CARD_LAYERS)["tok_per_sec"]),
     float(_qwen4_bench("decode", "box-a", "both-dgpu", "UD-IQ4_XS")["tok_per_sec"]),
     "cards", f"same file, other day · one card: {QWEN4_ONE_CARD_LAYERS} layers' experts on the CPU"),
    (f"{QWEN4} UD-Q6_K · R9700 · drafting with MTP, code", _drafts["code", "off"], _drafts["code", "on"], "tune", "same model + same prompt"),
    (f"{QWEN4} UD-Q6_K · R9700 · drafting with MTP, prose", _drafts["prose", "off"], _drafts["prose", "on"], "tune", "same model + same prompt"),
]
p2 = []
for lab, b, a, grp, note in ab:
    d = (a - b) / b * 100
    p2.append({"change": lab, "before": b, "after": a, "delta": d, "group": grp, "note": note,
               "dlabel": f"{d:+.1f}%", "dir": "gain" if d > 0 else "loss",
               "lo": min(a, b), "hi": max(a, b)})

# Two units: a file size is decimal GB, as ollama lists it, and the memory is GiB, the sum of the MiB per card in the CSV.
# ollama rounds a size below 10 GB to one decimal and cuts a larger one to whole GB: a file of 23.94 GB is listed as 23 GB.
# So the overhead is worked out for the smallest and the largest file that would be listed like that.
vram = [("qwen3.6:35b-a3b", 23.0, 25.1), ("deepseek-r1:14b", 9.0, 17.0), ("gemma4:12b", 7.6, 9.3)]
vram_order = [m for m, *_ in vram]
GB_IN_GIB = 1e9 / 2 ** 30


def _span(low, high):
    low, high = f"{low:.1f}", f"{high:.1f}"
    return low if low == high else f"{low} to {high}"


p3 = []
for m, w, v in vram:
    small, large = (x * GB_IN_GIB for x in ((w, w + 1) if w >= 10 else (w - 0.05, w + 0.05)))
    p3 += [{"model": m, "kind": "weights on disk", "gib": w * GB_IN_GIB, "lbl": f"{w:g} GB"},
           {"model": m, "kind": "VRAM occupied",   "gib": v,
            "lbl": f"{v:g} GiB  (+{_span(v - large, v - small)}, {_span(v / large, v / small)}×)"}]
# Qwen4 runs on llama.cpp, and its n-gram table stays in host RAM: the memory is smaller than the file.
_q4_gb, _q4_ram, _q4_vram = (_qwen4_file(*a) for a in (("file_gb",), ("ram_table_gib",), ("peak_gpu_memory",)))
_q4_name = f"{QWEN4} UD-IQ4_XS"
vram_order.append(_q4_name)
p3 += [{"model": _q4_name, "kind": "weights on disk", "gib": float(_q4_gb) * GB_IN_GIB, "lbl": f"{_q4_gb} GB"},
       {"model": _q4_name, "kind": "VRAM occupied", "gib": float(_q4_vram), "lbl": f"{_q4_vram} GiB  ({_q4_ram} GiB of the file stay in host RAM)"}]


def _kind(r):
    """What a before/after row measures. The gate below refuses a prefill row whose label does not say so."""
    return "prompt processing" if "prefill" in r["change"].lower() else "decode"


def _mean(rows):
    """'mean of the n ... (kind): x%'. Decode and prompt processing are two quantities and get no common mean."""
    kinds = sorted({_kind(r) for r in rows})
    if len(kinds) != 1:
        sys.stderr.write("make_charts: a mean would mix decode and prompt-processing rows: "
                         + "; ".join(r["change"] for r in rows) + "; images not refreshed\n")
        sys.exit(1)
    return kinds[0], f'{sum(r["delta"] for r in rows) / len(rows):+.1f}%'


pos = [r for r in p2 if r["delta"] > 0]
neg = [r for r in p2 if r["delta"] <= 0]
swap = [r for r in p2 if r["group"] == "swap"]
place = [r for r in p2 if r["group"] == "place"]
cards = [r for r in p2 if r["group"] == "cards"]
# The tuning rows are of both kinds, so each result stands for itself, the losers too.
tune = {kind: ", ".join(r["dlabel"] for r in p2 if r["group"] == "tune" and _kind(r) == kind)
        for kind in ("decode", "prompt processing")}
(_pos_kind, _pos_mean), (_neg_kind, _neg_mean) = _mean(pos), _mean(neg)
sub2 = (f"mean of the {len(pos)} that improved ({_pos_kind}): {_pos_mean}   ·   "
        f"mean of the {len(neg)} that did not ({_neg_kind}): {_neg_mean}\n"
        f"model swap, mean of {len(swap)}: {_mean(swap)[1]}   ·   "
        f"other card (also another file, likely with drafting): {_mean(place)[1]}   ·   one card → both, same file, other day and placement: {_mean(cards)[1]}\n"
        f"same-model tuning, row by row: decode {tune['decode']}   ·   prompt processing {tune['prompt processing']}")


def tps_axis(values, step=50):
    """An x-domain that always contains its data, with ticks every `step`.

    This was hardcoded to [0, 250]. A row measured at 355 tok/s then drew past the
    last labelled tick, into unlabelled space: the reader can see the point but
    cannot read its value. A hand-set axis bound is one more number that does not
    recompute when the data moves.
    """
    top = max(values)
    hi = max(int(math.ceil(top / step) * step), step)
    # A value landing exactly on the bound draws its marker half outside the plot,
    # which reads as clipped even though the number is in range. Give it one step.
    if hi - top < step * 0.05:
        hi += step
    # A domain that does not cover its data understates the size of what it plots,
    # so the chart must refuse to render rather than mislead.
    assert hi >= top, f"axis domain {hi} does not cover the largest value {top}"
    return {"domain": [0, hi]}, {"tickCount": hi // step}


AX = {"labelColor": FG, "titleColor": FG, "gridColor": GRID, "domainColor": GRID,
      "tickColor": GRID, "labelFontSize": 11, "titleFontSize": 12}
order = [m for m, *_ in peak]

ROWH1 = 62
PEAK_SCALE, PEAK_TICKS = tps_axis([r["tps"] for r in p1])
AB_SCALE, AB_TICKS = tps_axis([r["hi"] for r in p2] + [r["lo"] for r in p2])

P1_BARS = 340
for _row in p1:        # inside the bar where the text has room, else after the speed
    _row["inside"] = _row["tps"] / PEAK_SCALE["domain"][1] * P1_BARS >= 116
PAIR_INK = "#e6c229"      # the colour of "both cards" in charts 04, 07 and 11
P1_TEXT = 500      # the picture is about 900 wide, so that a font size here is a size in pixels at that width
p1_text = {
    "width": P1_TEXT, "height": len(peak) * ROWH1,
    "data": {"values": p1},
    "encoding": {"y": {"field": "model", "type": "nominal", "sort": order, "title": None,
                       "axis": None, "scale": {"paddingInner": 0.22}}},
    "layer": [
        {"mark": {"type": "text", "align": "right", "x": P1_TEXT, "dy": -22,
                  "fontSize": 13, "fontWeight": "bold", "color": FG, "limit": P1_TEXT},
         "encoding": {"text": {"field": "model"}}},
        {"mark": {"type": "text", "align": "right", "x": P1_TEXT, "dy": -7,
                  "fontSize": 11, "color": MUTED, "limit": P1_TEXT},
         "encoding": {"text": {"field": "detail"}}},
        {"mark": {"type": "text", "align": "right", "x": P1_TEXT, "dy": 7,
                  "fontSize": 11, "color": PAIR_INK, "limit": P1_TEXT},
         "encoding": {"text": {"field": "pair"}}},
        {"mark": {"type": "text", "align": "right", "x": P1_TEXT, "dy": 21,
                  "fontSize": 11, "color": FG, "limit": P1_TEXT},
         "encoding": {"text": {"field": "earlier"}}},
    ],
}
p1_bars = {
    "width": P1_BARS, "height": len(peak) * ROWH1,
    "data": {"values": p1},
    "encoding": {"y": {"field": "model", "type": "nominal", "sort": order, "title": None,
                       "axis": None, "scale": {"paddingInner": 0.22}}},
    "layer": [
        {"mark": {"type": "bar", "height": 20, "cornerRadiusEnd": 3},
         "encoding": {"x": {"field": "tps", "type": "quantitative",
                            "title": "peak generation / decode (tokens per second)",
                            "scale": PEAK_SCALE, "axis": PEAK_TICKS},
                      "color": {"field": "family", "type": "nominal",
                                "scale": {"domain": list(FAM), "range": [FAM[k] for k in FAM]},
                                "legend": {"title": "family", "labelFontSize": 11, "labelColor": FG, "titleColor": FG,
                                           "orient": "bottom", "direction": "horizontal", "columns": 8,
                                           "offset": 16, "symbolSize": 110}}}},
        {"mark": {"type": "text", "align": "left", "dx": 6, "fontSize": 12.5,
                  "fontWeight": "bold", "color": FG},
         "encoding": {"x": {"field": "tps", "type": "quantitative"},
                      "text": {"field": "tps", "type": "quantitative", "format": ".1f"}}},
        {"transform": [{"filter": "datum.inside"}],
         "mark": {"type": "text", "align": "left", "x": 7, "fontSize": 11.5, "fontWeight": "bold"},
         "encoding": {"text": {"field": "size"},
                      "color": {"condition": {"test": "datum.family === 'gemma'", "value": "#ffffff"}, "value": BG}}},
        *({"transform": [{"filter": f"!datum.inside && {_wide}"}],
           "mark": {"type": "text", "align": "left", "dx": _dx, "fontSize": 11.5, "color": FG},
           "encoding": {"x": {"field": "tps", "type": "quantitative"}, "text": {"field": "size"}}}
          for _wide, _dx in (("datum.tps < 99.95", 48), ("datum.tps >= 99.95", 57))),
    ],
}
_inventory_count = len({r['model'] for r in _inventory})
_eligible_count = len({r['model'] for r in _inventory if r['metric'] in ('generation', 'decode')})
_peak_census = (f"Best recorded generation/decode rows: {len(peak)} plotted of {_inventory_count} tags "
                f"({_eligible_count} eligible; {_inventory_count - _eligible_count} prefill-only). "
                "Mixed stacks and boxes.")
_no_bar = sorted(set(_SIL) - {ALIAS.get(m, m) for m, *_ in peak})
_peak_left_out = [f"Eligible but not plotted: {m}, {LEFT_OUT.get(m, 'no reason recorded')}." for m in _no_bar]

panel1 = {
    "title": {"text": "Local model throughput — two-box operating log",
              "subtitle": [_peak_census, *_peak_left_out,
                           "Directional operating data, not a controlled cross-vendor benchmark.",
                           "In or beside each bar: the size of the model file / the memory of the card or cards it ran on.",
                           "Each row names the GPU that measurement ran on. Placement is a property of the run, not the model:",
                           "ollama packs by free VRAM at load time, so a model that fits one card may still span two.",
                           f"Yellow line: a pair of its own, on both RTX 5060 Ti of Box A and on one, same quant and program (n={PAIR_RUNS} each; {PAIR_DAY} unless it says so).",
                           "In it llama.cpp stands for the decode speed of llama-bench, ollama for the generation speed of its requests.",
                           "The bar above it can be a run on another box, or with another quant or program.",
                           "White line under it: the best result of the same tag before that day, where a newer run took its place."],
              "anchor": "start", "color": FG, "fontSize": 19, "subtitleColor": MUTED,
              "subtitleFontSize": 11.5},
    "hconcat": [p1_text, p1_bars], "spacing": 14,
}

ROWH2 = 46
P2_TEXT = 385
p2_text = {
    "width": P2_TEXT, "height": len(p2) * ROWH2,
    "data": {"values": p2},
    "encoding": {"y": {"field": "change", "type": "nominal", "sort": [r["change"] for r in p2],
                       "title": None, "axis": None, "scale": {"paddingInner": 0.25}}},
    "layer": [
        {"mark": {"type": "text", "align": "right", "x": P2_TEXT, "dy": -6,
                  "fontSize": 11.5, "color": FG, "limit": P2_TEXT},
         "encoding": {"text": {"field": "change"}}},
        {"mark": {"type": "text", "align": "right", "x": P2_TEXT, "dy": 8,
                  "fontSize": 11, "color": MUTED, "limit": P2_TEXT},
         "encoding": {"text": {"field": "note"}}},
    ],
}
# Blue and orange, with a shape of their own: green and red are hard to tell apart for a colour-blind reader.
DIRSCALE = {"domain": ["gain", "loss"], "range": ["#4cc9f0", "#ff9f43"]}
DIRSHAPE = {"domain": ["gain", "loss"], "range": ["circle", "diamond"]}
p2_plot = {
    "width": 440, "height": len(p2) * ROWH2,
    "data": {"values": p2},
    "encoding": {"y": {"field": "change", "type": "nominal", "sort": [r["change"] for r in p2],
                       "title": None, "axis": None, "scale": {"paddingInner": 0.25}}},
    "layer": [
        {"mark": {"type": "rule", "size": 3, "color": "#4a5266"},
         "encoding": {"x": {"field": "lo", "type": "quantitative", "title": "tokens per second",
                            "scale": AB_SCALE, "axis": AB_TICKS},
                      "x2": {"field": "hi"}}},
        {"mark": {"type": "point", "filled": True, "opacity": 1, "size": 140, "color": "#6b7280"},
         "encoding": {"x": {"field": "before", "type": "quantitative"}}},
        {"mark": {"type": "point", "filled": True, "opacity": 1, "size": 200},
         "encoding": {"x": {"field": "after", "type": "quantitative"},
                      "shape": {"field": "dir", "type": "nominal", "scale": DIRSHAPE, "legend": None},
                      "color": {"field": "dir", "type": "nominal", "scale": DIRSCALE, "legend": None}}},
        {"mark": {"type": "text", "align": "left", "dx": 14, "fontSize": 13.5, "fontWeight": "bold"},
         "encoding": {"x": {"field": "hi", "type": "quantitative"}, "text": {"field": "dlabel"},
                      "color": {"field": "dir", "type": "nominal", "scale": DIRSCALE, "legend": None}}},
    ],
}
panel2 = {
    "title": {"text": f"Speed before and after — {len(p2)} A/B pairs, same task on both sides",
              "subtitle": [*sub2.split("\n"),
                           f"Grey dot = before. Blue dot = after, faster. Orange diamond = after, not faster: {len(neg)} of {len(p2)}.",
                           "Rows marked PREFILL are prompt processing, not decode: they share the axis, but the two kinds of speed are not comparable."],
              "anchor": "start", "color": FG, "fontSize": 17, "subtitleColor": MUTED,
              "subtitleFontSize": 11.5},
    "hconcat": [p2_text, p2_plot], "spacing": 14,
}

panel3 = {
    "title": {"text": "Weights on disk vs VRAM actually occupied (Box A, both RTX 5060 Ti added up)",
              "subtitle": ["Runtime overhead is KV cache + engine and does NOT scale with weight size:",
                           "deepseek-r1:14b takes about twice the size of its 9 GB file.",
                           "File sizes are decimal GB as ollama lists them (23 GB is cut, not rounded), memory is GiB; the bars are all in GiB.",
                           "The first three are the models of one ollama bake-off; other models were not part of it.",
                           f"Qwen4 ran on llama.cpp with a context of {QWEN4_VRAM_RUN['context']:,} tokens ({QWEN4_VRAM_RUN['day']}), with a desktop session on one of the cards.",
                           "Its n-gram table stays in host RAM on purpose, so its memory is smaller than its file and says nothing about the others."],
              "anchor": "start", "color": FG, "fontSize": 16, "subtitleColor": MUTED, "subtitleFontSize": 11},
    "width": 730, "height": 235,
    "data": {"values": p3},
    "encoding": {"y": {"field": "model", "type": "nominal", "title": None, "sort": vram_order,
                       "axis": {"labelFontSize": 12, "labelColor": FG}},
                 "yOffset": {"field": "kind"}},
    "layer": [
        {"mark": {"type": "bar", "height": 20},
         "encoding": {"x": {"field": "gib", "type": "quantitative", "title": "gibibytes (GiB)",
                            "scale": {"domain": [0, 36]}, "axis": {"tickCount": 9}},
                      "color": {"field": "kind", "type": "nominal",
                                "scale": {"domain": ["weights on disk", "VRAM occupied"],
                                          "range": ["#4cc9f0", "#f7b801"]},
                                "legend": {"title": None, "labelFontSize": 11, "labelColor": FG, "orient": "bottom",
                                           "direction": "horizontal"}}}},
        {"mark": {"type": "text", "align": "left", "dx": 6, "fontSize": 11.5, "color": FG},
         "encoding": {"x": {"field": "gib", "type": "quantitative"}, "text": {"field": "lbl"}}},
    ],
}

# ---------------------------------------------------------------- new two-box panels
# ★ Every pair here must compare the SAME metric. It did not: the box-a cells are
# metric=generation while the box-b cells were metric=decode, so a "different silicon"
# picture was really generation-vs-decode. Box-b now uses its generation rows.
COLOURS4 = ["#abb0ba", "#08914d", "#f2e35f", "#d025c2"]     # far enough apart for colour-blind readers too; a test measures it
SIDES4 = ["Box A · August 2026", "Box A · one RTX 5060 Ti", "Box A · both RTX 5060 Ti", "Box B · R9700"]
p4 = [
    {"model": "gemma4:26b-a4b-it-qat", "side": "Box A · August 2026", "tps": 83.3, "label": ["83.3", "n=1"]},
    {"model": "gemma4:26b-a4b-it-qat", "side": "Box A · one RTX 5060 Ti", "tps": 76.09, "label": ["76.09", "n=2"]},
    {"model": "gemma4:26b-a4b-it-qat", "side": "Box A · both RTX 5060 Ti", "tps": 109.48, "label": ["109.48", "n=2"]},
    {"model": "gemma4:26b-a4b-it-qat", "side": "Box B · R9700", "tps": 105.2, "label": ["105.2", "n=2"]},
    {"model": "gemma4:31b-it-qat", "side": "Box A · August 2026", "tps": 18.2, "label": ["18.2", "n=1"]},
    {"model": "gemma4:31b-it-qat", "side": "Box A · one RTX 5060 Ti", "tps": 5.19, "label": ["5.19", "n=2"]},
    {"model": "gemma4:31b-it-qat", "side": "Box A · both RTX 5060 Ti", "tps": 21.4, "label": ["21.4", "n=2"]},
    {"model": "gemma4:31b-it-qat", "side": "Box B · R9700", "tps": 28.25, "label": ["28.25", "n=2"]},
    {"model": "qwen3-coder:30b", "side": "Box A · August 2026", "tps": 35.6, "label": ["35.6", "n=1"]},
    {"model": "qwen3-coder:30b", "side": "Box A · one RTX 5060 Ti", "tps": 66.92, "label": ["66.92", "n=2"]},
    {"model": "qwen3-coder:30b", "side": "Box A · both RTX 5060 Ti", "tps": 135.4, "label": ["135.4", "n=2"]},
    {"model": "qwen3-coder:30b", "side": "Box B · R9700", "tps": 111.7, "label": ["111.7", "n=1"]},
    {"model": "qwen3.8:27b", "side": "Box A · August 2026", "tps": 21.2, "label": ["21.2", "n=1"]},
    {"model": "qwen3.8:27b", "side": "Box A · one RTX 5060 Ti", "tps": 9.88, "label": ["9.88", "n=2"]},
    {"model": "qwen3.8:27b", "side": "Box A · both RTX 5060 Ti", "tps": 22.48, "label": ["22.48", "n=2"]},
    {"model": "qwen3.8:27b", "side": "Box B · R9700", "tps": 46.0, "label": ["46.0", "n=1"]},
]
panel4a = {
    "width": 800, "height": 300, "data": {"values": p4},
    "encoding": {"x": {"field": "model", "type": "nominal", "title": None, "axis": {"labelAngle": 0, "labelLimit": 260, "labelFontSize": 12}}, "xOffset": {"field": "side", "sort": SIDES4}},
    "layer": [
        {"mark": {"type": "bar", "cornerRadiusEnd": 3},
         "encoding": {"y": {"field": "tps", "type": "quantitative", "title": "tokens per second", "scale": {"domain": [0, 160]}},
                      "color": {"field": "side", "type": "nominal", "scale": {"domain": SIDES4, "range": COLOURS4}, "legend": {"title": None, "orient": "bottom", "labelFontSize": 12}}}},
        {"mark": {"type": "text", "baseline": "bottom", "dy": -16, "fontSize": 11.5, "lineHeight": 13, "color": FG},
         "encoding": {"y": {"field": "tps", "type": "quantitative"}, "text": {"field": "label"}}},
    ],
}
# The two LFM models on the cards of both boxes: the same two files, read from the log.
LFM4 = ("LFM2.5-8B-A1B", "LFM2.5-24B-A2B")
LFM_WORK = {"decode": "128 tokens out", "prefill": "4096-token prompt"}
# What a condition says between the runs and the workload, and after the workload. Chart and README state it, so it is one list for each box.
LFM_SETUP = {"box-a": ("CUDA", WHOLE, "a desktop session on one of the cards"), "box-b": ("Vulkan", WHOLE, "no other model on the card")}
LFM_SIDES = {("box-a", "dgpu-a"): SIDES4[1], ("box-a", "both-dgpu"): SIDES4[2], ("box-b", "dgpu-b"): SIDES4[3]}


def _lfm_cells():
    """The decode and prefill rows of the LFM models, one for each place, all with one quant, one n and all layers on the GPU."""
    cells = {}
    for number, r in enumerate(_inventory, 1):
        side = LFM_SIDES.get((r["box"], r["device"]))
        if r["model"] not in LFM4 or r["source"] not in {*CARDS_SOURCES, R9700_SOURCE}:
            continue
        key = (r["model"], r["metric"], side)
        if side is None or r["metric"] not in ("decode", "prefill") or key in cells or WHOLE not in r["condition"].split("; "):
            _invalid(LOG, f"row {number}: {key} is there twice, or it is not a run of chart 04 with all layers on the GPU")
        # Word for word, so that no clause can be added, lost or changed under a picture that states the setup.
        wanted = [f"{r['source'][:10]} llama-bench, {r['n_runs_for_model']} repetitions, {LFM_SETUP[r['box']][0]}", *LFM_SETUP[r["box"]][1:],
                  LFM_WORK[r["metric"]], *([RUN_CARDS[r["device"]]] if r["box"] == "box-a" else [])]
        if r["condition"].split("; ") != wanted or (r["source"] == R9700_SOURCE) != (r["box"] == "box-b"):
            _invalid(LOG, f"row {number}: the condition of {key} does not give the day, runs, backend and workload that chart 04 states")
        cells[key] = r
    if len(cells) != len(LFM4) * 2 * len(LFM_SIDES) or len({(r["quant"], r["n_runs_for_model"]) for r in cells.values()}) != 1:
        _invalid(LOG, "chart 04 needs decode and prefill of both LFM models in three places, with one quant and one n")
    # Two boxes with one build each, and not the same one: the text under the picture says that the builds differ.
    # A build is its number: the same one with other words behind it is no second build.
    named = [(r["box"], re.match(r"llama\.cpp b(\d+)(?!\S)", r["serving_stack"], re.ASCII)) for r in cells.values()]
    builds = {(box, int(build[1])) for box, build in named if build}
    if not all(build for _, build in named) or len(builds) != 2 or len({number for _, number in builds}) != 2:
        _invalid(LOG, "chart 04 names one llama.cpp build for each box, the LFM rows have others")
    return cells


lfm_cells = _lfm_cells()
p4_lfm = [{"model": m, "metric": metric, "side": side, "tps": float(r["tok_per_sec"]), "label": f"{float(r['tok_per_sec']):,.0f}"}
          for (m, metric, side), r in lfm_cells.items()]
_lfm_builds = {box: "/".join(sorted({r["serving_stack"].split(" (")[0] for r in lfm_cells.values() if r["box"] == box})) for box in ("box-a", "box-b")}
_lfm_n = next(iter(lfm_cells.values()))["n_runs_for_model"]


# Qwen4 beside them: one file, one llama.cpp build on both boxes. On one card it does not fit whole, which its label marks.
p4_qwen = []
for _metric in LFM_WORK:
    for (_box, _device), _side in LFM_SIDES.items():
        _layers = QWEN4_ONE_CARD_LAYERS if _device == "dgpu-a" else 0
        _tps = float(_qwen4_bench(_metric, _box, _device, "UD-IQ4_XS", _layers)["tok_per_sec"])
        p4_qwen.append({"model": QWEN4, "metric": _metric, "side": _side, "tps": _tps, "label": f"{_tps:,.0f}" + ("*" if _layers else "")})


def _lfm_facet(metric, title):
    """One of the two pictures under chart 04. Its bars start at zero, and the colours are those of the picture above."""
    rows = [r for r in p4_lfm + p4_qwen if r["metric"] == metric]
    base = {"x": {"field": "model", "type": "nominal", "sort": [*LFM4, QWEN4], "title": None,
                  "axis": {"labelAngle": 0, "labelLimit": 260, "labelFontSize": 12}},
            "xOffset": {"field": "side", "sort": SIDES4[1:], "scale": {"domain": SIDES4[1:]}},
            "y": {"field": "tps", "type": "quantitative", "title": "tokens per second",
                  "scale": {"domain": [0, max(r["tps"] for r in rows) * 1.12]}}}
    return {"title": {"text": title, "color": FG, "fontSize": 13, "anchor": "start"},
            "width": 405, "height": 210, "data": {"values": rows},
            "layer": [{"mark": {"type": "bar", "cornerRadiusEnd": 3},
                       "encoding": {**base, "color": {"field": "side", "type": "nominal", "legend": None,
                                                      "scale": {"domain": SIDES4, "range": COLOURS4}}}},
                      {"mark": {"type": "text", "baseline": "bottom", "dy": -4, "fontSize": 10.5, "color": FG},
                       "encoding": {**base, "text": {"field": "label"}}}]}


panel4 = {
    "title": {"text": "Generation speed by box — same model tag, two machines",
              "subtitle": ["Each bar is one row of the published CSV with its n. The two machines differ in cards and in serving stacks: no controlled benchmark.",
                           "Green and yellow: Box A on 2026-12-29, ollama 0.40.12, the same requests on one card and on both. On both cards all layers were on the GPUs.",
                           "On one card a part of each of the four models was on the CPU. gemma4:26b too: ollama put it there, llama-bench did not (chart 11).",
                           "Grey: runs of August 2026. gemma4:26b is labelled as on one card. The files of the other three do not fit one card,",
                           "and where these runs were placed was not recorded. qwen3-coder:30b reached 128.1 one day before its grey bar, on both cards:",
                           "do not read its August pair as Box B being faster. Magenta: also August 2026.",
                           "The two boxes hold two different files as qwen3.8:27b, and only the one on Box B is set to draft tokens with its MTP head."],
              "anchor": "start", "color": FG, "fontSize": 18, "subtitleColor": MUTED, "subtitleFontSize": 11.5},
    "vconcat": [panel4a, {
        "title": {"text": "The two LFM2.5 models and Qwen4, the same files in all three places",
                  "subtitle": [f"LFM2.5: llama-bench, 2026-12-29 and 2026-12-30, n={_lfm_n}. Box A: {_lfm_builds['box-a']} with CUDA. Box B: {_lfm_builds['box-b']} with Vulkan.",
                               "All layers of the LFM2.5 models are on the GPUs.",
                               f"Qwen4 UD-IQ4_XS: llama-bench, {QWEN4_BUILD.split()[1]} in all three places, n={_q4_n['both-dgpu']} on Box A and n={_q4_n['dgpu-b']} on Box B. One card and R9700: {_q4_day['dgpu-a']}, both cards: {_q4_day['both-dgpu']}.",
                               f"* On one card the experts of {QWEN4_ONE_CARD_LAYERS} of its layers are on the CPU. Its n-gram table is in host RAM in all three places.",
                               "Colours as above; the backends differ, and for LFM2.5 the builds too, so this is no controlled benchmark either."],
                  "anchor": "start", "color": FG, "fontSize": 15, "subtitleColor": MUTED, "subtitleFontSize": 11.5},
        "hconcat": [_lfm_facet("decode", "Decode, 128 tokens out"), _lfm_facet("prefill", "Prompt processing, 4,096 tokens in")],
        "spacing": 30, "resolve": {"scale": {"xOffset": "independent"}}}],
    "resolve": {"scale": {"xOffset": "independent"}},
    "spacing": 34,
}
p5 = [
    {"model": "qwen3-coder:30b", "device": "dgpu-b", "tps": 135.5, "label": "135.5  n=2", "ratio": "1.63×"},
    {"model": "qwen3-coder:30b", "device": "igpu", "tps": 83.0, "label": "83.0  n=2", "ratio": ""},
    {"model": "gemma4:26b-a4b-it-qat", "device": "dgpu-b", "tps": 109.05, "label": "109.05  n=2", "ratio": "1.63×"},
    {"model": "gemma4:26b-a4b-it-qat", "device": "igpu", "tps": 67.1, "label": "67.1  n=2", "ratio": ""},
    {"model": "qwen3.8:27b", "device": "dgpu-b", "tps": 54.35, "label": "54.35  n=2", "ratio": "2.30×"},
    {"model": "qwen3.8:27b", "device": "igpu", "tps": 23.6, "label": "23.6  n=2", "ratio": ""},
    {"model": "gemma4:31b-it-qat", "device": "dgpu-b", "tps": 28.35, "label": "28.35  n=2", "ratio": "2.36×"},
    {"model": "gemma4:31b-it-qat", "device": "igpu", "tps": 12.0, "label": "12.0  n=2", "ratio": ""},
]
# Qwen4 on the same two GPUs, months later and with llama-bench: a picture of its own, read from the log.
P5_QUANTS = (("UD-IQ4_XS", 0), ("UD-Q4_K_M", 0), ("UD-Q5_K_M", 0), ("UD-Q6_K", 0), ("Q8_0", 8))
p5_qwen = []
for _quant, _layers in P5_QUANTS:
    _pair = {d: _qwen4_bench("decode", "box-b", d, _quant, _layers if d == "dgpu-b" else 0) for d in ("dgpu-b", "igpu")}
    for _device, _row in _pair.items():
        _tps = float(_row["tok_per_sec"])
        p5_qwen.append({"model": _quant + ("*" if _layers else ""), "device": _device, "tps": _tps, "label": f"{_tps:g}",
                        "ratio": f"{_tps / float(_pair['igpu']['tok_per_sec']):.2f}×" if _device == "dgpu-b" else ""})


def _split_bars(rows, order, width, height):
    """Bars of the discrete and the integrated GPU of Box B, with the speed on each and the ratio over the pair."""
    base = {"x": {"field": "model", "type": "nominal", "title": None, "sort": order, "axis": {"labelAngle": 0, "labelLimit": 300, "labelFontSize": 11}},
            "xOffset": {"field": "device", "sort": ["dgpu-b", "igpu"]}}
    speed = {"field": "tps", "type": "quantitative"}
    return {
        "width": width, "height": height, "data": {"values": rows}, "encoding": base,
        "layer": [
            {"mark": {"type": "bar", "cornerRadiusEnd": 3},
             "encoding": {"y": {**speed, "title": "tokens per second", "scale": {"domain": [0, max(r["tps"] for r in rows) * 1.16]}},
                          "color": {"field": "device", "type": "nominal", "scale": {"domain": ["dgpu-b", "igpu"], "range": ["#f7b801", "#4cc9f0"]},
                                    "legend": {"title": None, "orient": "bottom", "labelLimit": 400,
                                               "labelExpr": "datum.value === 'dgpu-b' ? 'Radeon R9700, a card of its own' : 'Radeon 8060S, built into the processor'"}}}},
            {"mark": {"type": "text", "dy": -7, "fontSize": 10.5, "color": FG}, "encoding": {"y": speed, "text": {"field": "label"}}},
            {"transform": [{"filter": "datum.device === 'dgpu-b'"}], "mark": {"type": "text", "dy": -29, "fontSize": 11.5, "fontWeight": "bold", "color": MUTED},
             "encoding": {"y": speed, "text": {"field": "ratio"}}},
        ],
    }


panel5 = {
    "title": {"text": "Box B: the R9700 card against the graphics in its processor",
              "subtitle": ["The bold factor is the card over the processor graphics. Two reps per device, one harness, one sitting (2026-08-22):",
                           "same prompt, the same context of 32,768 tokens on both, at most 200 tokens out, model unloaded between them.",
                           "Quality is a separate measurement of 8 tasks: 8 of 8 for three models, 6 of 8 for qwen3-coder:30b."],
              "anchor": "start", "color": FG, "fontSize": 18, "subtitleColor": MUTED, "subtitleFontSize": 11.5},
    "vconcat": [_split_bars(p5, {"field": "tps", "op": "max", "order": "descending"}, 900, 290), {
        "title": {"text": "Qwen4-35B-A3B on the same two GPUs, by quant",
                  "subtitle": [f"llama-bench, decode of 128 tokens, {_q4_day['igpu']}, {QWEN4_BUILD} with Vulkan, n={_q4_n['igpu']}, MTP off. Another tool and another day: do not compare with the bars above.",
                               "The n-gram table of the model is in host RAM on both. * Q8_0 does not fit the discrete GPU whole: the experts of 8 layers are on the CPU there."],
                  "anchor": "start", "color": FG, "fontSize": 15, "subtitleColor": MUTED, "subtitleFontSize": 11.5},
        **_split_bars(p5_qwen, [q + ("*" if n else "") for q, n in P5_QUANTS], 900, 230)}],
    "resolve": {"scale": {"x": "independent", "xOffset": "independent", "y": "independent", "color": "shared"}},
    "spacing": 34,
}


# ---------------------------------------------------------------- consistency gate
def _verify_against_csv():
    """The CSV is the record; this script is a view of it. Two copies of a number that can drift
    silently is exactly the defect this repo argues against — so fail loudly instead of rendering
    a stale chart."""
    import collections
    best = collections.defaultdict(float)
    values = set()
    for r in _inventory:
        if r["metric"] in ("generation", "decode"):
            best[r["model"]] = max(best[r["model"]], float(r["tok_per_sec"]))
            values.add((r["model"], float(r["tok_per_sec"])))
    alias = ALIAS
    bad = []
    for name, v, _fam, _detail in peak:
        key = alias.get(name, name)
        if key not in best:
            bad.append(f"{name}: not present in CSV"); continue
        if abs(best[key] - v) > 0.005:  # was 0.051 — wide enough to hide a rounded hand-pin
            bad.append(f"{name}: chart {v} vs CSV {best[key]}")
    # Each side of a before/after pair is read from its own log row (`_logged`, `_qwen4_bench`, `_qwen4_draft`). Its axis is a
    # generic "tokens per second" that legitimately carries decode rows AND prefill A/B rows, so a prefill-sourced bar must
    # say so in its own label.
    allvals = {}
    for r in _inventory:
        allvals.setdefault(float(r["tok_per_sec"]), set()).add(r["metric"])
    for lab, b, a, _grp, _note in ab:
        # The drafting pairs, and only they, are read from qwen4_mtp.csv: each has to be its own row's.
        drafted = next(((_drafts[p, "off"], _drafts[p, "on"]) for p in ("code", "prose") if lab.endswith(f"drafting with MTP, {p}")), None)
        for i, v in enumerate((b, a)):
            metrics = ({"decode"} if v == drafted[i] else None) if drafted else allvals.get(v)
            if metrics is None:
                bad.append(f"before/after '{lab}': {v} is not in the CSV record")
            elif metrics == {"prefill"} and "prefill" not in lab.lower():
                bad.append(f"before/after '{lab}': {v} is a PREFILL row in the CSV but the label "
                           f"does not say so — it shares an axis with decode bars")
    for row in p4 + p5:
        if (row["model"], row["tps"]) not in values:
            bad.append(f"{row['model']}: chart {row['tps']} not present in CSV")
    # ★ The gate above compares the chart to the CSV — it CANNOT catch an error present in BOTH.
    # It did not: a pp2048 (prompt-processing) row carried metric=generation, so chart and CSV
    # agreed with each other and disagreed with reality. Verify the CLAIM, not just the copy:
    # a row whose own condition text names a prompt-processing measurement may not be charted
    # as generation/decode.
    import re as _re
    _PP = _re.compile(r"\bpp\d+\b|prompt[- ]processing|\bprefill\b", _re.I)
    for r in _inventory:
        if r["metric"] in ("generation", "decode") and _PP.search(r["condition"] + " " + r["source"]):
            bad.append(f"{r['model']}: metric={r['metric']} but condition names a prompt-processing "
                       f"measurement ({r['condition'][:60]}...) — prefill is not decode")
    if bad:
        sys.stderr.write("make_charts: chart table DISAGREES with the CSV record:\n")
        for b in bad: sys.stderr.write(f"  - {in_line(b)}\n")
        sys.exit(1)
    print(f"consistency gate: OK — {len(peak)} peak rows and {len(p4) + len(p5)} two-box rows match the CSV record")

_verify_against_csv()


# ---------------------------------------------------------------- power-study CSV and panel
POWER_COLUMNS = set('date box device model arch metric condition voltage_offset_mv power_cap_w n tok_per_sec tok_source watts_med watts_max temp_max_c temp_kind sclk_med_mhz sclk_min_mhz gen_tokens prompt_tok_per_sec gen_tok_per_sec hashes serving_stack notes source_kind power_scope'.split())
POWER_KEY = ('date', 'box', 'device', 'model', 'metric', 'condition')
# The cells whose own spelling says how far they were rounded: _published_tolerance counts the digits
# after the point. `10641e-2` has no point and would be read as rounded to a whole number.
ROUNDED_COLUMNS = ('tok_per_sec', 'prompt_tok_per_sec', 'gen_tok_per_sec', 'watts_med', 'watts_max',
                   'sclk_med_mhz', 'sclk_min_mhz')
NO_UNDERVOLT = 'undervolt: not yet measured'


def _power_error(message):
    sys.stderr.write(f'make_charts: power CSV invalid: {in_line(message)}; images not refreshed\n')
    sys.exit(1)


# The stock bars of chart 06, each with the server that its caption names. The days are compared after the raw records.
POWER_CELL = ('box', 'model', 'arch', 'metric', 'serving_stack')
POWER_DAY = '2026-09-06'
POWER_OLLAMA = 'ollama 0.33.2'
POWER_QWEN4 = 'qwen4:35b-a3b-q4_K_M'
POWER_QWEN4_DAY = '2026-12-30'
POWER_QWEN4_OLLAMA = 'ollama 0.40.21'
POWER_QWEN4_DRAFT = 'drafting up to 4 tokens with the MTP head'
POWER_QWEN4_NOTE = f'{POWER_QWEN4_DRAFT} of the file (model definition and server log)'
POWER_BACKEND = {'box-a': 'CUDA', 'box-b': 'Vulkan (RADV GFX1201)'}
POWER_STOCK = {(b, model, a, m, f'{POWER_OLLAMA} over {POWER_BACKEND[b]}')
               for b in POWER_BACKEND for a, model in (('moe', 'gemma4:26b-a4b-it-qat'), ('dense', 'qwen3.8:27b'))
               for m in ('decode', 'prefill')} | {
    ('box-b', POWER_QWEN4, 'moe', m, f'{POWER_QWEN4_OLLAMA} over {POWER_BACKEND["box-b"]}')
    for m in ('decode', 'prefill')}
POWER_SUMMARIES = len(POWER_STOCK) + 2     # and the sustain and parity rows, which are not drawn


def _read_power_csv():
    """Validate configuration summaries; plotting never reads the raw JSONL.

    The initial study has a fixed protocol (five measured short requests, 107
    sustained requests, three parity requests). Hash denominators also check n.
    Future accepted settings need explicit acceptance/evidence columns; a
    negative offset by itself cannot establish output stability.
    """
    try:
        with open(os.path.join(SOURCE_DIR, 'power_undervolt.csv'), newline='') as f:
            reader = csv.DictReader(f)
            if not POWER_COLUMNS.issubset(reader.fieldnames or []):
                raise ValueError('required columns missing')
            rows = list(reader)
        seen = set()
        for r in rows:
            if None in r or any(r.get(k) is None for k in POWER_COLUMNS):
                raise ValueError('ragged CSV row')
            key = tuple(r[k] for k in POWER_KEY)
            if key in seen:
                raise ValueError(f'duplicate configuration {key}')
            seen.add(key)
            if r['box'] not in ('box-a', 'box-b'):
                raise ValueError(f'unknown box in {key}')
            a = r['box'] == 'box-a'
            if r['device'] != ('both-dgpu' if a else 'dgpu-b'):
                raise ValueError(f'device does not identify measured placement: {key}')
            if r['power_scope'] != ('sum_two_cards' if a else 'single_board'):
                raise ValueError(f'wrong power scope: {key}')
            if r['temp_kind'] != ('nvidia-smi' if a else 'junction'):
                raise ValueError(f'wrong temperature sensor: {key}')
            if r['arch'] not in ('moe', 'dense') or r['metric'] not in ('decode', 'prefill'):
                raise ValueError(f'unknown architecture/metric: {key}')
            for field in ('tok_per_sec', 'prompt_tok_per_sec', 'gen_tok_per_sec',
                          'watts_med', 'watts_max', 'sclk_med_mhz', 'sclk_min_mhz',
                          'temp_max_c', 'power_cap_w'):
                if field in ROUNDED_COLUMNS and not re.fullmatch(r'[0-9]+(\.[0-9]+)?', r[field].strip()):
                    raise ValueError(f'{field}={r[field]!r} is not plain digits with at most one point: {key}')
                r[field] = float(r[field])
                if not math.isfinite(r[field]) or r[field] <= 0:
                    raise ValueError(f'{field} must be finite and positive: {key}')
            for field in ('n', 'gen_tokens'):
                r[field] = int(r[field])
                if r[field] <= 0:
                    raise ValueError(f'{field} must be a positive integer: {key}')
            if r['watts_med'] > r['watts_max'] or r['sclk_min_mhz'] > r['sclk_med_mhz']:
                raise ValueError(f'median outside min/max: {key}')
            if not r['serving_stack'] or not r['source_kind'] or not r['notes']:
                raise ValueError(f'missing provenance: {key}')
            offset = None if r['voltage_offset_mv'] == '' else float(r['voltage_offset_mv'])
            if offset is not None and not math.isfinite(offset):
                raise ValueError(f'non-finite voltage offset: {key}')
            r['voltage_offset_mv'] = offset
            cond = r['condition']
            if cond.startswith('uv-'):
                if offset is None or offset >= 0 or cond != f'uv{offset:g}' or a:
                    raise ValueError(f'undervolt must name a negative Box B offset: {key}')
                if r.get('verdict') != 'accepted' or not all(r.get(k) for k in ('correctness_ref', 'hot_run_ref')):
                    raise ValueError(f'undervolt lacks setting-specific acceptance evidence: {key}')
            elif cond in ('stock', 'stock_sustain', 'overdrive_exposed'):
                if offset != (None if a else 0):
                    raise ValueError(f'wrong stock voltage metadata: {key}')
                expected_n = {'stock': 5, 'stock_sustain': 107, 'overdrive_exposed': 3}[cond]
                if r['n'] != expected_n:
                    raise ValueError(f'n differs from the recorded study protocol: {key}')
                if cond != 'stock' and (a or r['metric'] != 'decode' or r['arch'] != 'dense'):
                    raise ValueError(f'wrong sustain/parity identity: {key}')
            else:
                raise ValueError(f'unknown condition: {key}')
            if r['power_cap_w'] != (180 if a else 300):
                raise ValueError(f'wrong applied cap: {key}')
            prefill = r['metric'] == 'prefill'
            source = 'prompt' if prefill else 'gen'
            # Its value is checked against the raw runs, in _verify_power_against_raw.
            if r['tok_source'] != source:
                raise ValueError(f'metric/source disagreement: {key}')
            expected_gen = 32 if prefill else 512 if cond == 'stock_sustain' else 256
            if r['gen_tokens'] != expected_gen:
                raise ValueError(f'wrong requested generation length: {key}')
            if prefill:
                if r['hashes'] != 'n/a (nonce)':
                    raise ValueError(f'nonced prefill cannot claim a hash pass: {key}')
            else:
                if re.search(r'\bpp\d+\b|prompt[- ]processing|\bprefill\b', r['notes'], re.I):
                    raise ValueError(f'decode row describes prompt processing: {key}')
                hashes = re.fullmatch(r'(\d+)/(\d+)', r['hashes'])
                if not hashes or not (0 <= int(hashes[1]) <= int(hashes[2]) == r['n']):
                    raise ValueError(f'hash count disagrees with n: {key}')
        stock = [tuple(r[k] for k in POWER_CELL) for r in rows if r['condition'] == 'stock']
        if sorted(stock) != sorted(POWER_STOCK):
            raise ValueError(f'the stock bars must be the {len(POWER_STOCK)} measured cells; not measured: '
                             f'{sorted(set(stock) - POWER_STOCK)}, missing: {sorted(POWER_STOCK - set(stock))}')
        for r in rows:
            # The note is a list of fields. The whole field counts, so a note that denies the drafting does not pass.
            if r['model'] == POWER_QWEN4 and POWER_QWEN4_NOTE not in r['notes'].split('; '):
                raise ValueError(f'the caption says that Qwen4 drafts, and the notes do not: {r["box"]} {r["metric"]}')
        return rows
    except FileNotFoundError:
        sys.stderr.write('make_charts: power_undervolt.csv missing; images not refreshed\n')
        sys.exit(2)
    except (ValueError, KeyError, TypeError, csv.Error) as e:
        _power_error(str(e))


power_rows = _read_power_csv()
p6 = [dict(r, label=f"{r['tok_per_sec']:g}  n={r['n']}") for r in power_rows
      if r['condition'] == 'stock' or r['condition'].startswith('uv-')]
sub6 = NO_UNDERVOLT if not any(r['voltage_offset_mv'] is not None and r['voltage_offset_mv'] < 0 for r in power_rows) else 'Measured settings with recorded acceptance evidence; absent cells remain unmeasured'


def _power_facet(box, metric):
    rows = [r for r in p6 if r['box'] == box and r['metric'] == metric]
    # Same metric shares its zero-based domain across boxes; decode and prefill do not.
    scale, ticks = tps_axis([r['tok_per_sec'] * 1.15 for r in p6 if r['metric'] == metric],
                            step=25 if metric == 'decode' else 1000)
    title = 'Decode (generated tok/s)' if metric == 'decode' else 'Prefill 8k (prompt tok/s)'
    return {
        'title': {'text': title, 'color': FG, 'fontSize': 14, 'anchor': 'start'},
        'width': 460, 'height': 245, 'data': {'values': rows},
        'encoding': {
            'x': {'field': 'model', 'type': 'nominal', 'title': None,
                  'sort': sorted({r['model'] for r in rows}),
                  'axis': {'labelAngle': 0, 'labelLimit': 225, 'labelFontSize': 10}},
            'xOffset': {'field': 'condition', 'sort': sorted({r['condition'] for r in rows})}},
        'layer': [
            {'mark': {'type': 'bar', 'cornerRadiusEnd': 3},
             'encoding': {'y': {'field': 'tok_per_sec', 'type': 'quantitative',
                                'title': title, 'scale': scale, 'axis': ticks},
                          'color': {'field': 'condition', 'type': 'nominal',
                                    'scale': {'domain': sorted({r['condition'] for r in p6}),
                                              'range': [MUTED, '#f7b801', '#4cc9f0', '#b5179e', '#43e97b']},
                                    'legend': {'title': 'condition', 'orient': 'bottom'}}}},
            {'mark': {'type': 'text', 'dy': -9, 'fontSize': 12, 'fontWeight': 'bold', 'color': FG},
             'encoding': {'y': {'field': 'tok_per_sec', 'type': 'quantitative'}, 'text': {'field': 'label'}}},
        ]}


# The boxes have different numbers of models. One shared offset scale would give all bars the
# width that fits two models, and three of them would run into each other.
OWN_BAR_WIDTH = {'scale': {'xOffset': 'independent'}}

panel6 = {
    'title': {'text': 'Speed at stock power settings — baseline of the power study', 'subtitle': [sub6,
              'The bars are speeds; the measured watts and the long runs are in power_undervolt.csv. Decode and prefill are separate measurements.'],
              'anchor': 'start', 'fontSize': 19, 'color': FG, 'subtitleColor': MUTED, 'subtitleFontSize': 12},
    'vconcat': [
        {'title': {'text': 'Box A · 2 × RTX 5060 Ti',
                   'subtitle': ['stock only; no tuning planned · Qwen4 not measured in this study yet',
                                '180 W cap per card'],
                   'anchor': 'start', 'fontSize': 16, 'color': FG, 'subtitleColor': MUTED},
         'hconcat': [_power_facet('box-a', 'decode'), _power_facet('box-a', 'prefill')], 'spacing': 35,
         'resolve': OWN_BAR_WIDTH},
        {'title': {'text': 'Box B · Radeon AI PRO R9700',
                   'subtitle': [f'300 W board cap · {POWER_BACKEND["box-b"]}',
                                f'Qwen4: {POWER_QWEN4_DAY}, {POWER_QWEN4_OLLAMA}, {POWER_QWEN4_DRAFT} · '
                                f'other bars: {POWER_DAY}, {POWER_OLLAMA}',
                                'Different silicon and serving stack; an operating comparison'],
                   'anchor': 'start', 'fontSize': 16, 'color': FG, 'subtitleColor': MUTED},
         'hconcat': [_power_facet('box-b', 'decode'), _power_facet('box-b', 'prefill')], 'spacing': 35,
         'resolve': OWN_BAR_WIDTH}],
    'spacing': 45, 'resolve': {'scale': {'y': 'independent', 'xOffset': 'independent'}}}


def _published_tolerance(text):
    """Half a unit in the last published digit.

    A cell written as `2114` cannot be compared to a raw median of 2113.615 with a fixed
    tolerance without either rejecting honest rounding or swallowing a wrong digit. The
    precision of the published string is the tolerance: `2114` admits +/-0.5, `106.4`
    admits +/-0.05, so 106.9 against a raw 106.43 still fails.
    """
    text = (text or '').strip()
    if '.' in text:
        return 0.5 * (10 ** -len(text.split('.')[1]))
    return 0.5


def _rounds_to(value, text):
    """Whether a recomputed value rounds to the published string, half a unit included.

    106.35 rounds to `106.4`, but 106.4 - 106.35 is 0.05000000000001137 in binary
    floats, so a bare comparison refuses it. The slack is a few thousand float steps of the
    value itself: it settles that edge and is far below any digit a cell could publish.
    A value that is not finite rounds to nothing; without that test its slack would be infinite.
    """
    return math.isfinite(value) and abs(value - float(text)) <= _published_tolerance(text) + 1e-12 * abs(value)


# What a retained run must carry for its row to be checked at all.
RATE_FIELDS = ('eval_count', 'eval_duration', 'prompt_eval_count', 'prompt_eval_duration',
               'gen_toks_per_s', 'prompt_toks_per_s')
FLOAT_ENDS = 2 ** 1024 - 2 ** 970       # the first whole number that float() refuses
RAW_FIELDS = ('model', 't_start', 't_end', 'temp_max') + RATE_FIELDS


def _usable(value):
    """Whether VALUE is a number to reckon with: not true or false, not NaN or infinite, not too large for a float."""
    return type(value) in (int, float) and -FLOAT_ENDS < value < FLOAT_ENDS


def _sample_fault(smp, runs, temp_kind):
    """What is wrong with a telemetry sample, or ''. Only the fields that the check below uses are judged: of a sample
    outside every window that is the time. A field other than the time may be missing or null."""
    if smp.get('ts') is None:
        return 'has no ts'
    if not _usable(smp['ts']):
        return 'has no usable number as its ts'
    if not any(x['t_start'] <= smp['ts'] <= x['t_end'] for x in runs):
        return ''
    load = 'util' if smp.get('util') is not None else 'gpu_busy'
    used = {'power': smp.get('power'), load: smp.get(load)}
    if temp_kind == 'junction':
        temps = {} if smp.get('temps') is None else smp['temps']
        if not isinstance(temps, dict):
            return 'has no JSON object as its temps'
        used['junction temperature'] = temps.get('junction')
    else:
        used['temp'] = smp.get('temp')
        if not isinstance(smp.get('index'), str):       # a card may have a name
            used['index'] = smp.get('index')
    for field, value in used.items():
        if value is not None and not _usable(value):
            return f'has no usable number as its {field}'
    if used[load] is not None and used[load] >= 10 and smp.get('sclk') is not None and not _usable(smp['sclk']):
        return 'has no usable number as its sclk'
    return ''


def _json_rows(path, label, fault=None):
    """The rows of a retained file. One that is not UTF-8, no JSON or no object is an error that names its line, and
    so is one of which FAULT says what is wrong."""
    with open(path, encoding='utf-8', errors='surrogateescape') as fh:   # the row is judged, not the file
        for number, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                line.encode('utf-8')            # a UnicodeError is a ValueError
                row = json.loads(line)
            except (ValueError, RecursionError):   # also a number with more digits than Python reads
                _power_error(f'{label}: line {number} of {os.path.relpath(path, SOURCE_DIR)} cannot be read')
            if not isinstance(row, dict):
                _power_error(f'{label}: line {number} of {os.path.relpath(path, SOURCE_DIR)} is not a JSON object')
            said = fault(row) if fault else ''
            if said:
                _power_error(f'{label}: line {number} of {os.path.relpath(path, SOURCE_DIR)} {said}')
            yield row


def _verify_power_against_raw():
    """Re-derive every published cell from the retained per-run records and telemetry.

    Written after two wrong cells shipped past checks that only compared the CSV with the
    chart: the sustain temperature published the memory sensor as junction, and box-a
    wattage published a one-card median for a two-card box. Internal consistency cannot see
    either, because the CSV agreed with the chart and the chart agreed with the CSV.

    SCOPE: this detects transcription and aggregation errors against the retained records —
    the class that actually shipped here twice. It is not a forgery detector: an author who
    edits a record and its summary consistently defeats any check that lives in the same
    tree. What it does buy is that every published number has to survive being recomputed
    from the tokens, nanoseconds and telemetry samples the server and driver returned.

    Adversarial review then showed the first version of this check FAILED OPEN in several
    ways at once: it skipped wattage entirely when telemetry was missing, ignored the rate
    column it does not plot, accepted a scalar temperature against a named-sensor claim, and
    used tolerances loose enough to swallow a wrong digit. Absence of evidence is now an
    error, both rates are checked, and every tolerance is tight enough that only rounding
    fits inside it.
    """
    import statistics
    with open(os.path.join(SOURCE_DIR, 'power_undervolt.csv'), encoding='utf-8') as _fh:
        raw_text = {tuple(row[k] for k in POWER_KEY): row
                    for row in csv.DictReader(_fh)}
    checked = 0
    for r in _read_power_csv():
        text = raw_text[tuple(r[k] for k in POWER_KEY)]        # the cells of this very row, as published
        note = r['notes'] or ''
        if 'label=' not in note or '.jsonl' not in note:
            _power_error(f"row does not name its raw record: {r['condition']} {r['model']}")
        fname = note.split(';')[0].strip()
        label = note.split('label=')[1].split(';')[0].strip()
        path = os.path.join(SOURCE_DIR, fname)
        if not os.path.isfile(path):
            _power_error(f'named raw record is missing: {fname}')
        runs = [rec for rec in _json_rows(path, label) if rec.get('label') == label and not rec.get('warmup')]
        if not runs:
            _power_error(f'no non-warmup runs for {label} in {fname}')
        if len(runs) != r['n']:
            _power_error(f"n disagrees with the raw record for {label}: csv {r['n']}, file {len(runs)}")
        # A field that is not there is an error, never a check that is skipped. A count, a duration
        # or a rate that is not a positive number, or that no float can hold, says as little as one
        # that is missing.
        for i, x in enumerate(runs, 1):
            for field in RAW_FIELDS:
                v = x.get(field)
                if v is None:
                    _power_error(f'{label}: run {i} of {len(runs)} in {fname} has no {field}, so the '
                                 f'row cannot be checked')
                if field in RATE_FIELDS and (type(v) not in (int, float) or not 0 < v < FLOAT_ENDS):
                    _power_error(f'{label}: run {i} of {len(runs)} in {fname} has {field}={v!r}, which '
                                 f'is not a positive number, so the row cannot be checked')
                if field.endswith('_duration') and v / 1e9 == 0:
                    _power_error(f'{label}: run {i} of {len(runs)} in {fname} has {field}={v!r}, which '
                                 f'is zero in seconds, so the row cannot be checked')
                if field in ('t_start', 't_end') and not _usable(v):
                    _power_error(f'{label}: run {i} of {len(runs)} in {fname} has no usable number as its '
                                 f'{field}, so the row cannot be checked')
                if field == 'model' and not isinstance(v, str):
                    _power_error(f'{label}: run {i} of {len(runs)} in {fname} has no text as its model, so the '
                                 f'row cannot be checked')

        # Identity: the row must describe the runs it points at.
        tags = {x.get('model') for x in runs}
        if len(tags) != 1:
            _power_error(f'{label}: the raw runs do not share one model tag: {sorted(tags)}')
        tag = tags.pop() or ''
        # A prefix test is the right direction (the box-b runs used a locally aliased tag,
        # `qwen3.8:27b-r9700`) and the wrong bound: it also accepts a truncated CSV name like
        # `gemma`. Require the raw tag to be the published name exactly, or that name followed
        # by a suffix that begins with a hyphen.
        ALIAS_SUFFIXES = ('-r9700',)  # the box-b tags that pin a model to the discrete card
        if not (tag == r['model'] or any(tag == r['model'] + suf for suf in ALIAS_SUFFIXES)):
            _power_error(f"{label}: csv model {r['model']!r} does not match the raw tag {tag!r}")
        t0 = min(x['t_start'] for x in runs)
        # The row names a calendar date without a zone, the runs name an instant. The date is right
        # if it was the date somewhere on earth, UTC-12 to UTC+14, when the first run started; the
        # zone of the machine that checks is never read. That is two dates at any instant, and three
        # from 10:00 to 12:00 UTC, where the middle one is the UTC date. So this catches a wrong
        # day, not a wrong hour, and not a date that is off by one and still inside the range.
        try:
            days = sorted({time.strftime('%Y-%m-%d', time.gmtime(t0 + hours * 3600)) for hours in (-12, 0, 14)})
        except (OverflowError, ValueError, OSError):
            first = [x['t_start'] for x in runs].index(t0) + 1
            _power_error(f'{label}: the earliest t_start in {fname}, that of run {first} of {len(runs)}, is too far away to '
                         f'have a date')
        if r['date'] not in days:
            _power_error(f"{label}: csv date {r['date']} but the runs started when the date was "
                         f"{days[0]} (UTC-12) to {days[-1]} (UTC+14)")

        # A retained run that aborted is not evidence of a completed measurement.
        if any(x.get('aborted') for x in runs):
            _power_error(f'{label}: a retained request is marked aborted; it cannot back a published cell')
        # Two requests cannot occupy the same window: that is one measurement counted twice.
        windows = [(x['t_start'], x['t_end']) for x in runs]
        if len(set(windows)) != len(windows):
            _power_error(f'{label}: retained requests share a window, so one measurement is counted twice')
        # Rates are recomputed from the counts and durations the server returned, not read from
        # the rate fields. A rate field can be edited to match a wrong published cell; the tokens
        # and nanoseconds it was derived from would have to be edited consistently too.
        # The plotted cell, tok_per_sec, rounds from the same median as its source column, each at
        # its own precision. Two rounded cells say nothing about each other: 106.35 and 106.4 are
        # both honest for 106.35.
        def cells(col):
            return (col, 'tok_per_sec') if col == r['tok_source'] + '_tok_per_sec' else (col,)

        for count_k, dur_k, col in (('eval_count', 'eval_duration', 'gen_tok_per_sec'),
                                    ('prompt_eval_count', 'prompt_eval_duration', 'prompt_tok_per_sec')):
            derived = statistics.median(x[count_k] / (x[dur_k] / 1e9) for x in runs)
            for cell in cells(col):
                if not _rounds_to(derived, text[cell]):
                    _power_error(f'{label}: published {cell}={r[cell]} but {count_k}/{dur_k} give '
                                 f'{derived:.3f}')

        # BOTH rates, not only the one this row plots. A wrong number in the column the
        # chart ignores is still a published wrong number.
        for field, col in (('gen_toks_per_s', 'gen_tok_per_sec'),
                           ('prompt_toks_per_s', 'prompt_tok_per_sec')):
            raw = statistics.median(x[field] for x in runs)
            for cell in cells(col):
                if not _rounds_to(raw, text[cell]):
                    _power_error(f'{label}: published {cell}={r[cell]} but the raw median is {raw:.3f}')

        # Temperature: a maximum across CARDS is the hotter card and is legitimate; a maximum
        # across SENSORS is a different quantity and is not. A scalar cannot support a
        # named-sensor claim at all, so it is an error rather than a pass.
        # Temperature comes from the telemetry samples inside each window, not from the run
        # record's own temp_max summary: that field is the harness's aggregate, and an edited
        # summary would otherwise certify itself. The record's field is still checked for
        # shape, because a bare number cannot support a named-sensor claim at all.
        temps = []
        for i, x in enumerate(runs, 1):
            t = x['temp_max']
            if not isinstance(t, dict):
                _power_error(f'{label}: run {i} of {len(runs)} in {fname} has no JSON object as its temp_max, so a '
                             f'{r["temp_kind"]} claim cannot be checked')
            if r['temp_kind'] == 'junction':
                if 'junction' not in t:
                    _power_error(f'{label}: raw record has no junction sensor')
                used = [t['junction']]
            elif r['temp_kind'] == 'nvidia-smi':
                if not t or not all(k.startswith('gpu') for k in t):
                    _power_error(f'{label}: nvidia record is not keyed by card: {sorted(t)}')
                used = list(t.values())
            else:
                _power_error(f'{label}: unknown temp_kind {r["temp_kind"]}')
            if not all(map(_usable, used)):
                _power_error(f'{label}: run {i} of {len(runs)} in {fname} has no usable number as a temperature '
                             f'in temp_max, so the row cannot be checked')
            temps.append(max(used))
        tel_path_early = os.path.join(SOURCE_DIR, fname + '.telemetry.jsonl')
        if os.path.isfile(tel_path_early):
            tsamp = []
            for smp in _json_rows(tel_path_early, label, lambda smp: _sample_fault(smp, runs, r['temp_kind'])):
                if not any(x['t_start'] <= smp['ts'] <= x['t_end'] for x in runs):
                    continue
                if r['temp_kind'] == 'junction':
                    v = (smp.get('temps') or {}).get('junction')
                else:
                    v = smp.get('temp')
                if v is not None:
                    tsamp.append(v)
            if tsamp and max(tsamp) != r['temp_max_c']:
                _power_error(f'{label}: published {r["temp_max_c"]} C but the telemetry samples in '
                             f'these windows peak at {max(tsamp):g} C on {r["temp_kind"]}')
        if max(temps) != r['temp_max_c']:
            _power_error(f'{label}: published {r["temp_max_c"]} C as {r["temp_kind"]} but that '
                         f'sensor peaked at {max(temps):g} C')

        # Hashes: the CSV claims k/n agreement, so re-derive it. A nonced row claims none.
        shas = [x.get('response_sha') for x in runs]
        claim = (r.get('hashes') or '').strip()
        nonce_claim = claim.lower().startswith('n/a')
        if claim and '/' in claim and not nonce_claim:
            k_txt, n_txt = claim.split('/', 1)
            for i, h in enumerate(shas, 1):
                if h is None or h == '':
                    _power_error(f'{label}: hashes claimed {claim} but run {i} of {len(runs)} in {fname} has no response hash')
                if not isinstance(h, str):
                    _power_error(f'{label}: hashes claimed {claim} but run {i} of {len(runs)} in {fname} has no text as '
                                 f'its response hash')
            agree = max(sum(1 for h in shas if h == cand) for cand in set(shas))
            if (int(k_txt), int(n_txt)) != (agree, len(shas)):
                _power_error(f'{label}: hashes claimed {claim} but the retained runs agree {agree}/{len(shas)}')
        elif claim and not nonce_claim:
            _power_error(f'{label}: unreadable hashes field {claim!r}')
        elif nonce_claim:
            # 'n/a (nonce)' is a claim about the METHOD: every retained request carried a nonce,
            # so its output legitimately differs and no agreement can be asserted. One flagged
            # run does not establish it for five, and differing hashes are a consequence, not
            # evidence. Require the flag on every run.
            flagged = sum(1 for x in runs if x.get('nonce'))
            if flagged != len(runs):
                _power_error(f'{label}: claims {claim!r} but only {flagged} of {len(runs)} retained '
                             f'requests carry the nonce flag')

        # Clocks: re-derive median and minimum over the active samples, same as the harness.
        # Watts: required, never skipped. Keep a timestamp when any device is active, sum the
        # whole device set at it. Missing telemetry is an error: the earlier version treated
        # it as nothing to check, which is how a wrong wattage could pass with the evidence
        # simply deleted.
        tel_path = os.path.join(SOURCE_DIR, fname + '.telemetry.jsonl')
        if not os.path.isfile(tel_path):
            _power_error(f'{label}: telemetry {os.path.basename(tel_path)} is missing, so the '
                         f'published wattage cannot be checked')
        by_ts = {}
        for smp in _json_rows(tel_path, label):
            by_ts.setdefault(smp['ts'], []).append(smp)
        if r['power_scope'] == 'sum_two_cards' if 'power_scope' in r else (r['box'] == 'box-a'):
            idx = {q.get('index') for rows_at in by_ts.values() for q in rows_at
                   if any(x['t_start'] <= rows_at[0]['ts'] <= x['t_end'] for x in runs)}
            if len({i for i in idx if i is not None}) < 2:
                _power_error(f'{label}: a two-card sum is published but the telemetry in these '
                             f'windows carries {sorted(i for i in idx if i is not None)}')
        per_run, peak = [], 0.0
        for x in runs:
            ps = []
            for ts, rows_at in by_ts.items():
                if not (x['t_start'] <= ts <= x['t_end']):
                    continue
                busy = [q for q in rows_at
                        if (q.get('util') if q.get('util') is not None else q.get('gpu_busy')) is not None
                        and (q.get('util') if q.get('util') is not None else q.get('gpu_busy')) >= 10]
                total = sum(float(q['power']) for q in rows_at if q.get('power') is not None)
                # The MEDIAN is over active timestamps; the MAXIMUM is over the whole window,
                # which is what the harness publishes. Taking the maximum over active
                # timestamps only lets a high sample at an idle timestamp hide inside the
                # window, so an understated peak would pass.
                peak = max(peak, total)
                if busy:
                    ps.append(total)
            if not ps:
                _power_error(f'{label}: no telemetry covers one of the retained requests, so its '
                             f'wattage is unverified')
            per_run.append(statistics.median(ps))
        # Clocks: per-run median first, then the median across runs — the same shape the
        # harness uses for every other statistic. Pooling every sample instead gives a
        # different number (2794 vs the published 2790 on box-a MoE decode), which would be
        # a false alarm, not a finding.
        per_run_sclk, per_run_min = [], []
        for x in runs:
            vals = []
            for ts, rows_at in by_ts.items():
                if not (x['t_start'] <= ts <= x['t_end']):
                    continue
                for q in rows_at:
                    u = q.get('util') if q.get('util') is not None else q.get('gpu_busy')
                    if u is not None and u >= 10 and q.get('sclk') is not None:
                        vals.append(q['sclk'])
            if vals:
                per_run_sclk.append(statistics.median(vals))
                per_run_min.append(min(vals))
        if not per_run_sclk:
            _power_error(f'{label}: no active telemetry sample carries a clock, so the published '
                         f'clocks cannot be checked')
        if abs(statistics.median(per_run_sclk) - r['sclk_med_mhz']) > _published_tolerance(text['sclk_med_mhz']):
            _power_error(f'{label}: published sclk median {r["sclk_med_mhz"]} but the retained samples '
                         f'give {statistics.median(per_run_sclk):.0f}')
        if abs(min(per_run_min) - r['sclk_min_mhz']) > _published_tolerance(text['sclk_min_mhz']):
            _power_error(f'{label}: published sclk minimum {r["sclk_min_mhz"]} but the retained samples '
                         f'give {min(per_run_min):.0f}')
        raw_w = statistics.median(per_run)
        if abs(raw_w - r['watts_med']) > _published_tolerance(text['watts_med']):
            _power_error(f'{label}: published {r["watts_med"]} W but the telemetry gives {raw_w:.1f} W '
                         f'when every device is summed at each active timestamp')
        if abs(peak - r['watts_max']) > _published_tolerance(text['watts_max']):
            _power_error(f'{label}: published max {r["watts_max"]} W but the telemetry peaks at {peak:.1f} W')
        # The parity row's published claim is that the output was IDENTICAL to stock after the
        # overdrive bit was exposed. That is a cross-file claim, so check it across files rather
        # than trusting the prose.
        if r['condition'] == 'overdrive_exposed':
            def is_stock(rec):
                return rec.get('label') == 'B-W2-dense-decode' and not rec.get('warmup')

            def hash_fault(rec):
                sha = rec.get('response_sha')
                return '' if not is_stock(rec) or sha is None or isinstance(sha, str) else 'has no text as its response hash'

            stock = _json_rows(os.path.join(SOURCE_DIR, 'boxb_v2.jsonl'), label, hash_fault)
            stock_sha = {rec.get('response_sha') for rec in stock if is_stock(rec)}
            post = {x.get('response_sha') for x in runs}
            if not stock_sha or post != stock_sha:
                _power_error('the parity row claims the post-overdrive output is identical to stock, '
                             'but the retained hashes differ from the stock dense-decode run')
        checked += 1
    # Evidence substitution: two summaries must not rest on the same measured window. A
    # record that borrows another request's t_start/t_end would let one real measurement
    # certify two published rows.
    spans = []
    for row in _read_power_csv():
        note = row['notes'] or ''
        fname = note.split(';')[0].strip()
        label = note.split('label=')[1].split(';')[0].strip()
        for rec in _json_rows(os.path.join(SOURCE_DIR, fname), label):
            if rec.get('label') == label and not rec.get('warmup'):
                spans.append((fname, label, rec['t_start'], rec['t_end']))
    for i, (f1, l1, a1, b1) in enumerate(spans):
        for f2, l2, a2, b2 in spans[i + 1:]:
            if f1 == f2 and l1 != l2 and a1 < b2 and a2 < b1:
                _power_error(f'{l1} and {l2} claim overlapping measurement windows in {f1}; one '
                             f'run cannot be evidence for two published summaries')
    conditions = {row['condition'] for row in _read_power_csv()}
    for required in ('stock_sustain', 'overdrive_exposed'):
        if required not in conditions:
            _power_error(f'the {required} row is missing; the documents describe {POWER_SUMMARIES} rows and the '
                         f'sustain and parity records are part of the published evidence')
    if checked != POWER_SUMMARIES:
        _power_error(f'expected {POWER_SUMMARIES} published summaries, found {checked}')
    for row in _read_power_csv():
        day = POWER_QWEN4_DAY if row['model'] == POWER_QWEN4 else POWER_DAY
        if row['condition'] == 'stock' and row['date'] != day:
            _power_error(f'the caption of chart 06 dates the {row["model"]} bars {day}; the {row["box"]} '
                         f'{row["metric"]} row says {row["date"]}')
    print(f'raw cross-check: OK — {checked} summaries re-derived from the retained records '
          f'(both rates, the named sensor, and both power statistics)')


def _verify_power_csv():
    source = {tuple(r[k] for k in POWER_KEY): r for r in _read_power_csv()}
    expected = {k for k, r in source.items() if r['condition'] == 'stock' or r['condition'].startswith('uv-')}
    plotted = []
    for box in panel6['vconcat']:
        for facet in box['hconcat']:
            for r in facet['data']['values']:
                key = tuple(r[k] for k in POWER_KEY)
                if key not in expected or any(r[k] != source[key][k] for k in POWER_COLUMNS):
                    _power_error(f'plotted row differs from source: {key}')
                if r['label'] != f"{source[key]['tok_per_sec']:g}  n={source[key]['n']}":
                    _power_error(f'bar label differs from source: {key}')
                if ('prefill' in facet['title']['text'].lower()) != (r['metric'] == 'prefill'):
                    _power_error(f'facet names the wrong metric: {key}')
                plotted.append(key)
    if len(plotted) != len(expected) or set(plotted) != expected:
        _power_error('plot dropped or duplicated eligible rows')
    absent = not any(r['voltage_offset_mv'] is not None and r['voltage_offset_mv'] < 0 for r in source.values())
    if (NO_UNDERVOLT in ' '.join(panel6['title']['subtitle'])) != absent:
        _power_error('subtitle disagrees with measured voltage offsets')
    print(f'power consistency gate: OK — {len(source)} summaries; {len(plotted)} plotted bars; sustain/parity excluded; subtitle checked')


_verify_power_csv()
_verify_power_against_raw()


# ---------------------------------------------------------------- Qwen4: CSVs, checks and panels
DRAFT_COLUMNS = ('model quant box device draft draft_max prompt tok_per_sec lowest highest statistic n_runs '
                 'drafts_accepted drafts_offered same_text_as_no_draft condition').split()
DRAFT_KINDS = {'none': 'no draft', 'built-in MTP head': 'built-in MTP head',
               'MTP file of 2026-12-04': 'separate MTP file', 'MTP file of 2026-12-07': 'separate MTP file',
               'DFlash2 drafter': 'DFlash2 drafter'}


def _draft_setting(row):
    return row['model'], row['quant'], row['box'], row['device'], row['draft'], row['draft_max']


DRAFT_ON_CPU = 'part of the model on the CPU'
DRAFT_PROGRAMS = ('llama-server', 'ollama')


DRAFT_RUN = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2} (?P<program>[a-z-]+) (?P<version>[0-9a-z.]+)')
DRAFT_PART = re.compile(rf'{DRAFT_ON_CPU}, (?P<on_card>[0-9]+[.][0-9]) of (?P<whole>[0-9]+[.][0-9]) GB on the card')


def _draft_where(condition):
    """What one row says about its run: program, version, context, and the GB on the card and in all if a part was on the CPU.
    None in place of the program or the GB when the condition names it in words that this file does not use."""
    fields = condition.split('; ')
    run = DRAFT_RUN.fullmatch(fields[0])
    program = run['program'] if run and run['program'] in DRAFT_PROGRAMS else None
    context = next((field for field in fields if field.startswith('context ')), '')
    about = [field for field in fields if re.search(r'\b(CPU|GB)\b', field)]
    part = DRAFT_PART.fullmatch(about[0]) if len(about) == 1 else None
    if about and not (part and 0 < Decimal(part['on_card']) < Decimal(part['whole'])):
        return program, run and run['version'], context, None
    return program, run and run['version'], context, (part['on_card'], part['whole']) if part else ()


def _draft_models():
    name = 'draft_models.csv'
    rows = _csv_rows(name, lambda names: names != DRAFT_COLUMNS)
    whole = r'[0-9]{1,9}'
    numbers = [(field, PLAIN_NUMBER, Decimal) for field in ('tok_per_sec', 'lowest', 'highest')]
    numbers.append(('n_runs', whole, int))
    for number, row in enumerate(rows, 1):
        prefix = f'row {number}:'
        box, device = row['box'], row['device']
        draft, prompt = row['draft'], row['prompt']
        if (box, device) not in QWEN4_PLACES:
            _invalid(name, f'{prefix} {box}/{device} is no published device')
        if draft not in DRAFT_KINDS:
            _invalid(name, f'{prefix} unknown draft {draft!r}')
        if prompt not in ('code', 'prose', 'edit', 'json', 'table', 'math'):
            _invalid(name, f'{prefix} unknown prompt {prompt!r}')
        for field, pattern, parse in numbers:
            cell = row[field]
            value = parse(cell) if re.fullmatch(pattern, cell) else None
            if not value:
                _invalid(name, f'{prefix} {field}={cell[:40]!r} is no usable number')
            row[field] = value
        if not row['lowest'] <= row['tok_per_sec'] <= row['highest']:
            _invalid(name, f'{prefix} tok_per_sec is outside its own range')
        if row['n_runs'] == 1 and row['lowest'] != row['highest']:
            _invalid(name, f'{prefix} one run has no range')
        # The median of two runs is their mean. Each of the three cells is rounded, so it may miss by half of its last digit.
        slack = sum(Decimal(1).scaleb(row[f].as_tuple().exponent) * share for f, share in
                    (('tok_per_sec', 1), ('lowest', Decimal('0.5')), ('highest', Decimal('0.5'))))
        if row['n_runs'] == 2 and abs(2 * row['tok_per_sec'] - row['lowest'] - row['highest']) > slack:
            _invalid(name, f'{prefix} tok_per_sec is not the middle of its two runs')
        if row['statistic'] != 'median':
            _invalid(name, f'{prefix} the statistic is not median')
        if not re.match(r'[0-9]{4}-[0-9]{2}-[0-9]{2} ', row['condition']):
            _invalid(name, f'{prefix} the condition does not start with a date')
        *row['run'], row['part'] = _draft_where(row['condition'])
        if row['run'][0] is None:
            _invalid(name, f'{prefix} the condition does not name a known program after the date')
        if row['part'] is None:
            _invalid(name, f'{prefix} the condition does not say in the known words how much of the model was on the card')

        cap, accepted_cell, offered_cell, same = (row[field] for field in
                                                ('draft_max', 'drafts_accepted', 'drafts_offered', 'same_text_as_no_draft'))
        drafted = draft != 'none'
        if any(bool(cell) != drafted for cell in (cap, accepted_cell, offered_cell, same)):
            _invalid(name, f'{prefix} draft cells belong to the runs with a draft')
        if drafted:
            if not re.fullmatch(whole, cap) or not int(cap):
                _invalid(name, f'{prefix} draft_max={cap[:40]!r} is no usable number')
            accepted, offered = map(_qwen4_drafts, (accepted_cell, offered_cell))
            if not accepted or not offered or accepted[0] > offered[0] or accepted[1] > offered[1]:
                _invalid(name, f'{prefix} {accepted_cell} accepted of {offered_cell} offered')
            if same not in ('yes', 'no'):
                _invalid(name, f'{prefix} same_text_as_no_draft={same!r} is neither yes nor no')
        row['draft_max'] = int(cap) if drafted else None

    settings, prompts_by_block = {}, {}
    for number, row in enumerate(rows, 1):
        setting, prompt = _draft_setting(row), row['prompt']
        prompts = settings.setdefault(setting, set())
        if prompt in prompts:
            _invalid(name, f'row {number} repeats {setting + (prompt,)}')
        prompts.add(prompt)
        prompts_by_block.setdefault(setting[:4], set()).add(prompt)
    for setting, prompts in settings.items():
        if missing := prompts_by_block[setting[:4]] - prompts:
            _invalid(name, f'{setting} lacks a prompt: {", ".join(sorted(missing))}')
    for block in prompts_by_block:
        if (*block, 'none', None) not in settings:
            _invalid(name, f'{block} has no run without a draft')
        of_block = [row for row in rows if _draft_setting(row)[:4] == block]
        said = {' '.join([*row['run'], DRAFT_ON_CPU if row['part'] else 'whole on the card']) for row in of_block}
        if len(said) > 1:
            _invalid(name, f'{block} mixes {" and ".join(sorted(said))}')
        for setting in dict.fromkeys(map(_draft_setting, of_block)):
            if len({row['part'] for row in of_block if _draft_setting(row) == setting}) > 1:
                _invalid(name, f'{setting} has more than one amount on the card')
    return rows


TRIAL_COLUMNS = ('trial date task model quant box device serving_stack thinking attempt seed points points_total '
                 'wall_seconds status note').split()
TRIAL_STATUSES = ('scored', 'no answer', 'out of memory')
TRIAL_ATTEMPTS = ('tool loop', 'one shot')
TRIAL_BY_RULE = "counted as 0 by the trial's rule"
TRIAL_UNCOUNTED = 'not one of the counted runs'
TRIAL_COUNT = 'small function'      # many tasks of one point each, so the chart shows how many were right
# What chart 10 shows: a tried model, its control, the setting of each, and the tasks. The runs come from the CSV.
TRIAL_BLOCKS = (
    ('Muse-Glimmer-1.5-30B', QWEN4, (('effort low', 'off'),), ('version ranges', 'private module repair')),
    ('Agent-Venus-35BA3B', QWEN4, (('off', 'off'), ('effort low', 'effort low')),
     ('version ranges', 'private module repair')),
    ('IteraCoder-27B-v3', 'qwen3.8:27b', (('off', 'off'),),
     ('version ranges', 'text splitter', 'private module repair', TRIAL_COUNT)))


def _trial_family(row):
    """`version ranges` of `version ranges, N cases`, and `small function` of `small function: Roman numerals`."""
    return re.split('[,:]', row['task'])[0]


def _trial_rows():
    """Every row of the file with its numbers parsed, a blank one as None."""
    name = 'model_trials.csv'
    rows = _csv_rows(name, lambda names: names != TRIAL_COLUMNS)
    seen, totals = set(), {}
    for number, row in enumerate(rows, 1):
        prefix = f'row {number}:'
        for field in ('seed', 'points', 'points_total'):
            cell = row[field]
            if not re.fullmatch('[0-9]{1,9}', cell) and (cell or field == 'points_total'):
                _invalid(name, f'{prefix} {field}={cell[:40]!r} is no usable number')
            row[field] = int(cell) if cell else None
        try:
            time.strptime(row['date'], '%Y-%m-%d')
        except ValueError:
            _invalid(name, f"{prefix} date={row['date'][:40]!r} is no date")
        # The name of a trial starts with its way of answering where all its runs had the same, and ends with its date.
        way, day = (row['trial'].split(', ')[at] for at in (0, -1))
        if row['attempt'] not in TRIAL_ATTEMPTS or way in TRIAL_ATTEMPTS and row['attempt'] != way or row['date'] != day:
            _invalid(name, f"{prefix} attempt={row['attempt']!r} and date={row['date']!r} do not fit the trial {row['trial']!r}")
        if not re.fullmatch(PLAIN_NUMBER, row['wall_seconds']) and (
                row['wall_seconds'] or not (row['box'] == 'cloud' or row['status'] == 'out of memory')):
            _invalid(name, f"{prefix} wall_seconds={row['wall_seconds'][:40]!r} is no usable number")
        points, total, status = row['points'], row['points_total'], row['status']
        if status not in TRIAL_STATUSES:
            _invalid(name, f'{prefix} unknown status {status!r}')
        if points is not None and points > total:
            _invalid(name, f'{prefix} {points} points of {total}')
        named = re.search(', ([0-9]+) [a-z]+$', row['task'])
        want = int(named[1]) if named else 1 if _trial_family(row) == TRIAL_COUNT else totals.setdefault(row['task'], total)
        if not total or total != want:
            _invalid(name, f"{prefix} points_total={total}, but {row['task']!r} has {want}")
        by_rule = any(part.startswith(TRIAL_BY_RULE) for part in row['note'].split('; '))
        fits = {'scored': points is not None and not by_rule,
                'no answer': points == 0 if by_rule else points is None,
                'out of memory': points is None and not by_rule}
        if not fits[status]:
            _invalid(name, f"{prefix} the status {status!r} does not fit the points {'' if points is None else points!r} and the note")
        key = tuple(row[k] for k in TRIAL_COLUMNS if k not in ('points', 'points_total', 'wall_seconds', 'status', 'note'))
        if key in seen:
            _invalid(name, f'row {number} repeats {key}')
        seen.add(key)
    return rows


def _trial_blocks(rows):
    """The lines of chart 10, one list for each trial, and the rows that it does not draw. A line is one model with one
    setting on one task: its runs in the order of the seeds, or for the small functions one run of each. It stops when a run
    that the chart needs is not there exactly once."""
    name, every = 'model_trials.csv', rows
    rows = [row for row in rows if TRIAL_UNCOUNTED not in row['note'].split('; ')]
    blocks = []
    for tried, control, settings, families in TRIAL_BLOCKS:
        ours = [row for row in rows if row['model'] == tried and row['thinking'] in [pair[0] for pair in settings]]
        trials = sorted({row['trial'] for row in ours})
        if len(trials) != 1:
            _invalid(name, f'{tried} has counted runs in {len(trials)} trials and not in one: {trials}')
        there = [row for row in rows if row['trial'] == trials[0]]
        lines = []
        for pair in settings:
            for family in families:
                for model, thinking in zip((tried, control), pair):
                    runs = [row for row in there if (row['model'], row['thinking'], _trial_family(row)) == (model, thinking, family)]
                    where = f'{trials[0]}: {model}, thinking {thinking}, {family}'
                    if not runs:
                        _invalid(name, f'{where}: no counted run')
                    if any(row['status'] not in ('scored', 'no answer') for row in runs):
                        _invalid(name, f'{where}: the chart has no place for a run that ran out of memory')
                    if any(row['points'] is None for row in runs):
                        _invalid(name, f'{where}: a run without an answer and without points, but the chart says that it counted as none')
                    if any(len({row[k] for row in runs}) > 1 for k in ('quant', 'box', 'device')):
                        _invalid(name, f'{where}: runs of more than one quant or device')
                    key = 'task' if family == TRIAL_COUNT else 'seed'
                    if family == TRIAL_COUNT:
                        if any(row['status'] == 'no answer' for row in runs):
                            _invalid(name, f'{where}: a count has no place for a run without an answer')
                    elif len({row['task'] for row in runs}) > 1 or any(row['seed'] is None for row in runs):
                        _invalid(name, f'{where}: more than one task, or a run without a seed')
                    cells = [row[key] for row in runs]
                    if twice := sorted({cell for cell in cells if cells.count(cell) > 1}):
                        _invalid(name, f'{where}: twice there: {key} {twice[0]}')
                    lines.append({'tried': model == tried, 'model': model, 'thinking': thinking, 'family': family, 'where': where,
                                  'runs': sorted(runs, key=lambda row: row[key])})
        shown = [run for line in lines for run in line['runs']]
        for row in there:
            if (row['model'], row['thinking']) in {(line['model'], line['thinking']) for line in lines} and row not in shown:
                _invalid(name, f"{trials[0]}: {row['model']} ran {row['task']!r}, which the chart leaves out")
        functions = {row['task'] for row in there if _trial_family(row) == TRIAL_COUNT}
        for line in lines:
            if line['family'] == TRIAL_COUNT and (missing := functions - {row['task'] for row in line['runs']}):
                _invalid(name, f"{line['where']}: missing: {', '.join(sorted(missing))}")
        # The heading names the whole trial, so what is counted there and not drawn is said under it.
        left = [row['thinking'] for row in there if row not in shown]
        drawn = ' and '.join(dict.fromkeys(line['thinking'] for line in lines))
        blocks.append({'title': f'{tried} and {control} · {trials[0]}', 'lines': lines, 'left': left and
                       f"Drawn: thinking {drawn}. Not drawn: {len(left)} counted rows of this trial, thinking {' and '.join(dict.fromkeys(left))}."})

    seeded = [line for block in blocks for line in block['lines'] if line['family'] != TRIAL_COUNT]
    seeds = sorted({row['seed'] for line in seeded for row in line['runs']})
    for line in seeded:
        if missing := set(seeds) - {row['seed'] for row in line['runs']}:
            _invalid(name, f"{line['where']}: missing: seed {', '.join(map(str, sorted(missing)))}")
    places = {(row['box'], row['device']) for block in blocks for line in block['lines'] for row in line['runs']}
    if len(places) != 1 or not places <= set(QWEN4_PLACES):
        _invalid(name, f'the runs of the chart are not on one published device: {sorted(places)}')
    # A control that stands in two trials with one setting has the same points there, and the subtitle says so.
    controls = {}
    for line in seeded:
        if not line['tried']:
            controls.setdefault((line['model'], line['thinking'], line['family']), []).append(
                [(row['status'], row['points']) for row in line['runs']])
    repeated = {key: runs for key, runs in controls.items() if len(runs) > 1}
    for key, runs in repeated.items():
        if any(other != runs[0] for other in runs):
            _invalid(name, f'{key}: the points differ between two trials, but the chart says that they are the same')
    drawn = {id(row) for block in blocks for line in block['lines'] for row in line['runs']}
    return blocks, seeds, places.pop(), repeated, [row for row in every if id(row) not in drawn]


def _qwen4_word(ours, theirs, total, whole):
    """The word that the rules, fixed before the runs, give a pair of counts. The first rule that fits decides."""
    if not whole or total < QWEN4_WORD_FLOOR:
        return 'counts only'
    d = ours - theirs
    if abs(d) <= 2:
        return 'equivalent (within two items)' if total >= 40 else 'inconclusive'
    if 10 * abs(d) >= total:
        return 'better' if d > 0 else 'worse'
    if 20 * abs(d) > total:
        return 'close to equivalent (ahead)' if d > 0 else 'close to equivalent (behind)'
    return 'equivalent'


def _qwen4_tasks():
    """A word may stand beside a count only where the rules give it, and it is the word they give."""
    name = 'qwen4_tasks.csv'
    rows = _qwen4_rows(name, ('suite', 'task', 'model', 'quant', 'attempt'))
    ours, totals = {}, {}
    for number, r in enumerate(rows, 1):
        _qwen4_need(name, number, r, 'sessions_valid', 'sessions_total')
        if not r['sessions_total'] or r['sessions_valid'] > r['sessions_total'] or r['ran_on'] not in ('box-a', 'box-b', 'cloud'):
            _invalid(name, f'row {number}: impossible session counts or an unknown place')
        if r['suite'] not in ('single pass', 'repository edits', 'tool loop', 'tool chains'):
            _invalid(name, f"row {number}: unknown suite {r['suite']!r}")
        if r['qwen4_against_it'] == 'withheld':
            if r['passed'] is not None or r['total'] is not None or not r['note']:
                _invalid(name, f'row {number}: a withheld result has no count and says why')
            continue
        if not r['model'] or not r['task'] or not r['note']:
            _invalid(name, f'row {number}: no model, no task or no note')
        _qwen4_need(name, number, r, 'passed', 'total')
        if not r['sessions_valid']:
            _invalid(name, f'row {number}: a score without a valid session')
        if not r['total'] or r['passed'] > r['total'] or totals.setdefault((r['suite'], r['task']), r['total']) != r['total']:
            _invalid(name, f"row {number}: {r['passed']} of {r['total']} does not fit the other rows of the task")
        if r['model'] == QWEN4 and r['suite'] == 'single pass':
            ours.setdefault(r['task'], []).append((r['quant'], r['passed'], r['sessions_valid'] == r['sessions_total']))
    for number, r in enumerate(rows, 1):
        said = r['qwen4_against_it']
        if said == 'withheld':
            continue
        if r['suite'] != 'single pass' or r['model'] == QWEN4:
            if said:
                _invalid(name, f'row {number}: no rule gives a word here')
            continue
        baselines = ours.get(r['task'], [])
        if {quant for quant, _, _ in baselines} != QWEN4_TASK_QUANTS:
            _invalid(name, f"row {number}: {r['task']}: a word needs the rows of both Qwen4 quants")
        whole = r['task'] in QWEN4_WORD_TASKS and r['sessions_valid'] == r['sessions_total']
        words = {_qwen4_word(passed, r['passed'], r['total'], whole and complete) for _, passed, complete in baselines}
        if words != {said}:
            _invalid(name, f"row {number}: {r['model']}, {r['task']}: the word is {said!r}, the rules give "
                           f"{' and '.join(sorted(words))}")
    return rows


def _chain_day(row):
    """The chains ran on two days on one card of box-a, and docs/measurements.md shows both by date."""
    return (row['condition'][:10],) if row['measurement'].startswith('tool-call chains') else ()


def _qwen4_timings():
    name = 'qwen4_timings.csv'
    rows, stacks = _qwen4_rows(name, ('measurement', 'model', 'quant', 'box', 'device'), _chain_day), {}
    for number, r in enumerate(rows, 1):
        _qwen4_need(name, number, r, 'value')
        if r['measurement'] not in QWEN4_UNITS:
            _invalid(name, f"row {number}: unknown measurement {r['measurement']!r}")
        if not r['n_runs'] or r['unit'] != QWEN4_UNITS[r['measurement']]:
            _invalid(name, f"row {number}: no sample size or an unknown unit; {r['measurement']} is in "
                           f"{QWEN4_UNITS[r['measurement']]}")
        if r['box'] not in ('box-a', 'box-b') or not r['condition']:
            _invalid(name, f'row {number}: no box or no condition')
        if r['device'] and (r['box'], r['device']) not in QWEN4_PLACES:
            _invalid(name, f"row {number}: {r['box']}/{r['device']} is no published device")
        if r['box'] == 'box-b' and not r['device']:
            _invalid(name, f'row {number}: box-b has two devices, and the row does not say which one ran')
        if ('both cards' in r['condition'].split('; ')) != (r['device'] == 'both-dgpu'):
            _invalid(name, f'row {number}: the condition and the device do not agree on both cards')
        # A row of box-a that names no device is a run on one card: its table label is that of a dgpu-a row.
        place = (r['measurement'], r['model'], r['quant'], r['box'], r['device'] or ('dgpu-a' if r['box'] == 'box-a' else ''),
                 *_chain_day(r))
        if place in stacks:
            _invalid(name, f'row {number} repeats {place}: a run on one card of box-a has one row, with or without a device')
        stacks[place] = r['serving_stack']
    # A table and a chart set the two speeds of a task run side by side, so one of them alone is a lost row.
    speeds = [{p[1:]: stack for p, stack in stacks.items() if p[0] == f'single-pass tasks, {kind}'} for kind in ('decode', 'whole request')]
    if speeds[0].keys() != speeds[1].keys():
        lost = ', '.join(' '.join(p) for p in sorted(speeds[0].keys() ^ speeds[1].keys()))
        _invalid(name, f'the task runs need a decode and a whole-request speed each; only one is there for {lost}')
    for p, stack in speeds[0].items():
        if stack != speeds[1][p]:
            _invalid(name, f"the two speeds of one task run come from one program, {' '.join(p)} names {stack} and {speeds[1][p]}")
    return rows


qwen4_tasks, qwen4_timings = _qwen4_tasks(), _qwen4_timings()
print(f'qwen4 gate: OK — {len(qwen4_variants)} variant rows match the operating log; {len(qwen4_mtp)} MTP, '
      f'{len(qwen4_tasks)} task and {len(qwen4_timings)} timing rows are consistent')
draft_models = _draft_models()
print(f'draft gate: OK — {len(draft_models)} rows, {len({_draft_setting(row) for row in draft_models})} settings')
model_trials = _trial_rows()
trial_blocks, trial_seeds, trial_place, trial_repeated, trial_rest = _trial_blocks(model_trials)
print(f'trial gate: OK — {len(model_trials)} rows, of which chart 10 draws {len(model_trials) - len(trial_rest)} in '
      f'{len(trial_blocks)} trials and lists {len(trial_rest)}')

# One hue for each place, checked for colour vision deficiency; each place also has its own shape of point.
PLACE_SCALE = {'domain': [QWEN4_PLACES[k] for k in (('box-b', 'dgpu-b'), ('box-b', 'igpu'), ('box-a', 'dgpu-a'),
                                                    ('box-a', 'both-dgpu'))],
               'range': ['#3987e5', '#d95926', '#199e70', '#e6c229']}
# For each quant and device the row with the fewest layers on the CPU that ran.
_fit = {}
for _r in qwen4_variants:
    if _r['test'] == 'llama-bench' and _r['status'] == 'ok':
        _k = (_r['quant'], _r['box'], _r['device'])
        if _k not in _fit or _r['moe_layers_on_cpu'] < _fit[_k]['moe_layers_on_cpu']:
            _fit[_k] = _r
p7 = []
for _r in _fit.values():
    for _m in ('decode', 'prefill'):
        p7.append({'quant': _r['quant'], 'gb': float(_r['file_gb']), 'metric': _m, 'tps': float(_r[f'{_m}_tok_per_sec']), 'n': _r['n_runs'],
                   'place': QWEN4_PLACES[_r['box'], _r['device']], 'offload': _r['moe_layers_on_cpu'],
                   'label': _qwen4_rounded(_r[f'{_m}_tok_per_sec'], 1 if _m == 'decode' else 0)})
_sizes = sorted({(r['gb'], r['quant'].replace('UD-', '')) for r in p7})
_size_labels = ' : '.join(f"datum.value == {gb} ? ['{q}', '{gb:.1f} GB']" for gb, q in _sizes) + " : ''"


def _qwen4_facet(metric, title, step, last, height=270):
    rows = [r for r in p7 if r['metric'] == metric]
    scale, ticks = tps_axis([r['tps'] * 1.08 for r in rows], step=step)
    # A label stands above its point. It goes below, if that clears the zero line, for the lowest of several points at one
    # size and for a point whose next higher neighbour is too close to leave room for it.
    for r in rows:
        pixels = [(o['tps'] - r['tps']) / scale['domain'][1] * height for o in rows if o['gb'] == r['gb'] and o is not r]
        crowded = any(0 <= gap < 32 for gap in pixels)
        r['below'] = bool(pixels) and (crowded or max(pixels) > 0 and min(pixels) > 0) and r['tps'] / scale['domain'][1] * height >= 30
    x = {'field': 'gb', 'type': 'quantitative', 'scale': {'domain': [20, 63]},
         'title': 'size of the file on disk, decimal GB' if last else None,
         'axis': {'values': [gb for gb, _ in _sizes], 'labelExpr': _size_labels, 'labelOverlap': False}}
    y = {'field': 'tps', 'type': 'quantitative', 'title': 'tokens per second', 'scale': scale,
         'axis': {**ticks, 'minExtent': 40}}
    colour = {'field': 'place', 'type': 'nominal', 'scale': PLACE_SCALE,
              'legend': {'title': None, 'orient': 'bottom', 'labelLimit': 300, 'labelFontSize': 11,
                         'symbolSize': 110, 'symbolOpacity': 1}}
    shape = {'field': 'place', 'type': 'nominal', 'legend': colour['legend'],
             'scale': {'domain': PLACE_SCALE['domain'], 'range': ['circle', 'square', 'triangle-up', 'diamond']}}
    marks = [{'transform': [{'filter': "datum.offload == 0 && datum.place != '" + PLACE_SCALE['domain'][2] + "'"}],
              'mark': {'type': 'line', 'strokeWidth': 2, 'opacity': 0.45},
              'encoding': {'x': x, 'y': y, 'color': colour}},
             {'transform': [{'filter': 'datum.offload == 0'}],
              'mark': {'type': 'point', 'filled': True, 'size': 120, 'opacity': 1},
              'encoding': {'x': x, 'y': y, 'color': colour, 'shape': shape}},
             {'transform': [{'filter': 'datum.offload > 0'}],
              'mark': {'type': 'point', 'filled': False, 'size': 110, 'strokeWidth': 2.5, 'opacity': 1, 'fill': BG},
              'encoding': {'x': x, 'y': y, 'color': colour, 'shape': shape}}]
    for below in (False, True):
        marks.append({'transform': [{'filter': f'{"" if below else "!"}datum.below'}],
                      'mark': {'type': 'text', 'dy': 18 if below else -15, 'fontSize': 12, 'color': FG},
                      'encoding': {'x': x, 'y': y, 'text': {'field': 'label'}}})
    return {'title': {'text': title, 'color': FG, 'fontSize': 14, 'anchor': 'start'},
            'width': 780, 'height': height, 'data': {'values': rows}, 'layer': marks}


_n7 = {place: sorted({r['n'] for r in p7 if r['place'] == place}) for place in PLACE_SCALE['domain']}
_box_n = {b: '/'.join(map(str, sorted({n for p, ns in _n7.items() if p.startswith(b) for n in ns}))) for b in ('Box A', 'Box B')}
_offloaded = ' and '.join(f"{r['quant'].replace('UD-', '')} on {r['place'].split(' · ')[1].replace('R9700', 'the R9700')} ({r['offload']} layers)"
                          for r in p7 if r['offload'] and r['metric'] == 'decode')
panel7 = {
    'title': {'text': 'Qwen4 35B-A3B — speed against file size, by device',
              'subtitle': [f"llama-bench, llama.cpp b12997, MTP off. Each point is the mean of n repetitions of one run: n={_box_n['Box B']} on Box B, n={_box_n['Box A']} on Box A.",
                           f'Hollow points keep the experts of some layers on the CPU: {_offloaded}.',
                           'Box A has two cards: triangles are runs on one of them (2026-12-06), diamonds runs split over both (2026-12-29).',
                           'Different vendors, backends and memory: an operating comparison, not a controlled benchmark.'],
              'anchor': 'start', 'color': FG, 'fontSize': 18, 'subtitleColor': MUTED, 'subtitleFontSize': 11.5},
    'vconcat': [_qwen4_facet('decode', 'Decode, 128 tokens out', 25, False),
                _qwen4_facet('prefill', 'Prompt processing, 4,096 tokens in', 1000, True)],
    'spacing': 26,
}

# The settings that ran without MTP. Where neither side fits there is no pair to draw; the CSV keeps the row.
_ran = [k for k in dict.fromkeys((r['quant'], r['box'], r['device'], r['moe_layers_on_cpu']) for r in qwen4_mtp)
        if any(r['status'] == 'ok' for r in qwen4_mtp if (r['quant'], r['box'], r['device'], r['moe_layers_on_cpu']) == k)]
p8 = []
for _r in qwen4_mtp:
    _k = (_r['quant'], _r['box'], _r['device'], _r['moe_layers_on_cpu'])
    if _k not in _ran:
        continue
    _n = next(r['n_runs'] for r in qwen4_mtp if r['status'] == 'ok' and r['box'] == _r['box'])
    p8.append({'setting': ' '.join(map(str, _k)), 'prompt': _r['prompt'], 'mtp': f"MTP {_r['mtp']}",
               'tps': float(_r['tok_per_sec'] or 0), 'ran': _r['status'] == 'ok',
               'label': _qwen4_rounded(_r['tok_per_sec'], 1) if _r['status'] == 'ok' else _r['status'].replace(' at a memory allocation', ', no memory'),
               'name': f"{_r['quant'].replace('UD-', '')} · {QWEN4_PLACES[_k[1], _k[2]].split(' · ')[1]}",
               'detail': (f"{_k[3]} layers' experts on the CPU · " if _k[3] else '') + f'n={_n}'})
_settings = [' '.join(map(str, k)) for k in _ran]
MTP_SCALE = {'domain': ['MTP off', 'MTP on'], 'range': ['#9085e9', '#c98500']}
ROWH8 = 44
_y8 = {'field': 'setting', 'type': 'nominal', 'sort': _settings, 'title': None, 'axis': None,
       'scale': {'paddingInner': 0.3, 'paddingOuter': 0.15}}


def _mtp_facet(prompt):
    rows = [r for r in p8 if r['prompt'] == prompt]
    scale, ticks = tps_axis([r['tps'] * 1.15 for r in p8], step=50)
    x = {'field': 'tps', 'type': 'quantitative', 'title': 'tokens per second', 'scale': scale, 'axis': ticks}
    both = {'y': _y8, 'yOffset': {'field': 'mtp', 'sort': MTP_SCALE['domain']}, 'x': x}
    return {'title': {'text': f'{prompt.capitalize()} prompt', 'color': FG, 'fontSize': 14, 'anchor': 'start'},
            'width': 300, 'height': len(_settings) * ROWH8, 'data': {'values': rows},
            'layer': [{'transform': [{'filter': 'datum.ran'}],
                       'mark': {'type': 'bar', 'height': 13, 'cornerRadiusEnd': 3},
                       'encoding': {**both, 'color': {'field': 'mtp', 'type': 'nominal', 'scale': MTP_SCALE,
                                                      'legend': {'title': None, 'orient': 'bottom', 'labelFontSize': 11,
                                                                 'symbolSize': 110}}}},
                      {'mark': {'type': 'text', 'align': 'left', 'dx': 6, 'fontSize': 11.5, 'color': FG},
                       'encoding': {**both, 'text': {'field': 'label'}}}]}


panel8 = {
    'title': {'text': 'Qwen4 35B-A3B — decode speed with multi-token prediction off and on',
              'subtitle': ['One code prompt and one prose prompt, temperature 0, at most 256 tokens out, llama.cpp b12997. Box B (R9700, iGPU):',
                           'median of 3 runs. Box A (RTX 5060 Ti): mean of runs 2 and 3, with a desktop session on one card. On one card (2026-12-09)',
                           'MTP fits only with more layers on the CPU; on both cards (2026-12-29) no layer is on the CPU. MTP also changes the text',
                           'of the answer, and I have not measured what that does to quality.'],
              'anchor': 'start', 'color': FG, 'fontSize': 18, 'subtitleColor': MUTED, 'subtitleFontSize': 11.5},
    'hconcat': [
        {'title': {'text': ' ', 'fontSize': 14}, 'width': 215, 'height': len(_settings) * ROWH8,
         'data': {'values': [r for r in p8 if r['prompt'] == 'code' and r['mtp'] == 'MTP off']},
         'encoding': {'y': _y8},
         'layer': [{'mark': {'type': 'text', 'align': 'right', 'x': 215, 'dy': dy, 'fontSize': size, 'fontWeight': weight,
                             'color': ink}, 'encoding': {'text': {'field': field}}}
                   for dy, size, weight, ink, field in ((-7, 13, 'bold', FG, 'name'), (9, 11, 'normal', MUTED, 'detail'))]},
        _mtp_facet('code'), _mtp_facet('prose')],
    'spacing': 14,
}


# Keep panel 8's lavender and orange, with teal and a lighter yellow for the other two kinds.
DRAFT_SCALE = {'domain': list(dict.fromkeys(DRAFT_KINDS.values())),
               'range': [*MTP_SCALE['range'], '#37c8b3', '#f0e442']}


def _draft_block(block, rows):
    model, quant, box, device = block
    prompts = list(dict.fromkeys(row['prompt'] for row in rows))
    settings = {}
    for row in rows:
        settings.setdefault((row['draft'], row['draft_max']), []).append(row)

    labels, bars = [], {prompt: [] for prompt in prompts}
    for setting, ((draft, cap), runs) in enumerate(settings.items()):
        counts = [row['n_runs'] for row in runs]
        low, high = min(counts), max(counts)
        n = f'{low}' if low == high else f'{low}–{high}'
        detail = f'up to {cap} drafted tokens · ' if cap is not None else ''
        labels.append({'setting': setting, 'draft': DRAFT_KINDS['none'] if cap is None else draft, 'detail': f'{detail}n={n}'})
        for row in runs:
            bars[row['prompt']].append({'setting': setting, 'kind': DRAFT_KINDS[draft],
                                        'tps': float(row['tok_per_sec']), 'label': _qwen4_rounded(row['tok_per_sec'], 1)})

    label_width, spacing = 215, 14
    plotted = [bar for group in bars.values() for bar in group]
    label_room = 6 + 7 * max(len(bar['label']) for bar in plotted)
    width = max(label_room + 40, (846 - label_width) // len(prompts) - spacing)
    height = len(settings) * ROWH8
    y = {'field': 'setting', 'type': 'ordinal', 'sort': list(range(len(settings))), 'axis': None,
         'scale': {'paddingInner': 0.3, 'paddingOuter': 0.15}}
    # Allow room for the value after the longest bar, even in a narrow facet.
    values = [bar['tps'] * width / (width - label_room) for bar in plotted]
    quarter = max(values) / 4
    step = max(1, 10 ** math.floor(math.log10(quarter)))
    scale, ticks = tps_axis(values, step=step)
    ticks['tickCount'] = min(ticks['tickCount'], 4)
    x = {'field': 'tps', 'type': 'quantitative', 'title': 'tok/s', 'scale': scale, 'axis': ticks}

    left = {'width': label_width, 'height': height, 'data': {'values': labels}, 'encoding': {'y': y},
            'layer': [{'mark': {'type': 'text', 'align': 'right', 'x': label_width, 'dy': dy, 'fontSize': size,
                                'fontWeight': weight, 'color': ink}, 'encoding': {'text': {'field': field}}}
                      for dy, size, weight, ink, field in ((-7, 13, 'bold', FG, 'draft'), (9, 11, 'normal', MUTED, 'detail'))]}
    legend = {'title': None, 'orient': 'bottom', 'labelFontSize': 11, 'symbolSize': 110}
    facets = []
    for prompt, values in bars.items():
        facets.append({'title': {'text': prompt, 'fontSize': 14, 'anchor': 'start'},
                       'width': width, 'height': height, 'data': {'values': values}, 'encoding': {'x': x, 'y': y},
                       'layer': [{'mark': {'type': 'bar', 'height': 13, 'cornerRadiusEnd': 3},
                                  'encoding': {'color': {'field': 'kind', 'type': 'nominal', 'scale': DRAFT_SCALE,
                                                         'legend': legend}}},
                                 {'mark': {'type': 'text', 'align': 'left', 'dx': 6, 'fontSize': 11.5, 'color': FG},
                                  'encoding': {'text': {'field': 'label'}}}]})
    where = ' · '.join([rows[0]['run'][0], DRAFT_ON_CPU] if rows[0]['part'] else [rows[0]['run'][0]])
    title = {'text': f"{model} · {quant} · {QWEN4_PLACES[box, device]} · {where}", 'fontSize': 14, 'anchor': 'start', 'offset': 11}
    if rows[0]['part']:      # drafting needs memory too, so the settings differ in more than the drafts
        parts = [f"{labels[at]['draft']} {runs[0]['part'][0]} of {runs[0]['part'][1]} GB" for at, runs in enumerate(settings.values())]
        title |= {'subtitle': f"On the card: {', '.join(parts)}. The rest was on the CPU.", 'subtitleFontSize': 11.5,
                  'subtitleColor': MUTED, 'subtitlePadding': 5}
    return {'title': title,
            'hconcat': [left, *facets], 'spacing': spacing}


draft_blocks = {}
for _r in draft_models:
    draft_blocks.setdefault(_draft_setting(_r)[:4], []).append(_r)
panel9 = {
    'title': {'text': 'Drafting — decode speed by draft model and draft length',
              'subtitle': ['Temperature 0, one request at a time. Each bar is the median of n runs.',
                           'Drafting can change the text (see the CSV for each prompt). I have not measured what that does to quality.',
                           'The blocks differ in model file, prompts, card or program. Compare bars within each block.',
                           'The publisher has since replaced the MTP file of 2026-12-04 with the one of 2026-12-07.'],
              'anchor': 'start', 'color': FG, 'fontSize': 18, 'subtitleColor': MUTED, 'subtitleFontSize': 11.5,
              'offset': 18},
    'vconcat': [_draft_block(block, rows) for block, rows in draft_blocks.items()],
    'spacing': 26,
}


# The control has the colour of the baseline in panels 8 and 9, the tried model the one beside it.
TRIAL_INK = dict(zip((False, True), MTP_SCALE['range']))
TRIAL_SHAPE = {False: 'square', True: 'circle'}
TRIAL_CROSS = 'M-0.5,-0.5L0.5,0.5M-0.5,0.5L0.5,-0.5'
TRIAL_STEP = 9.5        # from one seed to the next, a little more than a mark is high, so that no mark hides another
TRIAL_ROW = TRIAL_STEP * len(trial_seeds) + 7
TRIAL_GAP = 12
TRIAL_REST = 38         # from one line of the table at the foot to the next
NUMBER_WORDS = 'no one two three four five six seven eight nine ten eleven twelve'.split()


def _in_words(count):
    return NUMBER_WORDS[count] if count < len(NUMBER_WORDS) else str(count)


def _trial_mark(kind, tried):
    """One scored run is a filled mark, a run without an answer a cross, a count of several tasks a hollow mark."""
    ink = TRIAL_INK[tried]
    look = {'run': {'shape': TRIAL_SHAPE[tried], 'size': 58, 'fill': ink, 'stroke': None},
            'no answer': {'shape': TRIAL_CROSS, 'size': 190, 'fill': None, 'stroke': ink, 'strokeWidth': 2.2},
            'count': {'shape': TRIAL_SHAPE[tried], 'size': 150, 'fill': BG, 'stroke': ink, 'strokeWidth': 2.5}}[kind]
    return {'type': 'point', 'opacity': 1, **look}


def _trial_text(x, field, align='left', dy=0, size=12, weight='normal', ink=FG):
    return {'mark': {'type': 'text', 'x': x, 'dy': dy, 'align': align, 'baseline': 'middle', 'fontSize': size, 'fontWeight': weight,
                     'color': ink}, 'encoding': {'text': {'field': field}}}


def _trial_block(block):
    names, marks, top, height = [], [], 0, 0
    for line in block['lines']:
        # The control stands under its tried model, and a gap follows each pair.
        middle = height + TRIAL_ROW / 2
        runs, counted = line['runs'], line['family'] == TRIAL_COUNT
        if line['tried']:
            top = height
            total = f"{runs[0]['points_total']} point each" if counted else runs[0]['task'].partition(', ')[2]
            names.append({'y': top + TRIAL_ROW, 'task': f"{line['family']}s" if counted else line['family'], 'total': total})
        if counted:
            points, total = sum(run['points'] for run in runs), sum(run['points_total'] for run in runs)
            marks.append({'y': middle, 'tried': line['tried'], 'kind': 'count', 'share': 100 * points / total,
                          'points': points, 'total': total, 'model': line['model'], 'thinking': line['thinking'], 'task': line['family']})
            text = f'{points} of {total}'
        else:
            for place, run in enumerate(runs):
                mark = {'y': middle + (place - (len(runs) - 1) / 2) * TRIAL_STEP, 'tried': line['tried'], 'kind': 'run',
                        'seed': run['seed'], 'model': line['model'], 'thinking': line['thinking'], 'task': run['task'],
                        'points': run['points'], 'total': run['points_total'], 'share': 100 * run['points'] / run['points_total']}
                if run['status'] != 'scored':
                    mark['kind'] = 'no answer'
                marks.append(mark)
            text = f"{', '.join(str(run['points']) + '*' * (run['status'] != 'scored') for run in runs)} of {runs[0]['points_total']}"
        thinking = f"thinking {line['thinking']}" if line['thinking'] == 'off' else line['thinking']
        names.append({'y': middle, 'model': line['model'], 'setting': f"{thinking} · {runs[0]['quant']}", 'text': text,
                      'counted': 'single functions' if counted else ''})
        height += TRIAL_ROW + (0 if line['tried'] else TRIAL_GAP)
    height -= TRIAL_GAP
    y = {'field': 'y', 'type': 'quantitative', 'axis': None, 'scale': {'domain': [0, height], 'range': [0, height], 'nice': False}}
    x = {'field': 'share', 'type': 'quantitative', 'title': "% of the task's points", 'scale': {'domain': [0, 100], 'nice': False},
         'axis': {'tickCount': 5}}
    rules = [{'y': row['y'] - TRIAL_ROW - TRIAL_GAP / 2} for row in names if 'task' in row and row['y'] > TRIAL_ROW]

    def view(width, title, values, layer):
        return {'title': {'text': title, 'fontSize': 11.5, 'fontWeight': 'normal', 'color': MUTED, 'anchor': 'start', 'frame': 'group', 'offset': 8},
                'width': width, 'height': height, 'data': {'values': values}, 'encoding': {'y': y},
                'layer': [{'data': {'values': rules}, 'mark': {'type': 'rule', 'color': GRID}}, *layer]}

    def points(kind, **encoding):
        return [{'transform': [{'filter': f"datum.kind == '{kind}' && {'' if tried else '!'}datum.tried"}],
                 'mark': _trial_mark(kind, tried), 'encoding': encoding} for tried in (True, False)]

    tasks, models = [row for row in names if 'task' in row], [row for row in names if 'model' in row]
    left = view(336, 'task and model', [], [
        {'data': {'values': tasks}, 'layer': [_trial_text(0, 'task', dy=-7, size=13, weight='bold'), _trial_text(0, 'total', dy=8, size=11, ink=MUTED)]},
        {'data': {'values': models}, 'layer': [_trial_text(336, 'model', 'right', dy=-7, size=12), _trial_text(336, 'setting', 'right', dy=7, size=11, ink=MUTED)]}])
    seeds = ', '.join(map(str, trial_seeds))
    under = {'subtitle': block['left'], 'subtitleColor': MUTED, 'subtitleFontSize': 11.5} if block['left'] else {}
    return {'title': {'text': block['title'], 'color': FG, 'fontSize': 14, 'anchor': 'start', 'offset': 8, **under},
            'hconcat': [left,
                        view(276, 'each run', marks, points('run', x=x) + points('count', x=x)),
                        view(58, 'no answer', marks, points('no answer', x={'value': 29})),
                        view(118, f'points, seeds {seeds}', models, [
                            _trial_text(0, 'text'),
                            {'data': {'values': [row for row in models if row['counted']]}, **_trial_text(0, 'counted', dy=14, size=11, ink=MUTED)}])],
            'spacing': 18, 'bounds': 'flush'}       # a mark on 0 or 100 % does not move the columns


def _trial_key():
    """The marks of the chart with their names, in one line."""
    entries = [('run', (True,), 'one run, tried model', 0), ('run', (False,), 'one run, its control', 170),
               ('no answer', (True, False), 'run without an answer, counted as 0*', 330),
               ('count', (True, False), 'count of the small functions', 626)]
    layer = []
    for kind, sides, words, at in entries:
        for place, tried in enumerate(sides):
            layer.append({'data': {'values': [{}]}, 'mark': {**_trial_mark(kind, tried), 'x': at + 7 + 20 * place, 'y': 9}})
        layer.append({'data': {'values': [{'words': words}]},
                      'mark': {'type': 'text', 'x': at - 1 + 20 * len(sides), 'y': 9, 'align': 'left', 'baseline': 'middle',
                               'fontSize': 11.5, 'color': FG}, 'encoding': {'text': {'field': 'words'}}})
    return {'width': 846, 'height': 18, 'layer': layer}


def _trial_rest():
    """The rows that the chart does not draw, one line for each trial, with how they ended."""
    columns = dict(zip(('rows', *TRIAL_STATUSES), (532, 622, 716, 846)))
    lines = []
    for trial in dict.fromkeys(row['trial'] for row in trial_rest):
        rows = [row for row in trial_rest if row['trial'] == trial]
        said = [', '.join(dict.fromkeys(row[field] for row in rows)) for field in ('model', 'thinking')]
        boxes = ', '.join(sorted({row['box'].replace('box-a', 'Box A').replace('box-b', 'Box B') for row in rows}))
        if all(TRIAL_UNCOUNTED in row['note'].split('; ') for row in rows):
            trial += ' (not counted)'
        lines.append({'y': TRIAL_REST * len(lines) + 18, 'trial': trial, 'what': f'{said[0]} · thinking {said[1]} · {boxes}', 'rows': len(rows),
                      **{status: sum(row['status'] == status for row in rows) for status in TRIAL_STATUSES}})
    height = TRIAL_REST * len(lines)
    y = {'field': 'y', 'type': 'quantitative', 'axis': None, 'scale': {'domain': [0, height], 'range': [0, height], 'nice': False}}
    heads = [{'data': {'values': [{'y': 0, 'head': head}]}, **_trial_text(x, 'head', 'right', dy=-8, size=11.5, ink=MUTED)}
             for head, x in columns.items()]
    return {'title': {'text': f'Not drawn: the other {len(trial_rest)} of the {len(model_trials)} rows of bench/model_trials.csv',
                      'color': FG, 'fontSize': 14, 'anchor': 'start', 'offset': 16},
            'width': 846, 'height': height, 'data': {'values': lines}, 'encoding': {'y': y},
            'layer': [*heads, _trial_text(0, 'trial', dy=-7), _trial_text(0, 'what', dy=8, size=11, ink=MUTED),
                      *(_trial_text(x, field, 'right', dy=-7) for field, x in columns.items())]}


_lines = [line for block in trial_blocks for line in block['lines']]
_months = dict.fromkeys(time.strftime('%B %Y', time.strptime(run['date'], '%Y-%m-%d')) for line in _lines for run in line['runs'])
_repeat = ' and '.join(dict.fromkeys(f'{model.split("-")[0]} controls with thinking {thinking}' for model, thinking, _ in trial_repeated))
_functions = max(len(line['runs']) for line in _lines if line['family'] == TRIAL_COUNT)
sub10 = [f"One mark is one run: its share of the task's points. {_in_words(len(trial_seeds)).capitalize()} seeds for each model and task, "
         f"top to bottom, all on the {QWEN4_PLACES[trial_place].split(' · ')[1]}.",
         f"Thinking was {' or '.join(sorted({line['thinking'] for line in _lines}, key='off'.__ne__))}, as each row says. "
         'A cross is a run without an answer; the rule of its trial counted it as 0 points.',
         f'The two {_repeat} ran on two days and have the same points, seed for seed. Read them as one sample, not two.',
         f"The {_in_words(_functions)} small functions had one run each, so they are one count. "
         "The chart ranks nothing beyond each trial's own question.",
         f'It draws {len(model_trials) - len(trial_rest)} of the {len(model_trials)} rows of the file. The table at the foot says what the other {len(trial_rest)} are.']
panel10 = {
    'title': {'text': f"Model trials, {' and '.join(_months)} — three of them beside their controls", 'subtitle': sub10,
              'anchor': 'start', 'color': FG, 'fontSize': 18, 'subtitleColor': MUTED, 'subtitleFontSize': 11.5, 'offset': 14},
    'vconcat': [_trial_key(), *map(_trial_block, trial_blocks), _trial_rest()],
    'spacing': 22,
}


# ---------------------------------------------------------------- one card of Box A against both
CARDS_MODELS = {'gemma4:12b', 'gemma4:26b-a4b-it-qat', 'gemma4:31b-it-qat', 'LFM2.5-8B-A1B', 'LFM2.5-24B-A2B', 'Ornith-1.0-9B', 'Ornith-1.0-35B',
                'qwen3-coder:30b', 'GLM-4.7-Flash-GGUF', 'qwen3.8:27b'}      # what was run, so that a lost model is not a smaller chart
CARDS_WORK = {'decode': re.compile(r'(\d+) tokens out'), 'prefill': re.compile(r'(\d+)-token prompt')}
CARDS = {'dgpu-a': 'one RTX 5060 Ti', 'both-dgpu': 'both RTX 5060 Ti'}


def _card_pairs():
    """The llama-bench rows of the two-card logs as pairs: every model has decode and prefill, on one card and on both."""
    pairs = {}
    for number, r in enumerate(_inventory, 1):
        if r['source'] not in CARDS_SOURCES:
            continue
        cell = (r['metric'], r['device'])
        if r['box'] != 'box-a' or cell not in [(m, d) for m in ('decode', 'prefill') for d in CARDS]:
            _invalid(LOG, f"row {number}: {r['box']} {cell} is no part of the two-card log")
        if cell in pairs.setdefault(r['model'], {}):
            _invalid(LOG, f"row {number}: {r['model']} {cell} is there twice")
        pairs[r['model']][cell] = r
    for model, cells in pairs.items():
        if len(cells) != 4:
            _invalid(LOG, f'{model}: the two-card log has {len(cells)} of its 4 rows')
        if len({(r['source'], r['serving_stack'], r['quant'], r['n_runs_for_model']) for r in cells.values()}) != 1:
            _invalid(LOG, f'{model}: its rows of the two-card log differ in day, program, quant or n')
        placed = {cell: sorted(_place(r)[0]) for cell, r in cells.items()}
        if not all(placed.values()):
            _invalid(LOG, f'{model}: a row of the two-card log does not say where the model was')
        if any(placed[metric, 'both-dgpu'] != [WHOLE] for metric in CARDS_WORK):
            _invalid(LOG, f'{model}: a part on the CPU although both cards were used')
        if placed['decode', 'dgpu-a'] != placed['prefill', 'dgpu-a']:
            _invalid(LOG, f'{model}: decode and prefill on one card had different parts on the CPU')
    if set(pairs) != CARDS_MODELS:
        _invalid(LOG, 'the two-card log has other models than the ones that were run: ' + ', '.join(sorted(set(pairs) ^ CARDS_MODELS)))
    for r in (r for cells in pairs.values() for (metric, _), r in cells.items() if metric == 'prefill'):
        _run_said(LOG, r)       # the decode rows were read for chart 01
    return pairs


def _card_work(metric):
    """The one number of tokens of all rows of a metric; the title of its panel gives it."""
    said = {tuple(CARDS_WORK[metric].findall(r['condition'])) for cells in card_pairs.values() for (m, _), r in cells.items() if m == metric}
    if len(said) != 1 or len(min(said)) != 1:
        _invalid(LOG, f'the {metric} rows of the two-card log do not all give one and the same number of tokens')
    return int(min(said)[0])


card_pairs = _card_pairs()


def _card_note(cells):
    """What one card could not hold, in the words under the name of the model."""
    words, part = _place(cells['decode', 'dgpu-a'])
    if not part:
        return 'fits one card'
    experts, layers = (next((m for m in map(shape.fullmatch, words) if m), None) for shape in (RUN_EXPERTS, RUN_LAYERS))
    return f'one card: experts of {experts[1]} layers on the CPU' if experts else f'one card: {layers[1]} layers on it, the rest on the CPU'


p11 = [{'model': model, 'note': _card_note(cells), 'metric': metric, 'side': CARDS[device], 'tps': float(r['tok_per_sec']),
        'label': _qwen4_rounded(Decimal(r['tok_per_sec']), 1 if metric == 'decode' else 0)}
       for model, cells in card_pairs.items() for (metric, device), r in cells.items()]
_whole = [m for m, cells in card_pairs.items() if _card_note(cells) == 'fits one card']
# First the models that fit one card, then the others; in each group the fastest on both cards first.
_order11 = sorted(card_pairs, key=lambda m: (m not in _whole, -float(card_pairs[m]['decode', 'both-dgpu']['tok_per_sec'])))
_names11 = ' : '.join(f"datum.value == {json.dumps(m)} ? {json.dumps([m, _card_note(card_pairs[m])])}" for m in _order11) + " : ''"


def _cards_facet(metric, title, step, first):
    rows = [r for r in p11 if r['metric'] == metric]
    scale, ticks = tps_axis([r['tps'] * 1.16 for r in rows], step=step)
    y = {'field': 'model', 'type': 'nominal', 'sort': _order11, 'title': None, 'scale': {'paddingInner': 0.3, 'paddingOuter': 0.15},
         'axis': {'labelExpr': _names11, 'labelLimit': 330, 'labelFontSize': 12, 'labelLineHeight': 15, 'labelPadding': 8, 'ticks': False} if first else None}
    base = {'y': y, 'yOffset': {'field': 'side', 'sort': list(CARDS.values())},
            'x': {'field': 'tps', 'type': 'quantitative', 'title': 'tokens per second', 'scale': scale, 'axis': ticks}}
    return {'title': {'text': title, 'color': FG, 'fontSize': 14, 'anchor': 'start'},
            'width': 290, 'height': {'step': 23}, 'data': {'values': rows},
            'layer': [{'mark': {'type': 'bar', 'cornerRadiusEnd': 3},
                       'encoding': {**base, 'color': {'field': 'side', 'type': 'nominal',
                                                      'scale': {'domain': list(CARDS.values()), 'range': PLACE_SCALE['range'][2:]},
                                                      'legend': {'title': None, 'orient': 'bottom', 'labelFontSize': 12}}}},
                      {'mark': {'type': 'text', 'align': 'left', 'dx': 5, 'fontSize': 12, 'color': FG},
                       'encoding': {**base, 'text': {'field': 'label'}}}]}


_stack11 = {(r['serving_stack'], r['n_runs_for_model']) for cells in card_pairs.values() for r in cells.values()}
if len(_stack11) != 1:
    _invalid(LOG, 'the two-card log has more than one program or n, and chart 11 names one')
(_program11, _n11), = _stack11
_days11 = {}
for _model, _cells in card_pairs.items():
    _days11.setdefault(_cells['decode', 'both-dgpu']['source'][:10], []).append(_model)
_first11, *_later11 = sorted(_days11)
_when11 = _first11 + ''.join(f" ({', '.join(sorted(_days11[day]))}: {day})" for day in _later11)
sub11 = [f'llama-bench, {_program11}, {_when11}, n={_n11} repetitions per bar.',
         'Each pair is the same file and the same workload.',
         'A model that does not fit one card ran there with the smallest tried share on the CPU that loaded,',
         'so its pair compares two cards with one card and the CPU.',
         'A desktop session was open on one of the cards, the one of the one-card runs.',
         'Qwen4 has its own pair in charts 07 and 08.']
panel11 = {
    'title': {'text': 'Decode and prompt speed — one RTX 5060 Ti against both (Box A)', 'subtitle': sub11,
              'anchor': 'start', 'color': FG, 'fontSize': 18, 'subtitleColor': MUTED, 'subtitleFontSize': 11.5},
    'hconcat': [_cards_facet('decode', f"Decode, {_card_work('decode'):,} tokens out", 100, True),
                _cards_facet('prefill', f"Prompt processing, {_card_work('prefill'):,} tokens in", 5000, False)],
    'spacing': 26,
}
if PAIR_FAULTS:
    _invalid(LOG, '; '.join(PAIR_FAULTS))
print(f'card gate: OK — {len(card_pairs)} models, each on one card and on both')
print(f'pair gate: OK — {len(BOX_A_PAIRS)} models with a run on both cards of box-a and one on a single card')



def _png_description(png, description, keyword='Description'):
    """Retain the human-readable subtitle as standard PNG Description metadata, or another text under its KEYWORD."""
    import struct, zlib
    data = keyword.encode('ascii') + b'\x00' + description.encode('latin-1', errors='replace')
    chunk = b'tEXt' + data
    # Insert after IHDR, before image data; pixel bytes are untouched.
    end = 8 + 12 + struct.unpack('>I', png[8:12])[0]
    return png[:end] + struct.pack('>I', len(data)) + chunk + struct.pack('>I', zlib.crc32(chunk)) + png[end:]


COMMON = {
    "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
    "background": BG,
    "config": {"view": {"stroke": None}, "axis": AX, "font": "DejaVu Sans", "padding": 22,
               "title": {"color": FG}, "legend": {"labelColor": FG, "titleColor": FG}},
}

import os
OUT = os.path.dirname(os.path.abspath(__file__)) + "/"
for name, panel in [("01_peak_throughput", panel1),
                    ("02_before_after", panel2),
                    ("03_weights_vs_vram", panel3),
                    ("04_cross_box", panel4),
                    ("05_device_split", panel5),
                    ("06_undervolt_vs_stock", panel6),
                    ("07_qwen4_variants", panel7),
                    ("08_qwen4_mtp", panel8),
                    ("09_draft_models", panel9),
                    ("10_model_trials", panel10),
                    ("11_one_card_or_two", panel11)]:
    spec = dict(COMMON); spec.update(panel)
    png = vlc.vegalite_to_png(json.dumps(spec), scale=2)
    if name == "06_undervolt_vs_stock":
        png = _png_description(png, sub6)
    if name in ("10_model_trials", "11_one_card_or_two"):
        png = _png_description(png, ' '.join(sub10 if name == "10_model_trials" else sub11))
        # The digest of what was drawn. A test compares it with what the data asks for today, so a stale picture is found.
        png = _png_description(png, hashlib.sha256(json.dumps(spec).encode()).hexdigest(), 'Specification')
    open(OUT + name + ".png", "wb").write(png)
    print(f"  {name}.png  {len(png):,} bytes")
