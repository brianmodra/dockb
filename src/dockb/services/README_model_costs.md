# Models and Flex Processing for After-Hours Work

## Executive Summary

This document says which AI model does each kind of work in DockB and why, with the comparisons behind each
choice. Each kind of work has the cheapest model that does it well enough.

The point-of-view analysis that runs after hours has nobody waiting for it, so it uses OpenAI's flex processing, which
costs half as much but is slower and sometimes refused. When flex refuses a call, DockB tries again for a short
while and then pays the standard price for that call.

## 1. Models

| Work | Setting | Default |
|------|---------|---------|
| Chat | `DOCKB_CHAT_MODEL` | `gpt-5.4` |
| Point-of-view analysis | `DOCKB_POV_MODEL` | `gpt-5.4` |
| Speakers, mentions and pronouns | `DOCKB_ATTRIBUTION_MODEL` | `gpt-6-luna` |
| Judge of ambiguous names | `DOCKB_MENTION_JUDGE_MODEL` | `gpt-6-luna` |
| Descriptions of passages, for [search by meaning](README_passage_search.md) | `DOCKB_PASSAGE_MODEL` | `gpt-6-luna` |
| Scores of how lines are spoken, for [character voice](README_voice.md) | `DOCKB_VOICE_MODEL` | `gpt-6-luna` |
| Embeddings, for search by meaning | None, because embeddings of different models cannot be compared | `text-embedding-3-large` |

`DOCKB_POV_MODEL` does not follow `DOCKB_CHAT_MODEL`, so that changing the chat model cannot change what
the point-of-view analysis finds.

### Why these

Costs are for all the test chapters together, at the price each model would run at.

**Point of view**, on three chapters. `gpt-5.4` ran twice, to show how much its answers vary.

| Model | Problems found | Cost |
|-------|----------------|------|
| `gpt-5.4` | 69 and 68, about 70% of them on the same sentences | $0.13 on flex, $0.26 on standard |
| `gpt-6.1-terra` | 15 | $0.05 on flex |
| `gpt-5.4-mini` | 68, about 40% shared with `gpt-5.4`, and many of them wrong | $0.04 on flex |

The instructions are tuned to `gpt-5.4`. A cheaper model needs its own tuning and a new comparison before it
can replace it.

**Attribution**, on four chapters, scored against 58 speakers the writer had set by hand and the model was not
shown.

| Model | Speakers right | Cost |
|-------|----------------|------|
| `gpt-6.1-terra` | 56 | $0.065 on flex |
| `gpt-6-luna` | 54 | $0.007 on flex |
| `gpt-4.1` | 48 and 47 | $0.19 on standard |
| `gpt-5.4-mini` | 45 | $0.04 on flex |

- The score leans against `gpt-4.1`, because writers mostly correct what the model in use got wrong.
- `gpt-6-luna` is the default because it is nearly as accurate as `gpt-6.1-terra` at about a sixth of the cost.
  `gpt-6.1-terra` is the choice for a writer who wants the most accurate and most consistent answers.
- Flex refused `gpt-6-luna` six times in eight calls, and it refused no other model.
- `gpt-4.1` and `gpt-4.1-mini` are not offered on flex.

**Mentions**, on one chapter of 61 paragraphs, scored against the writer's corrections.

| Model | Wrongly listed | Left out | Cost on standard |
|-------|----------------|----------|------------------|
| `gpt-6.1-terra` | 2 in every run | 1 in every run | $0.03 |
| `gpt-6-luna` | 0, 0 and 3 | 2, 4 and 6 | $0.006 |
| `gpt-4.1` | 4 | 13 | $0.06 |
| `gpt-5.4-mini` | 9 and 10 | 24 and 28 | |

The instructions were written with this chapter's corrections in view, so another chapter may score lower.

**Judge of ambiguous names**, on 26 sentences with known answers: `gpt-6-luna` and `gpt-6.1-terra` got
all 26 right, `gpt-5.4-mini` 25 and 24, and `gpt-4.1-mini` 24.

Changing the attribution model makes every stored attribution stale, so each chapter is judged whole once,
the next time the model judges it.

## 2. What uses flex

| Work | Tier |
|------|------|
| Point-of-view analysis of saved chapters, after hours | Flex |
| Attribution, pronouns, the judge of ambiguous names, the descriptions of passages and the scores of lines | Standard, because `gpt-6-luna` costs little there and flex often refuses it |
| Chat and the `/analyse-…` commands | Standard, because the writer is waiting |

A flex call sends `service_tier: "flex"`. When OpenAI answers that the model has no flex tier, the call is made on
standard, so any model name in `.env` works.

## 3. When flex refuses

| What happens | What DockB does |
|--------------|-----------------|
| 429 or 503 | Asks flex again, up to three times, and then makes that call on standard. |
| No answer within `DOCKB_AFTER_HOURS_TIMEOUT_SECONDS`, or a model without flex | Makes that call on standard at once. |
| 429 with `insufficient_quota` | Fails the job at once, because standard draws on the same credit. |

- **Waiting.** A retry waits as long as `Retry-After` says, or else 5, 10 and 20 seconds, and never more than a
  minute, because one worker runs all the after-hours work.
- **Each call starts on flex.** A refusal says nothing lasting about the next call.
- **Timeouts are not retried on flex**, because OpenAI may bill each one although its answer is lost. A timeout is
  logged and stored under the tier that was asked for.
- **The standard call** that replaces a flex call gets the same time limit and the same three retries, and then the
  job fails.

Calls that somebody is waiting for are never retried, so an error reaches the writer straight away.

A job's row in `pending_model_work` stays until the job has finished or failed, so a restart during a long wait does not
lose the chapter. If the chapter was saved again meanwhile, the row belongs to the newer save and is kept.

## 4. Settings

| Variable | Default | Meaning |
|----------|---------|---------|
| `DOCKB_FLEX` | `true` | Whether the after-hours point-of-view analysis uses flex. OpenAI is winding flex down and offers it for only some newer models. |
| `DOCKB_AFTER_HOURS_TIMEOUT_SECONDS` | `900` | How long one call of that analysis may take, on either tier. |
