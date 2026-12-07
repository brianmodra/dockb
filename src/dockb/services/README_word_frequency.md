# Word frequency

## Executive Summary

This note describes the report behind **File → Word frequency…**, which shows a writer the words, phrases, and names a document uses most. It exists so a writer can find habits they cannot see from inside a chapter, such as a gesture repeated fifty times.

The report is counted from the saved text each time it is asked for, and nothing about it is stored. It works for any English document; a document with character sheets also gets its names grouped by character.

## What is counted

- The manuscript chapters, as last saved. Character chapters are left out.
- Case is ignored and exact forms are counted: "look" and "looked" are different words. A hyphenated word or a contraction is one word.
- A phrase is two to five words in a row with only whitespace between them, inside one sentence.
- Each list holds its 100 most frequent entries that occur at least twice.
- The one-word and two-word lists leave out names and any entry containing an article, preposition, conjunction, pronoun, "not", "there", or a form of "to be", "to have", or another helper verb, because those would fill both lists. The longer lists leave out nothing.
- "I", names, and words the document almost always capitalises are shown with their capitals, and everything else in lower case. Apostrophes are shown as the document writes them, because a click on an entry searches the text for it.
