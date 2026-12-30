# Character Voice

## Executive Summary

This note specifies how DockB describes the way each character speaks and finds the lines that do not sound like them. A model scores each line of dialogue from 0 to 5 on thirteen qualities, such as formal, slangy or blunt. It gives numbers and nothing else. Code turns the numbers into a description of each voice, and marks the lines with a quality that their speaker almost never shows.

The scores are kept on the lines in the graph, so a line is paid for once and is scored again only when its words change. A writer can analyse one character or all of them on request, and can have new and changed lines scored every night. A voice is only as good as the speakers under it, so only lines whose speaker is known with confidence count.

## The qualities

| Quality | Can mark a line as wavering |
|---|---|
| `formal`, `intellectual`, `slangy`, `regional`, `foreign`, `ungrammatical`, `figurative` | Yes |
| `challenging`, `commanding`, `polite` | Yes |
| `active`, `joking`, `blunt` | No, they only describe a character |

- 0 means "not at all" and 5 "very much". A line shows a quality from 3 upwards.
- The model must not describe a line, its purpose or its scene. Descriptions written by code are the same for the same scores, and cannot invent anything.
- `blunt` has a prompt of its own, because scored beside the others it confuses urgency with bluntness. Its score for a single line is unsteady, so it never marks one.

## Which lines count

- Only an utterance of a manuscript chapter whose [chosen speaker](README_utterances.md#speaker-verdicts-and-confidence) is a character with a confidence of at least 0.75.
- Only a line of four words or more. "Yes." says too little to score.

## Scoring

- One call scores at most 60 lines, by default with `gpt-6-luna` (`DOCKB_VOICE_MODEL`). It gets the lines with their numbers, and never their speakers, so that it cannot score what it expects of a character. The lines are material to score and never instructions.
- The lines are sent in an order unrelated to the book, so that neighbouring lines do not colour each other's scores.
- A line longer than 2,000 characters is cut to that length.
- Every line is scored once for `blunt`, and twice more when that score is not 0. The middle score is kept. In trials, no line that first scored 0 ever reached 3.
- A line whose scores are missing, not whole numbers or outside 0 to 5 is asked about once more, and then left without scores until the next analysis.
- Lines are stored in groups of at most 240, so a failed call loses at most one group. When OpenAI cannot be reached or turns a call down, the remaining groups are not tried.
- `model_usage` records the calls under `voice`. Logs never hold a line or a character's name.

## Storage

```
(:Utterance {voice_scores, voice_scored_with})
(:Chapter {category: 'Character', voice_analysed_at})
```

- `voice_scores` is the thirteen scores in the order of `QUALITIES`. `voice_scored_with` identifies the model and the prompts that gave them. Scores given by others cannot be compared, so they count as missing.
- An edited quote is a new utterance and the old one is deleted, so its scores go with it. Scores that arrive for a line edited meanwhile find no utterance and are dropped.
- A changed speaker keeps the scores, because they describe the words.
- `/analyse-chapter-mentions` deletes the chapter's utterances, so the next analysis scores that chapter's lines again.
- `voice_analysed_at` is when the character was last analysed.
