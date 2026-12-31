# SPEC — target_check.py (was the number that was asked for reached, and is it shown)

Status: Implemented. The check compares one target with one result, and reads the measured value from the file that the result names.

The file is `../target_check.py`, its gate `../tests/test_target_check.py`.

## Why this exists

A task says "at least 100 tokens per second". The report says "target met, at least 100 tokens per second". That sentence
repeats the target and measures nothing. Other reports give a number for something near it: another metric, another unit, or
a number that stands in no file. All of them read like success.

## What it does

    python3 guard/target_check.py target.json result.json

`target.json` is written before the work, by the one who asks. It holds these fields and no other; `field` may be left out:

    {"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": 100, "field": "/runs/0/decode"}

`compare` is one of `>=`, `>`, `<=`, `<` and `==`. `threshold` is a number. With `field`
the target says where the number has to stand in the artifact, and a result that points anywhere else is `NOT SHOWN`.
A `field` that is no JSON Pointer makes the target unusable.
Without it the writer of the result chooses the place, and the line shows which one it was.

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
| `NOT EVALUATED  ...` | `2` | there is no target to compare with, or the target or the result cannot be used |

## What it does not see

- It does not know how the artifact came to be. A result and an artifact that were both made up agree with each other. Let the
  program that measures write the artifact, and keep it out of the reach of the one who writes the result.
- Without `field` in the target it cannot know that a number belongs to the name beside it: a result can call the prompt speed
  its decode speed. Give the field when the shape of the artifact is known before the work.
- It does not know whether the metric was the right one to ask for.
- One target, one result. For several, run it several times and look at every exit status.
