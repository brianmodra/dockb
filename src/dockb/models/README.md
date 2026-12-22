# model hierarchy

## Executive Summary

This note is the map of DockB's text model, for someone who needs to know how a manuscript is split into pieces the rest of the system can store and edit. A document holds chapters, a chapter holds paragraphs and the scene breaks between them, a paragraph holds sentences, and a sentence holds tokens. The classes live in this directory; this note names the hierarchy and the properties whose meaning the code does not show.

A token is a word, number, punctuation, or whitespace, and carries its own inline formatting, in which underline is kept apart from italic so a word can be both. A paragraph carries its layout (normal or quoted, reading or writing), the writer's speaker corrections from its `data-speakers` attribute as `manual_speakers`, and formatting runs that are folded onto tokens when the text is tokenized. A sentence records which of its token ranges are dialogue and when that was checked. Quote marks are normalized on the tokens in the graph only, never in the chapter's markdown.

The system of models is a hierarchy of classes as follows:

## Document
Document has a list of Chapter objects.
## Chapter
Chapter has a list of Paragraph objects, and a list of SceneBreak objects.

A scene break separates two paragraphs. It names the paragraph it stands before,
because a scene starts at its break and its own attributes will belong there.
The paragraph list is untouched by breaks, so code that only reads paragraphs
does not see them.
## Paragraph
Paragraph has a list of Sentence objects.

A paragraph's layout is `layout_kind` (`normal` or `quoted`) plus
`layout_variant` (`reading` or `writing` for a quote, empty for normal).
`manual_speakers` holds the writer's speaker corrections exactly as the
paragraph's `data-speakers` attribute writes them, one string per entry; what an
entry means is specified in `services/README_utterances.md`.
`format_runs` is a transient list of character-range formatting runs over the
paragraph text; hydration slices it onto the paragraph's sentences, and
tokenization folds each sentence's runs onto whole tokens.
## Sentence
Sentence has a list of Token objects.

`format_runs` is transient: it carries formatting for a sentence that has not
yet been tokenized, then is cleared once the runs are applied.

A sentence also carries `is_dialogue`, `dialogue_checked_at`, and the token
ranges of its dialogue: `dialogue_start_token`/`dialogue_end_token` mark the
first range, and `dialogue_spans` holds every inclusive range. The graph stores
the spans as a flat list of integers. Quote marks are paired across a chapter's
paragraphs and normalized to `“`/`”` on the Token nodes; canonical markdown is
never rewritten.
# Token
A token is either a word or punctuation,
or white space, and white space can be any
combination of one or more spaces, newlines, or
tab character.
A Token will be enumerated as either:
- NUMBER
- WORD
- PUNCTUATION
- EXTENDED
  and the text of the Token will follow the limitations
  imposed by its enumerated type.

A Token does not have a list of any other objects.

A Token can contain trailing whitespace.

A Token also stores inline formatting: `style` (italic, normal), `weight`
(bold, normal), `family` (monospace), `size` (an `em` value), and `decoration`
(underline, none). Underline is a decoration rather than a style so that text
can be italic and underlined at once. An empty value means the token inherits;
an explicit `normal` or `none` overrides an inherited one. A token stored with
the style `underline` is read as the decoration `underline` with no style. Formatting is whole-token, and a run that touches a token's
trailing whitespace covers that token too.

When we invoke Language.__call__() using a Language callable from spacy
and call it with a string of text (the sentence), it returns a Doc object which can be
iterated to get all the tokens in it. These are of type spacy.tokens.Token.
Our Token class (dockb.models.Token) is quite similar, except it exists in our
hierarchy, not spacy's.

See the SentenceTokenizer.tokenize method in  @src/dockb/services/semantics/sentence_tokenizer.py
