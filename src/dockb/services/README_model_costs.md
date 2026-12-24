# Models and Flex Processing for After-Hours Work

## Executive Summary

This document is the design for making DockB's overnight AI work cheaper. Only the warning for a call that
times out is implemented; [`README.md`](README.md) and [`README_mentions.md`](README_mentions.md) describe the
behaviour in force.

Work that runs after hours has nobody waiting for it, so it can use OpenAI's flex processing, which costs
half as much but is slower and sometimes refused. Each kind of work also gets the model that suits it. When
flex keeps refusing, DockB pays the standard price for an hour and then tries flex again.

## 1. Models

| Work | Setting | Default |
|------|---------|---------|
| Chat | `DOCKB_CHAT_MODEL` | `gpt-5.4` |
| Point-of-view analysis | `DOCKB_POV_MODEL` | `gpt-5.4` |
| Speakers, mentions and pronouns | `DOCKB_ATTRIBUTION_MODEL` | `gpt-6-luna` |
| Judge of ambiguous names | `DOCKB_MENTION_JUDGE_MODEL` | `gpt-6-luna` |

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
| `gpt-6-luna` | 1, 2 and 5 | 2, 2 and 3 | $0.006 |
| `gpt-4.1` | 4 | 13 | $0.06 |
| `gpt-5.4-mini` | 9 and 10 | 24 and 28 | |

The instructions were written with this chapter's corrections in view, so another chapter may score lower.

**Judge of ambiguous names**, on 26 sentences with known answers: `gpt-6-luna` and `gpt-6.1-terra` got
all 26 right, `gpt-5.4-mini` 25 and 24, and `gpt-4.1-mini` 24.

Changing the attribution model makes every stored attribution stale, so each chapter is judged whole once,
after its next save.

## 2. What uses flex

| Work | Tier |
|------|------|
| Point-of-view analysis, attribution, pronouns and the judge, when they run after hours | Flex |
| Chat and the `/analyse-…` commands | Standard, because the writer is waiting |
| `dockb mentions sweep` | Standard, because somebody is waiting for the command |

A flex call sends `service_tier: "flex"`. If OpenAI answers that the model has no flex tier, the call is made on
standard, so an older model name in `.env` keeps working.

## 3. When flex refuses

| What happens | What DockB does |
|--------------|-----------------|
| 429 or 503 | Waits and retries the call on flex. |
| Still refused after `DOCKB_FLEX_MAX_RETRIES` retries | Makes that call on standard, and every later one too, until `DOCKB_FLEX_RESUME_SECONDS` have passed. |
| No answer within `DOCKB_AFTER_HOURS_TIMEOUT_SECONDS` | Makes that one call on standard. Later calls still try flex. |
| `DOCKB_FLEX_MAX_TIMEOUTS` flex timeouts in a row | Switches every call to standard, until `DOCKB_FLEX_RESUME_SECONDS` have passed. |
| 429 with `insufficient_quota` | Fails the job at once and says so in the log. |

- **Waiting.** A retry waits as long as `Retry-After` says. Without it the waits start at 5 seconds and double up
  to 60, so 20 retries take about 17 minutes.
- **Counting.** Retries are counted for each call. The switch to standard is shared by all the work, because a
  shortage seen by one call will meet the next one too.
- **Counting timeouts.** Timeouts are counted across all the work, because each call times out on flex only once. An
  answer from flex, or the switch to standard, sets the count back to zero.
- **Timeouts are not retried on flex.** Twenty timeouts of 15 minutes would hold the queue for five hours, and OpenAI
  may bill each one although its answer is lost.
- **Every timeout is logged as a warning**, on either tier. The warning names the purpose, the chapter, the model, the
  tier and the seconds waited, and says that the call may have been billed. No token count is available, because
  the usage arrives with the answer.
- **A slow answer is also logged as a warning**, when it took more than half of its timeout. It shows that the
  timeout needs raising before answers are lost.
- **An exhausted quota is not retried.** Waiting does not refill it, and standard draws on the same one.
- **Standard calls made after hours** are also retried on 429 and 503, up to the same limit, and then the job
  fails. They get the same timeout as flex calls, because a shorter one could lose, and pay for, the replacement
  of a call that had already timed out. A standard call that times out fails the job.
- **Memory only.** A restart forgets the switch and starts with flex.

Calls that somebody is waiting for are never retried, so an error reaches the writer straight away.

### The queue

One worker runs all after-hours work, so a call that waits delays the jobs behind it. That is acceptable
overnight.

A job's row in `pending_model_work` stays until the job has finished or failed, so a restart during a long wait does not
lose the chapter. If the chapter was saved again meanwhile, the row belongs to the newer save and is kept.

## 4. Settings

| Variable | Default | Meaning |
|----------|---------|---------|
| `DOCKB_FLEX` | `true` | Whether after-hours work uses flex at all. OpenAI is winding flex down and offers it for only some newer models. |
| `DOCKB_AFTER_HOURS_TIMEOUT_SECONDS` | `900` | How long one after-hours call may take, on either tier. Calls that somebody is waiting for keep 120 seconds. |
| `DOCKB_FLEX_MAX_RETRIES` | `20` | Retries of one call before the switch to standard. |
| `DOCKB_FLEX_MAX_TIMEOUTS` | `3` | Flex timeouts in a row before the switch to standard. |
| `DOCKB_FLEX_RESUME_SECONDS` | `3600` | How long the switch to standard lasts. |

## 5. In the code

- `services/flex_calls.py` holds the retries, the switch and its expiry. Its clock and its sleep are passed in, so
  that tests do not wait.
- `ai_chat.openai_reply` and `mentions.openai_complete` take a tier and a timeout. `openai_complete` leaves out
  `temperature` for models that refuse it.
- The jobs run by `AfterHoursScheduler` for a saved chapter ask for flex. Those given to `run_now` do not.
- The usage log line gains the reasoning tokens, the seconds taken and the tier that OpenAI says it used.
  [`README_token_usage.md`](../../../README_token_usage.md) stores the tokens and the tier, and
  a row for each timeout.

## 6. Order of work

1. The point-of-view model setting, the additions to the usage log line, and the warning for slow answers.
2. Flex for the point-of-view analysis.
3. Flex for attribution, pronouns and the judge.
4. Keeping the stored row until its job has finished.

Tests cover a retry that succeeds, `Retry-After`, the switch to standard and back, a timeout and its
warning, the switch after repeated timeouts, the count returning to zero after a flex answer, the timeout of
an after-hours standard call, the warning for a slow answer, an exhausted quota, a model without flex, a save
during a running job, and commands that never use flex.
