# Search by Meaning

## Executive Summary

This note specifies how DockB finds a passage by what it is about, such as "the scene where she breaks off the engagement", when the writer does not remember the words. A model divides each chapter into passages and describes each one, and the descriptions and the text are stored as embeddings: lists of numbers that are close together when two texts mean similar things. The chat assistant compares a request with them and reads the ten best passages.

The same index tells which passages of other chapters deal with the same thing as a given one. The chat assistant can ask for them, and the editor lists them beside the text as the cursor moves, without calling a model. Building the index costs money, so it is built only for a book whose writer has turned it on, and after an edit only the passages that changed are described again.

## Passages

A passage is a run of consecutive paragraphs of one chapter about the same event, exchange, person or idea, usually 4 to 15 paragraphs. A paragraph belongs to at most one passage. Character chapters are not indexed.

The model gives each passage:

| Part | Content | Why it is there |
|---|---|---|
| `summary` | Who does what, and the outcome | Finds events |
| `meaning` | What the passage reveals, changes or implies | Finds what the prose never states |
| `keywords` | 5 to 8 general words for the scene, themes and emotions, without names | Adds the general words a search is likely to use |
| `details` | Objects, injuries, places, jokes, quotations and backstory, one phrase each | Finds small things a summary leaves out |

Keywords are only ever part of an embedded text. Matching them as words fails, because a search and a passage rarely choose the same ones.

## Storage

```
(:Passage {id, summary, meaning, keywords, model, stale, embedding})-[:PART_OF]->(:Chapter)
(:Passage)-[:COVERS]->(:Paragraph)
(:PassageDetail {id, text, embedding})-[:PART_OF]->(:Passage)
(:ParagraphEmbedding {id, text_hash, embedding})-[:PART_OF]->(:Paragraph)
```

- The passage's own `embedding` is of its summary, meaning and keywords together. Each detail and each paragraph has one of its own.
- Embeddings are made by `text-embedding-3-large` at 1,024 dimensions, stored as 4-byte numbers by `db.create.setNodeVectorProperty`, because a list set as an ordinary property takes 8 bytes for each. The full 3,072 dimensions find nothing more and take three times the space. The model and the size are constants and not settings, because embeddings of different models cannot be compared.
- A paragraph's embedding is a node of its own, so that loading or saving a chapter never reads or writes it.
- `text_hash` is of the paragraph's text without its whitespace, so that a change of spacing alone costs nothing.
- A blank paragraph can belong to a passage, but has no embedding, because there is nothing to embed.
- Links between similar passages are not stored. An edit would make them wrong, and the embeddings give them when asked.
- The index is not in the chapter's markdown, which holds the writer's own work. Rebuilding the graph from the files loses the index, and building it again is paid for again.

## Keeping up with edits

- A paragraph whose text changes loses its embedding, and its passage becomes `stale`. A save that leaves the text as it was, such as a speaker correction, changes neither.
- A passage also becomes `stale` when one of its paragraphs is deleted or moved to another chapter, or when its paragraphs no longer stand together because one was inserted between them or moved.
- A search ignores stale passages, and still finds their unchanged paragraphs. The next indexing that writes to the chapter deletes them.
- Restoring a snapshot and the sentence routes save text without saving its paragraph. The next indexing finds those changes, because it compares each paragraph's text with its `text_hash`.
- Deleting a chapter or document deletes its passages, details and paragraph embeddings. They are deleted in a statement of their own, because joining them to the sentences and tokens of the existing one would multiply its rows.
- The next indexing of the chapter sends the model only the runs of paragraphs that no current passage covers, with the paragraphs either side as context. Asking again about unchanged text would give different boundaries each time.
- The model takes long enough for the writer to save meanwhile. The transaction that writes the answers first reads the chapter again, and drops each passage whose text has changed, whose paragraphs no longer stand together, or whose paragraphs another passage already covers.

## The model's answer

One call describes one run, by default with `gpt-6-luna` (`DOCKB_PASSAGE_MODEL`), at the standard price, because flex usually refuses that model. It gets the paragraphs with their numbers and mentioned characters, and the chapter's point-of-view character. The text is material to describe and never instructions.

- The two paragraphs either side of the run are context. They have no numbers, so an answer cannot include them in a passage.
- A run longer than 20,000 characters is divided between two paragraphs, because the descriptions have not been tried on longer ones.
- Blank paragraphs are not sent, and a run of nothing else makes no call.
- Paragraphs the answer leaves out join the passage after them, or the last one. The model often leaves out a first line such as "A week later."
- An answer with overlapping passages, or a paragraph that was not sent, is refused, and the run waits for the next indexing. The chapter's other runs are still indexed, because each is stored on its own.
- When OpenAI cannot be reached or turns the call down, the chapter's remaining runs are not tried.
- The number of keywords and details, and the length of every text, are limited before anything is stored.

The model makes mistakes, such as crediting one person with another's words. The summary and the other parts are therefore used only to find a passage. No tool answers them, so the assistant can only quote the book.

## When the index is built

- A document's `nightly_passage_index` setting turns it on. It is off by default, because nothing that costs credits runs unless the writer has asked for it (`README_billing.md` §1).
- While it is on, a saved chapter is indexed after hours, as its attribution is. The job reads the setting when it runs.
- Turning it on schedules every manuscript chapter for the next after hours, because a search of half a book misleads. Chapters that are already indexed cost nothing.
- Turning it off stops the indexing. What is indexed stays searchable until it is edited.

`model_usage` records the calls under `passage-index`, and the embeddings under `passage-embedding`.

## Searching

`find_passages` takes `document_id`, `offset` and `description`, the passage in the caller's own words, up to 500 characters.

1. A book with nothing indexed is refused, before anything is paid for.
2. The description is embedded as it is written. Having a model rewrite it first finds nothing more.
3. Neo4j compares it with every embedding of the document, for the token's account only. There is no vector index: one covers every account's books, so other people's passages could crowd out the writer's own.
4. A passage scores the best of its own embedding, its details and its paragraphs. A paragraph with no current passage is scored by itself.
5. The ten best are answered, best first, with their text.

`find_related_passages` takes `document_id`, `chapter_id` and `paragraph_id`, and answers the ten passages in other chapters nearest to the one that covers the paragraph. It compares the passages' own embeddings, and makes no call to OpenAI.

- It compares passages and not paragraphs, because a short paragraph such as "She shook her head." says nothing about its subject, and matches every other one like it.
- The paragraph's passage serves as the starting point even when it is stale, because its old meaning is nearly right, and the writer asks most about the text being edited. The answers are never stale passages, as in any search.
- A paragraph that no passage covers, such as a new one, uses the nearest covered paragraph before it, or else the nearest after it.
- A chapter with no passage at all is a tool error that says so. Empty `items` mean that no other chapter has a passage.
- There is no lowest score. In one book, good matches on one subject score below poor matches on another. Shared characters alone can bring two passages close, so the tool's description tells the assistant to read each one and leave out those with no subject in common.

The editor lists the same passages beside the text (`frontend/src/renderer/layout/README_right_panel.md` §7), with one paragraph for each: the one whose embedding is nearest to the starting passage's own, because the first paragraph of a passage is often not about its subject.

An item of either tool:

```json
{
  "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
  "paragraphs": [{"id": "p31", "index": 30, "text": "Oke returned and sat down."}]
}
```

- They have the shared answer shape of `infrastructure/mcp/README_tools.md`, except that items come best first and `total` is never over ten. Each `offset` embeds the description again.
- A book with nothing indexed is a tool error that names the setting, because empty `items` would say that the book has no such passage.
- When OpenAI cannot embed the description, the call is a tool error. There is no fallback, because the chat itself needs OpenAI.

`find_passages` is the one tool that starts a paid call. The call is small and of fixed size, sends OpenAI only what the chat has already sent it, changes nothing, and is bounded by `MAX_TOOL_CALLS`.
