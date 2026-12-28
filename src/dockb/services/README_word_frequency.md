# Word frequency

## Executive Summary

This note describes the report behind **File → Word frequency…**, which shows a writer the words, phrases, and names a document uses most. It exists so a writer can find habits they cannot see from inside a chapter, such as a gesture repeated fifty times, or a word used again too soon after its last use.

The report is counted from the saved text each time it is asked for, and nothing about it is stored. It works for any English document. A document with character sheets also gets its names grouped by character, and a count of the paragraphs each character is in.

## What is counted

- The manuscript chapters, as last saved. Character chapters are left out.
- Case is ignored and exact forms are counted: "look" and "looked" are different words. A hyphenated word or a contraction is one word.
- A phrase is two to five words in a row with only whitespace between them, inside one sentence.
- Each list holds its 100 most frequent entries that occur at least twice.
- The one-word and two-word lists leave out names and any entry containing an article, preposition, conjunction, pronoun, "not", "there", or a form of "to be", "to have", or another helper verb, because those would fill both lists. The longer lists leave out nothing.
- "I", names, and words the document almost always capitalises are shown with their capitals, and everything else in lower case. Apostrophes are shown as the document writes them, because a click on an entry searches the text for it.

## Words repeated close together

- Two uses of a word are close when they are in the same chapter and at most three paragraphs apart: a word in one paragraph is close to its uses in that paragraph and in the three before and after it. A blank paragraph is not counted.
- An entry's count is the number of its uses that have another use close by, so a word used often but always far apart is not listed, and a lone use elsewhere does not add to the count.
- The list leaves out what the one-word list leaves out. It holds the 100 entries with the highest counts, highest first.

## What is a name

A capitalised word is a name when it is part of a character's first, middle, or last name or nickname, or when the document nearly always capitalises it and spaCy mostly tags it as a proper noun. That second rule finds people without a character sheet, and places. Words in all capitals, such as GPS, and the days and months are not names. spaCy's tag is not asked about a word with an apostrophe (`O’Donnell`), which it tags badly.

A name that is also an ordinary word, such as Will, counts as the name when it is capitalised inside a sentence. At the start of a sentence spaCy's tag decides. A title counts as part of the name after it, so "Mr Adams" is in neither short list.

## Who a name belongs to

Name words in a row are one name, so the "Adams" of "Jael Adams" is never counted as an "Adams". Accents are ignored. The first rule that applies decides:

1. A first name, middle name, or nickname with the surname belongs to that character.
2. A title with a surname belongs to the one character with that surname and the title's gender. When every character with the surname is known to be of the other gender, it belongs to nobody on the sheets and keeps its title: "Miss Karakas".
3. Otherwise the name is matched the way a POV name is: nickname, then first name, then surname, then full name.

When a rule leaves several characters, the `NAMES` link the mentions pipeline stored on the word picks one of them. Without a link the name gets a row of its own, because choosing the first sheet would credit a character at random. A name that matches nobody also gets its own row.

Each row lists the forms it was counted from. A form shows its title when rule 2 was used, as in "Miss Adams".

## How many paragraphs a character is in

Every character sheet has a row, even at zero, so a writer sees who has dropped out of the book. A row counts manuscript paragraphs three ways:

- `mentioned`: the paragraph has a valid `MENTIONS` verdict for the character, so a name, a pronoun, or a description counts, in narration or in somebody's dialogue. A paragraph edited since it was judged has none until it is judged again.
- `speaks`: the character is the chosen speaker of a quote in the paragraph. A quote that runs over several paragraphs counts in each. Its `SPANS` links are lost when an edit splits its sentences afresh, so the paragraph it starts in counts without them.
- `paragraphs`: either of those, counted once. The rows are ordered by it, and then by title.

These read the verdicts that [README_mentions.md](README_mentions.md) and [README_utterances.md](README_utterances.md) specify, so they agree with the Mentions and Spoken filters, and no model is called.
