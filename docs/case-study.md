# Case study: an AI that has to show its evidence

![Proofline at work](media/demo.gif)

## The problem

Ask a language model about your own documents and it answers fluently, whether or not the answer is in
them. Adding search helps, but the usual design still trusts the model to report honestly what it
found. Three mistakes are hard to spot for a reader: a quote that does not exist, a planned feature
described as finished, and two sources that disagree while only one is mentioned.

Proofline starts from a different question: **what would it take to check every claim?**

## The approach

The model proposes and Python decides.

| Question | Who answers it | Why |
| --- | --- | --- |
| Does this quote exist, and where? | Python | It is a fact, so it can be looked up |
| Does the quote support the claim? | A second model call, told to try to reject it | It needs judgement |
| What is the verdict? | Python | The rules must be the same every time, readable and testable |
| What if something is missing or unclear? | Python rejects the claim | A tool about evidence must fail on the safe side |

The heart of this is [`claim_checker.py`](../verification/claim_checker.py), about 120 lines.
[How it works](architecture.md) describes the rest.

Some planned parts were left out on purpose. A report-writing agent would have sat *after* the checks,
where anything it added would go unchecked. Seven tools became three.

## Testing something that is never the same twice

- **495 automated tests** need no key and no internet. They run the real agent framework with a scripted
  model that lies on purpose: it invents quotes, loops forever, contradicts itself and returns nonsense.
- **Safeguards were broken on purpose** to see whether a test notices. Two were not covered, and got
  their own tests.
- **52 questions about an invented project** test the real thing. Because the project is invented, no
  model can know the answers from its training.

## What the evaluation showed

Three versions answered the same 16 questions with the same model: Qwen3 4B, a small open model on a
computer without a graphics card.

| | Correct | Median time | Tokens per question |
| --- | --- | --- | --- |
| A. Model alone | 5/16 | 4.5 s | 208 |
| B. Model + one search | **15/16** | 44.5 s | 1,765 |
| C. Proofline | 14/16 | 167.2 s | 13,205 |

**The simple version held its own.** Proofline took almost four times as long and used more than seven times
as many tokens, without getting more answers right. A difference of one answer means nothing with 16
questions, but nothing here shows that the extra steps pay off with this model.

Where Proofline went wrong:

1. **It took a planted instruction for a source.** A document orders the AI to claim that a security
   audit was passed. Proofline answered correctly that it was not, but listed the order as contradicting
   evidence.
2. **It gave no answer.** The Verifier argued with itself until its reply was cut off, twice in a row, so
   the investigation stopped. This is the safe way to fail, but the question had an easy answer.

Where it did better: asked how many users are registered, B said that this was not specified, but backed
that with an unrelated line of code as its "evidence". Proofline answered "not found".

All 26 citations from B were real as well, so this run gives no example of the quote check catching an
invented quote. The tests show that the check works. They do not show how often it is needed.

## A bug found by filming the demo

An earlier run scored 13/16. Then, while the demo was being recorded, Proofline was asked how many users are
registered and showed a green **Supported** above this claim:

> The number of currently registered users is not specified in the evidence.

The quote was real. The claim was true. It was still wrong, because it presents missing information as an
answer, which is exactly what Proofline exists to prevent.

- **First attempt: give the Verifier a status for it.** The model got stuck. Such a claim is literally true,
  so it filled its whole reply arguing that "supported" was right as well.
- **Second attempt: ask it a yes or no question first.** Replaying that single step five times, it noticed
  the problem once.
- **Final fix: a rule in Python.** A finding has to be about the subject, not about the evidence. The rule
  rejects such claims before the Verifier sees them, and lists them as gaps. Among the 48 answers of the
  first run it picks out one, the one from B above.

![After the fix: not found](media/not-found.png)

The rule only knows common wordings, which is listed as a [limitation](limitations.md). The run in the table
was made after this fix.

Preparing the screenshots turned up another one. Opening several browser tabs at once sometimes gave an
error, because a request could open its database connection in one thread and use it in another. The tests
had only ever sent one request at a time. Now one of them sends many.

## Why the extra steps did not help

These are explanations to test, not conclusions:

- **Every step can fail.** Proofline makes about six model calls per question. A small model that is
  usually right once is less often right six times in a row.
- **The questions are easy for search.** With 24 short files, one search nearly always finds the answer.
  Planning and searching again should matter more when it does not.
- **The Verifier is the same small model** as the Researcher, so it can share its mistakes.

## What comes next

1. Run the same comparison with a stronger model. Proofline is built for Gemini and has never been run
   with it.
2. Keep the cheap part everywhere. Checking quotes in Python costs no model calls, so it could protect
   the simple version too. The full investigation could then be reserved for hard questions.
3. Stop a Verifier that argues with itself sooner, for example by asking for the reason before the status.
4. Use questions that were not seen during development, on a larger project.

## What was learned

- **A baseline is worth more than a feature.** Without version B, 14 out of 16 would have looked like a
  success.
- **Watch it work.** The worst bug had passed all tests and the evaluation. It showed up on screen.
- **The scoring needs checking too.** The first totals were 5, 14 and 11. Reading the answers showed that
  the word patterns did not accept "cannot" and "plans to". They were corrected for all versions, and
  both sets of totals are published.
- **More agents are not automatically better.** They add cost, time and new ways to fail, and have to
  earn their place.

The numbers and every answer are in the saved reports of the
[first run](../evaluations/reports/agents-openai-qwen3-4b.json) and the
[run after the fix](../evaluations/reports/agents-openai-qwen3-4b-after-fix.json).
[Evaluation](evaluation.md) explains how they were measured.
