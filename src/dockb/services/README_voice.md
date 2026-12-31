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

## Describing a voice

Most lines score 0 on most qualities, so an average hides the lines that make a voice. The size of a quality in a voice is therefore its **peak**, the average of the strongest tenth of the character's lines, and never of fewer than three.

- A character with at least 80 scored lines is a main character. Each is compared with the other main characters, one vote each, because a character who speaks a lot would otherwise set the standard.
- A quality is mentioned when the character's peak differs from the others' by at least 0.3 and the averages differ by more than chance explains, at least twice the standard error. A gap under 0.7 is "a little" more or less, and one of 1.5 or more is "far" more or less.
- Two things are counted from the text without the model: how often the character contracts words where they could, and how many of their words have nine letters or more. Capitalised words are left out, so that names do not count as hard words.
- The description says that the voice wavers when a style quality that sets the character apart by 0.7 or more, one of `formal`, `intellectual`, `slangy`, `regional` and `foreign`, is wholly absent from at least 40% of their lines.
- A character with 30 to 79 scored lines, or one with fewer than two others to compare with, is described by what they often show, and the description says why there is no comparison. One with fewer than 30 is not described.
- A description holds no numbers.

## Finding where a voice wavers

A line wavers when it shows a quality that at most 2% of its speaker's lines show, counting the line itself. A character with fewer than 50 scored lines therefore has no wavering lines, because one line in 49 is already more than 2%. The note beside the line names the qualities, as in "More slangy and regional than Jael almost ever is."

This finds a line that stands out. It does not find a voice that is wrong throughout, which only the description shows.

## Analysing on request

- An analysis covers one character or, without one, every character who has a line that counts. It scores the lines that lack scores, so repeating it costs nothing until lines change.
- It runs in the background, because a whole book takes longer than a request may. The writer can go on working, and asks for its progress meanwhile.
- An account has one analysis running at a time, whichever document it is for. This limits what a caller can spend by asking repeatedly.
- `voice_analysed_at` is set on each character of the analysis at its end. A character who has lines but got no scores is left out, because nothing is known about their voice. An analysis that OpenAI's failure stops sets it for no one, and keeps the scores it already stored.
- The progress of an analysis is forgotten when the server restarts. Its scores are kept.
- A voice is only answered for a character who was analysed. Lines without scores, because they are new or were edited, are counted as `unscored_lines` so that the writer can be told.

The writer starts one with `/analyse-voice`, which describes the voices, or with **Analyse voice** on a character
chapter, which also shows where the voice wavers (`README_markdown_editor_ui.md`, the **Voice** filter).

## Analysing at night

- A document's `nightly_voice_analysis` setting turns it on. It is off by default, because nothing that costs credits runs unless the writer has asked for it (`README_billing.md` §1).
- While it is on, a saved chapter's lines that lack scores are scored after hours, behind the chapter's attribution, which finds who speaks them. The job reads the setting when it runs.
- Only characters who were analysed before are included, so turning the setting on never sets off the analysis of a whole book.
- `voice_analysed_at` moves forward for a character when the night leaves none of their lines in the document without scores.
