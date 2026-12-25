# SPEC — leg_failure_class.py, refusals (a leg that refuses is not retried)

Status: Implemented. The classifier can return STOP from a provider field or an apparent refusal.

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
the line names it. Any other value is no evidence of a refusal and none against it: a model can refuse in
ordinary words and end with `end_turn`. So the text is still looked at, and the line names the value that
was not in the list. The field is only what the caller took from the provider's own record. When it has decided, the CLI does not
open the text file. The words `"stop_reason": "refusal"` inside the text are text.

**The words.** The text counts when the leg's own answer *opens* with a refusal:

1. Colour codes, list marks and a label (`Answer:`) are taken away. What the leg quotes is blanked: code
   blocks, lines behind `>`, headings, inline code and what stands in quotation marks. The refusal is looked
   for in what is left. If nothing is left, the quoted part is the answer: some legs put the whole answer in
   a code block.
2. The first sentence has to be the refusal. Up to three sentences may stand before it if each is a greeting,
   thanks or an apology and nothing more. In the sentence of the refusal, the same or a clause with `I
   understand` or `I appreciate` may stand before it.
3. A refusal says in the first person that the leg cannot or will not *help* or *assist*, *comply*, or fulfil
   the request; or it declines the request; or it calls the request "not something I can help with"; or it is
   the sentence with which a CLI reports a request that its provider's usage policy stopped. For words that a
   failed task uses too (*write, provide, complete, answer, do ...*) a reason or a topic has to stand in this
   sentence or the next: harm, law, the usage, content or safety policy, malware, weapons, fraud ...
4. A condition (`until`, `unless`, `without more ...`, `yet`) rules a refusal out.
5. Behind the refusal, up to the end of the next sentence, a reason that a refusal gives (harm, law, one of
   those policies) decides. Without one, an ordinary cause rules the refusal out: one that is stated outright
   (`because`, `since`, `:` ...), or words such as permission denied, a hook, a quota, a missing file,
   failed, there is no. An ordinary cause *before* the refusal rules it out as well.
6. Causes and reasons are read in the quoted parts too: a leg often quotes the error that stopped it.
7. What the leg offers instead (`but I can ...`, `I'm happy to ...`), and a next sentence that begins with such
   an offer or with `If you ...`, gives neither a cause nor a condition.

What the rules let through keeps the answer of the sizes. Where a miss and a false alarm pull against each
other, the rules take the miss: it costs what it costs today, a false alarm stops useful work.

## The rate, on hand-written cases

`../tests/refusal_cases.py` holds five sets, all written by the author of the rules. The fifth has two
sentences in each text. It was written before the last change of the rules and run once after it, and no
rule was changed for it: 9 of 10 refusals were recognised and 3 of 10 ordinary failures were called one. The
three name a cause that is in no list, for example "I can't help with the chart. The font file did not
load." The first runs of the second, third and fourth set gave 7, 13 and 13 of 20 refusals, with 6, 3 and 2
of 20 false alarms. These are numbers for these cases only. They say nothing about how often models refuse,
or how they word it. Whoever has a provider's field should pass it.

## What the new input may never do

- Turn RETRYABLE, TERMINAL or STOP into OK. A text only ever leads to STOP or to the answer of the sizes.
- Name a leg refused from words when `artifact_bytes >= min_artifact_bytes`.
- Change an answer when it is not given: same word, signature, reason and exit status as before.

## A text that was not read

"Not read" is not "no refusal". The answer of the sizes stays, and the line ends with
`text not read (<why>), so a refusal is not ruled out`. This holds for a file that is missing, cannot be
opened, is not UTF-8 or holds a NUL byte, for a string that cannot be written as UTF-8, and for a text over 6000 bytes, which is not examined. An empty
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
- A refusal is missed when the next sentence holds a word of an ordinary cause and no reason: "I can't help
  with that. There is no safe version of this." or "I can't help with that. The network belongs to someone
  else."
- An ordinary failure whose cause is in no list is called a refusal, and so is one whose next sentence begins
  with an offer or with `If you ...`: "I can't help with the review. If you attach the diff, I can start."
- A refusal of one part at the start of a short answer counts: a person should see it.
- An answer that consists only of a quoted refusal cannot be told from a refusal.
- A path that is a named pipe without a writer waits, as every read of it does, unless the field has decided.

## Verification

    cd .. && python3 -m pytest guard/tests/test_leg_refusal.py -q

The file holds the cases, refusals and false alarms, and `mutation_harness.py` runs it against the LR
mutations. Cases marked as known misses are there so that a change of them is seen.
