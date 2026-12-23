# Formatting popup

## Executive Summary

This note describes the popup of buttons that appears beside text the writer selects in the
WYSIWYG editor. It puts formatting where the writer is already looking, rather than in the
response strip below the editor: italic, bold, underline, monospace and font size, a paragraph's
quote layout, clearing formatting, and opening the speaker dialog for a quote of the kind the document uses.

It says when the popup opens and closes, where it sits so that none of it falls off the window,
and which rows it shows for which selection. Its buttons run the same editor functions as the
response strip's, so formatting from either behaves the same.

## When it opens and closes

- It opens once a selection is made: on mouse release, 500 ms after the last Shift-key change to
  the selection, on right-click over a selection, and on Enter with a selection.
- It closes on Escape, on a scroll of the editor, on choosing a button, when the selection changes
  (typing over the selection changes it), on a switch to the raw editor, and when another chapter
  loads.
- It is only for the WYSIWYG editor; the raw editor has no popup.

## Where it sits

The popup sits above the selection's first line, its left edge at the start of the selection.
When there is no room for all of it between the top of the window and that line, it sits under
the selection's last line instead, its left edge where the selection ends. Either way it is moved back inside the window, so none of it is
ever off an edge. It does not take focus, so the selection and the caret stay in the text.

## Its rows

1. **Italic (^I)**, **Bold (^B)**, **Underline (^U)**, **Monospace**, **Normal font**
2. **Large**, **Small**, **Normal size**
3. **Quote paragraph (as being read)**, **Quote paragraph (as being written)** — only when the
   selection covers a whole paragraph (or all but one character of it), and only the layouts that
   would change it.
4. **Clear formatting**
5. **Dialogue** — only when the selection is a whole quote, or lies inside one, of the kind the
   document uses (`dialogue_quotes`). In double quotes, a quote opens at a double quote character of
   any kind with an even number of them before it in the paragraph, and closes at the next one. In
   single quotes, `quotedText.ts` repeats the server's rules in
   `src/dockb/services/README_dialogue_quotes.md`. Both sides are tested with
   `tests/fixtures/single_quoted_dialogue.json`, so a change to one needs the same change to the other.

Italic, Bold and Underline toggle (see the frontend README). **Normal font** clears italic, bold,
monospace and underline but leaves the size; **Normal size** sets `1em`; **Clear formatting** does
both. The buttons run the response strip's registered functions: `format`, `quote` and
`dialog-attribution` (see `README_response_area.md`).
