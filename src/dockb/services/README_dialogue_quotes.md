# Dialogue in single or double quotes

## Executive Summary

This note specifies a planned design that is not built yet. Some writers put dialogue in double quotes
and others, often in Australia and Britain, in single quotes. A setting on each document tells DockB
which kind it uses, so that DockB can find the dialogue and work out who speaks it. A user setting
supplies the starting value for new documents.

Single quotes are harder to read than double ones, because a closing single quote is the same character
as an apostrophe. This note gives the rules that tell them apart.

## The setting

**Settings → Document…** gains **Dialogue uses**, with the choices **Double quotes** and **Single
quotes**. It belongs to the document because a writer can have books of both kinds. It is stored as
`dialogue_quotes` beside `narrative_perspective`, both in the graph and in the document's metadata file,
so rebuilding the graph from the files keeps it. A document with no stored value uses double quotes, and
an update that leaves the value out keeps the stored one.

**Settings** in the user menu gains **New documents use**, with the same choices. It is stored as
`app_state.dialogue_quotes`, is double until the writer changes it, and is disabled offline. An imported
document takes this value unless its metadata file already has one. Changing it never affects a document
that already exists.

A change to a document's setting alters which of its text counts as dialogue, so it clears
`dialogue_checked_at` on every sentence of that document, and the dialogue pass runs again. A quote that
is no longer found loses its utterance and its `model` speaker. The dialog says this and asks the writer
to confirm. `data-speakers` corrections are kept in the chapter files. The change asks the model nothing:
a newly found quote has only its deterministic speaker until its chapter is next saved or analysed.

## Finding dialogue

With double quotes, the rules are those of `find_dialogue` today.

With single quotes, `'`, `‘` and `’` can mark dialogue, and double quotes are nested quotes that never
open dialogue. Pairing and continuing into the next paragraph work as they do for double quotes, once
each single mark has been given a role:

- **Apostrophe:** a mark between two letters or digits, as in `don't`. So is a `’` at the start of a
  word, and a `'` or `‘` that starts `'tis`, `'twas`, `'twere`, `'twould`, `'em`, `'til`, `'n`, or a
  two-digit year or decade such as `'45` or `'90s`. Short forms that are also words, such as `'cause` and `'round`, are left out,
  because dialogue can start with them.
- **Opening:** any other mark at the start of a paragraph or sentence, or after a space, dash, opening
  bracket or double quote, unless a space or closing punctuation comes straight after it.
- **Closing:** any other mark after a character that is not a space, with no letter or digit after it in
  the same sentence.

A sentence boundary counts as a space, because a stored sentence may have no space after its last word.

A closing mark can also be an apostrophe, as in `the dogs' bowl`. Speech nearly always ends in
punctuation, so inside an open quote the first mark that follows punctuation closes it. A mark that
follows a letter or digit closes it only if no mark follows punctuation before the next opening mark or
the end of the paragraph.

These rules can still misread a sentence. The writer can fix a short form at the start of a word by
typing `’`.

## What else follows the setting

Each of these depends on the kind of quote, so each must use the same roles as `find_dialogue`:

- the quote marks the dialogue pass normalizes on graph tokens, which become `‘` and `’`
- the warning for a quote nested in the same kind of quote, in `nested_quotes.py`
- the formatting popup's **Dialogue** button and the matching of a selection to its quote, in the
  editor's `quotedText.ts`

The spacing of ellipses in `ellipses.py` does not follow the setting. It already treats both kinds of
mark as quotes in every document, because a nested quote uses the other kind.
