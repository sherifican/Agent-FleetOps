# SPEC — target_check.py (was the number that was asked for reached, and is it shown)

Status: Implemented. The check compares one target with one result, and reads the measured value from the file that the result names.

The file is `../target_check.py`, its gate `../tests/test_target_check.py`.

## Why this exists

A task says "at least 100 tokens per second". The report says "target met, at least 100 tokens per second". That sentence
repeats the target and measures nothing. Other reports give a number for something near it: another metric, another unit, or
a number that stands in no file. All of them read like success.

## What it does

    python3 guard/target_check.py target.json result.json

`target.json` is written before the work, by the one who asks. It holds these fields and no other; `field` and `run` may be left out:

    {"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": 100, "field": "/runs/0/decode"}

`compare` is one of `>=`, `>`, `<=`, `<` and `==`. `threshold` is a number. With `field`
the target says where the number has to stand in the artifact, and a result that points anywhere else is `NOT SHOWN`.
A `field` that is no JSON Pointer makes the target unusable.
Without it the writer of the result chooses the place, and the line shows which one it was. `run` is explained below.

`result.json` is written by the one who did the work. It may hold more fields than these; they are not read:

    {"name": "decode speed", "unit": "tok/s", "value": 101.5, "artifact": "run.json", "field": "/runs/0/decode"}

- `artifact` names the JSON file that the measurement wrote. A relative path starts at the folder of `result.json`.
- `field` says where the number stands in it, as a [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901).

The value is read from the artifact, and `value` must be the same number: `101.5` and `101.50` are, `101` is not. The numbers
are compared as they are written, not as rounded machine numbers.

| Line | Exit | Meaning |
|---|---|---|
| `MET  ...` | `0` | same name, same unit, the value stands in the artifact, and the comparison holds |
| `NOT MET  ...` | `1` | the same, and the comparison does not hold |
| `NOT SHOWN  ...` | `1` | the result does not show the number that was asked for: no value, another name or unit, a value that the artifact does not hold, another field than the target asks for, or an artifact that is missing, cannot be read, or is the target or the result itself |
| `ONE RUN  ...` | | only with `--one-run`: all numbers are shown and come from the run that is named. The exit status is that of the lines above it |
| `NOT ONE RUN  ...` | `1` | only with `--one-run`: all numbers are shown, but they come from different runs |
| `RUNS NOT COMPARED  ...` | | only with `--one-run`: a line above is `NOT SHOWN` or `NOT EVALUATED` |
| `NOT EVALUATED  ...` | `2` | there is no target to compare with, or the target or the result cannot be used |

## Several numbers that are told as one event

"It wrote 101.5 tokens per second and stayed at 71 °C." Both numbers can be true and stand in a file, and the sentence still
describes a run that never happened, if the speed is from today and the heat from yesterday. So give all pairs in one call:

    python3 guard/target_check.py --one-run speed.json speed_result.json heat.json heat_result.json

Each target then has to say where the artifact names its run, again as a JSON Pointer:

    {"name": "peak heat", "unit": "C", "compare": "<=", "threshold": 80, "field": "/runs/0/heat", "run": "/runs/0/id"}

- The name is read from the artifact. It has to be a field of an object, not a place in a list, and a string with more than spaces in it, and it must be the same for all pairs, letter for letter.
- The number has to stand in the part of the artifact that the name belongs to: `/runs/0/id` covers `/runs/0/heat` and not
  `/runs/1/heat`. A name at the top, such as `/id`, covers the whole file, except for a part that has an `id` of its own: a number in
  there is `NOT SHOWN`, because the nearer name is the one of its run.
- `run` stands in the target and not in the result. If the one who did the work could choose the place, the name of the
  machine or of the model would do, and that is the same in every run.
- No target and no result of the call can be the artifact of another pair.
- A target with a `run` is held to it in a call with one pair too: without a name there, the result is `NOT SHOWN`.

## What it does not see

- Several runs under one name look like one run, if the parts of the file have no names of their own or call them something else than
  the target does (`id` at the top, `run_id` below). Point to the name that is nearest to the number.
- A field of the same name below the run counts as a nearer run, also when it names a device or a sample. Then the number is
  `NOT SHOWN` for the name above it. Do not point to the name of the device: it is the same in every run. Let the program that
  measures call the run something of its own, such as `run_id`.
- Whether a run name is unique is up to the program that measures. A name such as `test` is the same in every run. A random id is
  not. A start time with seconds is enough only where two runs cannot start in the same second.
- It does not know whether the run is new. Two numbers of one old run pass. If it has to be a new one, look at the name.

- It does not know how the artifact came to be. A result and an artifact that were both made up agree with each other. Let the
  program that measures write the artifact, and keep it out of the reach of the one who writes the result.
- Without `field` in the target it cannot know that a number belongs to the name beside it: a result can call the prompt speed
  its decode speed. Give the field when the shape of the artifact is known before the work.
- It does not know whether the metric was the right one to ask for.
- Without `--one-run` it takes one target and one result. If you run it several times, look at every exit status. Each call then says nothing
  about whether the numbers belong together.
