# MCP Manuscript Tools

## Executive Summary

This is the specification of the tools that let the editor's chat assistant read a writer's books: list the documents
and chapters, read a chapter, search the text by its words or its meaning, look up a character, and see who is
mentioned and who speaks. Every tool takes its arguments from one small set of names and answers in one shape, so a
model that has learned one tool can use the others, and the id that one tool answers is the argument that the next one
takes.

The tools only read, and only the books of the account that sent the prompt. They are in `tools.py`. The token, the
account and the read-only rule are specified in `README_mcp_auth.md` at the repository root.

## Request

A request is a JSON object. A tool takes only the arguments it needs, always under these names:

| Argument | Meaning |
|---|---|
| `document_id` | The document to read. |
| `chapter_id` | A chapter of that document. |
| `paragraph_id` | A paragraph of that chapter. |
| `character` | A character, by chapter id, chapter title or name. |
| `text` | The words to find. |
| `description` | What a passage is about, in the caller's own words. |
| `offset` | How many results to skip. It is 0 when left out. |

- No tool takes an account name or id. The token names the account, and an argument that could name another one would
  let text in a manuscript steer the model towards somebody else's books.
- `chapter_id` must belong to `document_id`. Otherwise the call is an error.
- `character` is tried as an id, then a title, then a name. When a name fits several characters, the call is an
  error that lists each one's id and title, because choosing one silently would answer about the wrong person.
  `find_character` is the exception: it answers all of them.
- A name fits a character when it equals a nickname, the first name, the surname, or the full name with or without the
  middle names, ignoring accents and case (`services/character_references.py`).

## Response

A response is a JSON object with the same three fields for every tool, including a tool that has one result:

```json
{"items": [], "total": 42, "next_offset": 20}
```

- `items` holds the results, in reading order where they come from the text.
- `total` counts all the results, not only those in this answer.
- `next_offset` is the `offset` of the next call, or null when nothing is left.

A search that finds nothing answers empty `items`. An unknown document, chapter or character is a tool error, and so is
one that belongs to another account. The message is the same for both, so that it does not confirm that the other exists.

An `offset` past the last result answers empty `items` with the true `total`. A negative one is an error.

### References

Every item names what it is about with these objects, and never with a bare id or title:

| Field | Shape |
|---|---|
| `document` | `{"id", "title"}` |
| `chapter` | `{"id", "title", "index"}` |
| `character`, `pov`, `speaker` | `{"id", "title"}`, where both belong to the character's chapter |
| `mentions`, `speakers` | An array of character references |
| `paragraph` | `{"id", "index"}` |

A chapter's `index` is its position in the document, and a paragraph's `index` is its position in the chapter. Both
count from 0. A reference to nobody is null, such as the `pov` of a chapter that has none.

### Answer size

An answer holds as many whole items as fit in `MAX_RESPONSE_CHARS` (`services/response_limit.py`). At least one item is
always answered, so that a caller following `next_offset` reaches the end. An item too long for an answer by itself is
shortened at the end of its longest list or text, and says by how many entries or characters in a field named after it,
such as `sentences_omitted` or `role_omitted`.

## Tools

| Tool | Arguments | One item for each |
|---|---|---|
| `list_documents` | `offset` | document |
| `list_chapters` | `document_id`, `offset` | chapter |
| `get_chapter` | `document_id`, `chapter_id`, `offset` | the chapter |
| `find_text` | `document_id`, `text`, `offset` | chapter that contains the text |
| `find_character` | `document_id`, `character`, `offset` | character that the name fits |
| `get_character` | `document_id`, `character` | the character |
| `find_paragraphs` | `document_id`, `criteria`, `include_characters`, `offset` | paragraph that the criteria select |
| `find_passages` | `document_id`, `description`, `offset` | passage, best first |
| `find_related_passages` | `document_id`, `chapter_id`, `paragraph_id`, `offset` | passage in another chapter, nearest first |
| `list_mentions` | `document_id`, `chapter_id`, `offset` | paragraph |
| `list_quotes` | `document_id`, `chapter_id`, `offset` | quote |
| `find_quotes` | `document_id`, `character`, `text` (optional), `offset` | quote |

### `list_documents`

```json
{
  "document": {"id": "d1", "title": "The Long Road"},
  "settings": {
    "author": "A. Writer",
    "narrative_perspective": "",
    "dialogue_quotes": "double",
    "header_name": "",
    "nightly_attribution": false,
    "nightly_pov_analysis": false,
    "nightly_passage_index": false,
    "nightly_voice_analysis": false,
    "pov_suggestions": false
  },
  "word_count": 81250
}
```

`narrative_perspective` is a code from `narrative_perspectives.py`, or empty when the writer has not chosen one.
`word_count` is the count that the editor shows for the document, which includes its character chapters.

### `list_chapters`

```json
{
  "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
  "category": "Chapter",
  "act": "Act 1",
  "pov": {"id": "k1", "title": "Karakas"},
  "word_count": 3120,
  "mentions": [{"id": "k2", "title": "Cooper"}],
  "speakers": [{"id": "k1", "title": "Karakas"}]
}
```

Character chapters are listed too, with the `category` "Character". `speakers` are the characters chosen as the speaker
of at least one quote in the chapter. A character is named only when their chapter is in the same document, because a
stored `pov` can hold the id of a chapter elsewhere.

### `get_chapter`

```json
{
  "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
  "markdown": "---\nid: c7\n..."
}
```

- `markdown` is the canonical chapter file, specified in `infrastructure/markdown/README.md`: front matter, then one
  span for each paragraph, with its id, mentions, names and speakers.
- `offset` and `total` count paragraphs here, because a chapter can be longer than one answer. The markdown is divided
  only between paragraphs, and only the part at `offset` 0 has the front matter. The parts joined by a newline are the
  whole file. An `offset` at or past the last paragraph answers empty `items`, except that a chapter without paragraphs
  answers its front matter at `offset` 0.
- A paragraph too long for an answer keeps the leading sentences that fit, and the item says how many are left out in
  `sentences_omitted`. The tools cannot read those sentences. Refusing the paragraph would stop a caller from reading
  past it.
- The markdown is rendered from the graph. `ChapterService.open_document` must not be used, even with `readonly`,
  because it writes and commits the chapter's file when that is missing.
- The front matter names the point-of-view character by title, which the caller of `render_chapter_markdown` must
  supply in `attrs`. The renderer's own default leaves it out.

### `find_text`

```json
{
  "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
  "paragraphs": [{"id": "p31", "index": 30}]
}
```

- Text matches by the rule of the editor's Word filter (`services/word_match.py`), so that the assistant and the editor
  find the same chapters. Case, the kind of quotation mark and the amount of whitespace make no difference.
- A match lies within one paragraph.
- Blank `text` is an error, and so is `text` over 500 characters, because it becomes a regular expression that is run on
  every paragraph of the book.
- Character chapters are not searched.

### `find_character`

```json
{"character": {"id": "k1", "title": "Karakas"}}
```

Every character whose id, title or name fits is answered, because one name can belong to two people, and a title can be
somebody else's name. `ChapterRepository.find_character_by_name` answers only the first, so it cannot serve this tool. A
name that fits nobody answers empty `items`.

### `get_character`

```json
{
  "character": {"id": "k1", "title": "Karakas"},
  "names": {"first_name": "Tobias", "middle_names": [], "surname": "Karakas", "nicknames": ["Tobi"]},
  "age": 41,
  "location": "Brisbane",
  "gender": "male",
  "role": "Lead detective",
  "occupation": "Police Sergeant"
}
```

- `role` and `occupation` are the text after "Role in Story:" and "Occupation:" in the character's chapter, read by
  `ChapterRepository.character_descriptions`. They are not properties of the character, because the writer already
  keeps them in that text, and a second copy could disagree with it.
- `age` and `gender` are null when they are not set. The text fields are empty.

### `find_paragraphs`

The only tool that combines words, text and characters with "and" and "or". Its criteria tree is described in the
tool's own schema, and `services/README_mentions.md` specifies how a character is matched. An item has `chapter`,
`paragraph` and `mentions` as references, `layout`, `sentences`, and `matched_sentence_ids` and
`matched_sentence_indexes`, which mark the sentences that the words and text select.

A character in the criteria resolves as the `character` argument does, so a name that fits nobody or several characters
is an error. Matching nothing would look like a book that never mentions the person.

### `find_passages`

```json
{
  "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
  "paragraphs": [{"id": "p31", "index": 30, "text": "Oke returned and sat down."}]
}
```

Finds the passages nearest in meaning to `description` (`services/README_passage_search.md`). The ten nearest are
answered whether or not they are about it, because no score separates the two reliably. The summaries that a passage is
found by are not answered, because a model wrote them and they can be wrong. A document without an index is an error
that names the setting.

### `find_related_passages`

Finds the passages of other chapters nearest in meaning to the one that holds the paragraph
(`services/README_passage_search.md`). An item is the same as that of `find_passages`, and the nearest are answered
whether or not they share a subject. It makes no paid call. A paragraph that is not in the chapter is an error, and so is
a chapter that is not indexed yet.

### `list_mentions`

```json
{
  "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
  "paragraph": {"id": "p31", "index": 30},
  "mentions": [{"id": "k2", "title": "Cooper"}],
  "checked": true
}
```

Every paragraph of the chapter is answered. `checked` is true in states 2 and 3 of `services/README_mentions.md`. In the
other two states it is false and `mentions` is empty. Without `checked`, a paragraph that has not been evaluated would
look like one that mentions nobody.

### `list_quotes` and `find_quotes`

Both answer the same item:

```json
{
  "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
  "paragraph": {"id": "p31", "index": 30},
  "quote": {"id": "u12", "text": "Where were you?"},
  "speaker": {"id": "k1", "title": "Karakas"},
  "confidence": 0.8,
  "method": "gender"
}
```

- The speaker is the one that `choose_speaker` (`services/utterances.py`) chooses, so the assistant and the editor name
  the same person. `confidence` and `method` belong to that verdict.
- `method` is answered because `confidence` alone does not say whether the writer, the model or a rule decided.
- `speaker` is null when no character has the quote. `confidence` and `method` are null as well when the quote has no
  verdict.
- `paragraph` is the one that the quote starts in.
- `text` is the quote's stored text (`services/README_utterances.md`), which has no quotation marks. A quote over
  10,000 characters keeps its beginning, and `quote.text_omitted` is how many characters are left out.
- Quotes come in reading order: by chapter, then paragraph, then place in the paragraph.
- A `speaker` is named only when their chapter is in the same document.
- `find_quotes` searches the whole document for quotes whose chosen speaker is `character`. `text` narrows them to the
  quotes that contain it, by the same rule and limits as `find_text`, and must be in the quote itself and not only in
  its paragraph.

## Rules for every tool

- A tool reads through `ManuscriptReaders` and is registered as read-only.
- A tool starts no paid model call. Mentions and speakers are the stored verdicts. `find_passages` is the one exception
  (`README_mcp_auth.md` §4).
- One chat prompt can make a limited number of calls (`README_mcp_auth.md` §4). The error past the limit asks the model
  to answer from what it has read and to say that the answer may be incomplete.
- Every read is scoped to the token's account, and every tool has a test that account B is refused account A's data.
- Logs hold ids and counts. They hold no manuscript text, searched text or character names. The MCP library logs the
  message of every `ToolError`, so an error that names characters is returned as an error result and never raised as one.

## The chat prompt

`services/ai_chat.py` names the tools in `allowed_tools` and describes their fields in its prompt. A tool that is not in
`allowed_tools` cannot be called from the chat, and the highlight button needs the prompt to say where the chapter id,
paragraph id and sentence positions are.
