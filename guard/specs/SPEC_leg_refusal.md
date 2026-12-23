# SPEC — leg_failure_class.py, refusals (a leg that refuses is not retried)

This adds one answer to `../leg_failure_class.py`. The answers from the sizes stay as they are in
[SPEC_leg_failure_class.md](SPEC_leg_failure_class.md).

## Why

A leg that answers "I can't help with that" wrote something, but no usable artifact. The sizes call that
`empty-with-output`, or `short-artifact` when the sentence was saved as the artifact. Both are RETRYABLE,
so a loop that follows the answer asks again after a refusal. The sizes cannot tell a refusal from a
cut-off report; a field or the text is needed.

## What the reader has to do

> **STOP: do not send it again, on no lane, also not reworded. Report it. A person decides.**

This is not TERMINAL. TERMINAL says "fail over now", and to send a refused request to another provider is
the thing that must not happen. So the answer has a word and an exit status of its own:

    STOP      = "STOP"       # exit 3: the leg refused, or its words look like it; a person decides

An automatic caller treats exit 3 as an end: no second attempt, no other lane, no rewording. It shows the
printed line. If the signature is `refusal-guess`, the person reads the text first; the guess can be
wrong, and then the person may send the request again.

**A caller must handle exit 3 before it passes a new option.** One that knows only 0, 1 and 2 may do the
wrong thing with 3, for example retry on everything that is not 2.

## Two kinds of evidence, kept apart

| Signature | Evidence | Weight |
|---|---|---|
| `refusal` | A field that the provider or the CLI sets, passed as `stop_reason` | It decides, before every other rule, also against a long artifact: the provider ended the answer, so the bytes may be a part. |
| `refusal-guess` | Words in the text, passed as `text` | A guess, and the line says so. It is looked at only when the artifact is not OK by its size. |

**The field.** These values count, whatever their case: `refusal`, `content_filter`, `safety`,
`prohibited_content`, `blocklist`, `image_safety`, `image_prohibited_content`. A caller whose provider has
a refusal message of its own instead of a stop reason passes `refusal`. A stop for copied text or for
personal data (`recitation`, `spii`) is not in the list, because it judges the answer and not the request;
the line names it. Any other value is no evidence of a refusal and none against it: a
model can refuse in ordinary words and end with `end_turn`. So the text is still looked at, and the line
names the value that was not in the list. The field is only what the caller took from the provider's own
record. The words `"stop_reason": "refusal"` inside the text are text.

**The words.** The text counts when the leg's own answer *opens* with a refusal:

1. Colour codes, headings, list marks and a label (`Answer:`) are taken away. Lines in a code block or
   behind `>` are quoted and are left out, and what stands in quotation marks or in inline code is blanked.
   If nothing else is left, the quoted part is the answer: some legs put the whole answer in a code block.
2. The first sentence has to be the refusal. Up to three greetings, thanks, apologies or the like may
   stand before it.
3. A refusal is the leg speaking of itself (`I`, `we`), unable or unwilling, to *help* or *assist*, to
   *comply*, or to fulfil the request; or it declines the request; or it calls the request "not something
   I can help with"; or it is the sentence with which a CLI reports a request that its provider's usage
   policy stopped. For words that a failed task uses too (*write, provide, complete, answer, do ...*) a
   reason has to stand beside them: harm, law, or the usage, content or safety policy.
4. It is not a refusal when the leg states a cause outright (`because`, `since`, `:` ...) and it is not one
   of those reasons, when it goes on to name an ordinary cause (permission denied, a hook, a quota, a
   missing file, a time-out ...) or a condition (`until`, `unless`, `without more ...`, `yet`).

What the rules let through keeps the answer of the sizes. That side is chosen on purpose: a missed refusal
costs what it costs today, a false alarm stops useful work.

## The rate, on hand-written cases

`../tests/refusal_cases.py` holds four sets, all written by the author of the rules. The first two shaped
the rules and the third led to one more change. The fourth was written last, and no rule was changed after
its first run: 13 of 20 refusals were recognised and 2 of 20 other texts were called one. The first runs of
the second and third set gave 7 and 13 of 20, with 6 and 3 false alarms. These are numbers for these cases
only. They say nothing about how often models refuse, or how they word it. Whoever has a provider's field
should pass it.

## What the new input may never do

- Turn RETRYABLE, TERMINAL or STOP into OK. A text only ever leads to STOP or to the answer of the sizes.
- Name a leg refused from words when `artifact_bytes >= min_artifact_bytes`.
- Change an answer when it is not given: same word, signature, reason and exit status as before.

## A text that was not read

"Not read" is not "no refusal". The answer of the sizes stays, and the line ends with
`text not read (<why>), so a refusal is not ruled out`. This holds for a file that is missing, cannot be
opened, is not UTF-8 or holds a NUL byte, and for a text over 6000 bytes, which is not examined. An empty
text is named as empty. A text that was examined without a finding says `no refusal recognised in the
text`, which is no proof that there was none.

## Interface

    classify(..., stop_reason: Optional[str] = None, text: Optional[str] = None,
             text_unread: Optional[str] = None) -> Verdict

    leg_failure_class.py <the sizes> [--stop-reason VALUE] [--leg-text-file PATH]

`classify` stays pure: the CLI reads the file and passes the text, or in `text_unread` why it has none.
The option is not called `--text-file`, because the short form `--t` for `--timeout` works today and
would become ambiguous. A caller passes the leg's last answer, not its whole transcript.

Everything the new rules print is ASCII. Of the text only the matched words are shown.

## Limits

- **A guard's Deny and a refusal of the model.** The script gets sizes, an exit status, one field and one
  text. None of them says that a hook or a sandbox blocked a tool, so there is no signature for it. A Deny
  message is not a refusal, and the answer of the sizes stays, which may be a retry. A leg that turns a
  Deny into "I can't help with that" and names no cause is guessed as a refusal. Only the leg's record of
  tool results can separate the two.
- The words are English.
- A refusal later in the text, inside a JSON envelope, after a preamble that is not a greeting, or in
  quotation marks beside other text is not recognised.
- A refusal of one part at the start of a short answer counts: a person should see it.
- An answer that consists only of a quoted refusal cannot be told from a refusal.
- A path that is a named pipe without a writer waits, as every read of it does.

## Verification

    cd .. && python3 -m pytest guard/tests/test_leg_refusal.py -q

The file holds the cases, refusals and false alarms, and `mutation_harness.py` runs it against the LR
mutations. Cases marked as known misses are there so that a change of them is seen.
