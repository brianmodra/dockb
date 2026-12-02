# Character Voice

## Executive Summary

This note specifies a planned design that is not built yet. It describes each line of dialogue with labels from a fixed set, such as register, grammar, vocabulary and politeness, so that a character's overall voice can be summarised, and the lines that do not fit it can be found, mostly by database query. A model is needed only to label the lines and to write the final description. A list of each character's distinctive words, computed without a model, catches the slang and verbal tics that fixed labels miss.

The labels sit on the utterances specified in [README_utterances.md](README_utterances.md), which record who speaks each quote and how sure that is. Labels are split into the habits that make up a voice and the state of the moment, such as anger or a lie, so that a line spoken in a temper is not reported as out of character. A voice profile is only as good as the speaker attribution under it, so it counts only lines whose speaker is known with confidence.

## Stable traits and situational state

Each utterance is labelled on a fixed set of dimensions, each with a fixed set of values. The dimensions fall into two kinds:

- **Stable traits** describe how the character habitually speaks. A character's voice profile is built from these.
- **Situational state** describes the moment. It explains why a line departs from the profile, so that an angry line or a lie is not reported as out of voice.

Stable traits:

| Dimension | Values |
|---|---|
| `register` | formal, neutral, casual, intimate, coarse |
| `grammar` | standard, dialectal, erroneous, fragmentary |
| `syntax` | fragment, simple, compound, complex, run-on |
| `vocabulary` | plain, elevated, technical, archaic, slang |
| `dialect` | none, regional, class, second-language, period |
| `politeness` | deferential, polite, neutral, curt, rude |
| `directness` | direct, hedged, evasive |
| `humour` | none, dry, playful, sarcastic |
| `contractions` | none, some, heavy |
| `profanity` | none, mild, strong |
| `length` | terse, moderate, expansive |

`dialectal` grammar is consistent non-standard usage that belongs to the character; `erroneous` is a mistake that does not.

Situational state:

| Dimension | Values |
|---|---|
| `emotion` | calm, angry, afraid, sad, joyful, excited, contemptuous, ashamed |
| `speech_act` | statement, question, command, request, exclamation, threat, joke, lie |
| `audience` | equal, superior, subordinate, intimate, stranger, crowd |

## Storage and labelling

- Labels are properties on the Utterance, with `voice_method`, `voice_confidence` and `voice_checked_at`. An edited quote gets a new utterance id and the old utterance is deleted with its labels, so labels never describe text that has changed.
- `contractions`, `profanity` and `length` are computed from the tokens, with no model call.
- The other dimensions come from one model call per chapter. The call sends only utterances that have no labels yet. The prompt gives a fixed rubric with a definition and an example for every value, and runs at temperature 0, so that labels mean the same thing in every chapter. An answer holding a value outside the tables is rejected, as an invalid attribution entry is.
- An utterance under four words ("Yes.") carries too little signal to label, so its stable traits are `insufficient` and the profile ignores it.

## Distinctive words

Fixed labels cannot capture idiosyncrasy. "Casual, slang, curt" may describe half the cast; what sets a voice apart is its particular words, tics and pet phrases. A character's distinctive words are the words and short word sequences they use far more often than the rest of the cast's dialogue, ranked by log-odds against everyone else's utterances. They are computed from tokens, need no model call, and are where slang and verbal tics show up.

## Profile and outliers

- A character's voice profile is the distribution of each stable trait over their utterances, together with their distinctive words. Only utterances whose winning `SPOKEN_BY` confidence is at least 0.75 count, so misattributed lines do not distort it.
- An outlier is an utterance whose value on some stable trait is rare for that character, below 10% of their labelled utterances. It is reported together with its situational labels and surrounding narration, so that a reader, or a model, can judge whether the departure is deliberate or inconsistent.
