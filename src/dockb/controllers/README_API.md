# API Design: Frontend ↔ Backend

## Executive Summary

This note is the agreement between DockB's editor and its server: what the editor may ask for,
what the server answers, and what it refuses. Chapters, paragraphs and sentences travel as
ProseMirror JSON trees and documents as plain attributes; the words' tokens never leave the
server. Every manuscript request is limited to the signed-in account, and another account's
document answers as if it did not exist, so an id cannot reveal that someone else's work is there.

It describes creating, reading, changing, reordering, renumbering and deleting documents and
chapters, a chapter's point of view, word counts, mentions and the speakers of quotes, how each character speaks, paragraphs related by meaning, history, and
notifications. It also covers signing in, two-factor authentication, password recovery,
proofreading (spelling, grammar, style, and a warning for a quote opened inside another), glossaries,
AI chat and its daily limit for each account, finding and ignoring breaks of the narrative perspective, import, exporting a manuscript with a template, the editor shell and what its pages may load, and the error codes. Read it before changing either side of the
connection between editor and server.

## Core Principle

**Semantic events, not text diffs.** The FE tells the BE *what* changed relative to the hierarchy, as opposed to what character offset it occurred at.
Mapping between character positions and model elements is maintained by ProseMirror's tree resolution on both sides — no fragile position-mapping code
in either frontend or backend.

Tokens are **server-only** — computed by `SentenceTokenizer`/spaCy, stored in Neo4j, and never transmitted over the wire.

---

## Ownership

**Every manuscript route is scoped to the signed-in account.** The account is the
session's user id, taken from the session and never from the request body, the URL, or
a header the editor sets. The session carries the username, because that is the identity
the sessions, cookies and app state key on; a manuscript route resolves it to the
account id through the auth service before any owner-scoped call, because the graph and
the document tree are keyed by the account id and a username is mutable provider data.
`POST /api/import` is the one route where a *name* also
travels with the request: the body's `user_name` and the part paths stay unchanged, but
the document it creates is stamped with the account id.

A resource belonging to another account is **absent, not forbidden**. Reading one gives
the same answer as reading an id that never existed, so an id cannot be used to learn
whether someone else's document is real:

| Request | Another account's resource |
|---|---|
| list | `200` with `[]` |
| read | `404` with that resource's own `*_not_found` code |
| update | `404`, nothing written |
| delete | `404`, nothing written |
| restore a snapshot | `404` |
| create inside another account's parent | `404` with the **parent's** `*_not_found` code |

So the editor needs no 403 handling: a resource it may not touch is a resource it does
not have, and re-authenticating as another account changes only what that account's ids
can reach.

A document with **no owner** — one imported before accounts existed — is visible to
nobody. It is not claimed by whoever opens it; an administrator assigns it with
`dockb users assign`.

---

## Wire Format

### ProseMirror JSON (Chapter, Paragraph, Sentence)

Every node in ProseMirror's JSON format has exactly this shape:
```json
{
  "type": "...",
  "attrs": { ... },
  "content": [ ... ]
}
```

Chapter, Paragraph, and Sentence are transmitted as ProseMirror JSON trees.
Individual GET requests return the **full tree** from the requested node downward.

Chapter GET-by-id responses are **not paginated**. The FE needs the entire
chapter tree in memory to use ProseMirror's `resolve(pos)` for position-to-node
mapping — partial responses would break that contract and add complexity for no
benefit. Very large chapters (e.g. >100k sentences) will eventually hit gateway
limits and fail; this is an accepted design limitation.

To mitigate this, all API responses support **gzip compression** (the client
sends `Accept-Encoding: gzip` and the server compresses the response body
automatically). This substantially reduces transfer size and delays the point
at which gateway limits are reached, but does not remove the ceiling entirely.

E.g. `GET /api/chapters/{id}`:
```json
{
  "type": "chapter",
  "attrs": { "id": "ch-uuid", "title": "Introduction" },
  "content": [
    {
      "type": "paragraph",
      "attrs": { "id": "p-uuid", "layout": { "kind": "normal", "variant": "" } },
      "content": [
        {
          "type": "sentence",
          "attrs": { "id": "s-uuid" },
          "content": [
            {
              "type": "text",
              "text": "Hello ",
              "marks": [
                { "type": "format", "attrs": { "style": "italic", "weight": "", "family": "", "size": "" } }
              ]
            },
            { "type": "text", "text": "world." }
          ]
        }
      ]
    }
  ]
}
```

A paragraph carries its structured layout in `attrs.layout` (`kind` is `normal`
or `quoted`; a quote also names a `variant` of `reading` or `writing`). Text
nodes carry inline formatting as a single `format` mark whose attrs are
`style`, `weight`, `family`, and `size`; unset attributes are empty, and an
unformatted text node omits `marks` entirely. The server folds the marks onto
whole tokens; the client sends a mark on a text node it wants formatted that
way.

`GET /api/paragraphs/{id}` returns a paragraph node with its full sentence tree.
`GET /api/sentences/{id}` returns a sentence node with its text content.

### Document (plain JSON)

A Document is **not** a ProseMirror node. It is a plain JSON object with `attrs`
and a flat list of chapter summaries (attrs only, no child content):

`GET /api/documents/{id}`:
```json
{
  "attrs": {
    "id": "doc-uuid",
    "title": "Forgiveness",
    "author": "Wes Almond",
    "narrative_perspective": "third_person_limited",
    "nightly_attribution": false,
    "nightly_pov_analysis": false,
    "nightly_passage_index": false,
    "nightly_voice_analysis": false,
    "pov_suggestions": false
  },
  "chapter_summaries": [
    { "id": "ch-uuid-1", "title": "Chapter 1", "act": "", "category": "Chapter" }
  ]
}
```

`narrative_perspective` is the stored perspective code, or `""` when none is set.
`nightly_attribution` says whether a model finds the characters and speakers of saved chapters after hours,
`nightly_pov_analysis` whether saved chapters have their point of view analysed then,
`nightly_passage_index` whether the book is indexed then for search by meaning,
`nightly_voice_analysis` whether the new and changed dialogue of analysed characters is scored then, and
`pov_suggestions` whether the analysis may suggest fixes. The list endpoint's summaries carry the same fields.

The FE loads a chapter via `GET /api/chapters/{id}` to get its full tree.

### Schema

```
document: { attrs: { id: string, title: string, author: string, narrative_perspective: string, nightly_attribution: boolean, nightly_pov_analysis: boolean, nightly_passage_index: boolean, nightly_voice_analysis: boolean, pov_suggestions: boolean, dialogue_quotes: "double" | "single", header_name: string }, chapter_summaries: chapter_summary* }
document_summary: { id: string, title: string, author: string, narrative_perspective: string, nightly_attribution: boolean, nightly_pov_analysis: boolean, nightly_passage_index: boolean, nightly_voice_analysis: boolean, pov_suggestions: boolean, dialogue_quotes: "double" | "single", header_name: string }
chapter_summary: { id: string, title: string, act: string, category: "Chapter" | "Character" }
chapter:   { content: "paragraph+", attrs: { id: string, title: string, act: string, category: "Chapter" | "Character" } }
paragraph: { content: "sentence+",  attrs: { id: string } }
sentence:  { content: "text*",      attrs: { id: string } }
text:      { inline: true,          attrs: {} }
```

`category` is either `"Chapter"` (the manuscript) or `"Character"` (supporting
material that is never published — see the publishing note in
[`services/README.md`](../services/README.md#export)). It defaults to `"Chapter"` for chapters created through
the API or loaded from pre-`category` data.

Note: attrs in this codebase at the point of typing up this spec file are simple. Obviously
there will be more than title, author, and other content, such as a premise, an elevator pitch, etc.
Chapter, Sentence, and Text will also have formatting attributes. The text object does not even have attrs yet,
but in future it most likely will.

The API is therefore incomplete, and will be added to later. It should not be implemented with hard
limitations and short-sighted assumptions which would make it difficult to extend later on.

### Text offsets

Every offset into a paragraph's text, in a request or a reply, counts as JavaScript does: a character
outside the Basic Multilingual Plane, such as an emoji, is two. The server counts it as one, so the
routes convert offsets with `editor_offsets.py`.

### ID Convention

All node IDs are UUIDs (v4) generated by the creator. Since UUIDs are globally unique, the FE or BE
can generate IDs for new nodes without conflict. No temporary-ID mapping is needed.

Note that in the examples in this document, more man-readable ID strings are used to make it easier to illustrate,
but in reality, all IDs will be UUIDs.

---

## Authentication

Every endpoint below the root is authenticated, except the ones needed to obtain a
session. The gate is `get_current_user`
(`src/dockb/controllers/auth.py`), applied as a router-level dependency in
`src/dockb/app_factory.py` to the documents, chapters, paragraphs, sentences,
history, notifications, imports, AI and proofreading routers. `app_state` carries
the same gate on its own routes because each needs the resolved username.

| Endpoint | Auth |
| --- | --- |
| `GET /api/auth/config` | none — the editor reads it to decide whether to show a login gate |
| `POST /api/auth/login/password` | none — this is how a password session or 2FA challenge is obtained |
| `POST /api/auth/2fa/verify` | none — exchanges a password-login challenge for a session |
| `POST /api/auth/password-reset/request` | none — accepts a reset request and sends mail in the background |
| `POST /api/auth/password-reset/confirm` | none — the reset token is the credential |
| `GET /api/auth/login` | none — this is how an OAuth session is started |
| `GET /callback` | none — the provider redirects here with the code |
| `GET /api/auth/me` | session |
| `POST /api/auth/change-password` | session |
| `POST /api/auth/2fa/enroll` | session |
| `POST /api/auth/2fa/confirm` | session |
| `POST /api/auth/2fa/resend` | session |
| `POST /api/auth/2fa/disable` | session |
| `POST /api/auth/refresh` | session |
| `POST /api/auth/logout` | session |
| everything else under `/api` | session |

A request with no valid session cookie gets `401` with `{"detail": "not_authenticated"}`.
The check runs before the handler, so an unauthenticated caller cannot tell a
valid route from an invalid one, and cannot reach a service.

**The password flow.** `POST /api/auth/login/password` takes a username and password and verifies
the hash off the event loop. It answers `401` with `invalid_username_or_password` for a wrong
password, an unknown username and a blocked or deleted account alike, so the route is not an
account-status oracle, and `429` while the throttle is in force. On success it either starts the
session and sets the cookie, or — for an account with a second factor — returns
`{"two_factor_required": true, "challenge": "...", "method": "totp" | "email",
"two_factor_enabled": true, "two_factor_method": "..."}` without setting a session cookie. The
challenge is valid for five minutes. A direct session response and `GET /api/auth/me` carry the
profile, `password_change_required`, `two_factor_enabled`, `two_factor_method`, and `is_admin`.

`POST /api/auth/2fa/verify` takes `{ "challenge": "...", "code": "..." }`. A valid code sets the
same session cookie and returns the same session payload; a wrong, expired, or reused challenge or
code answers `400` with `invalid_two_factor_code`. The fifth wrong code ends the challenge and
answers `400` with `too_many_wrong_codes`, after which the caller must sign in with the password
again; a six-digit code has only a million values, so without the limit it could be guessed. One
address may check at most 60 codes a minute across every account, on this route and on
`/api/auth/2fa/disable`; past that, and after repeated wrong codes on the disable route, the answer is
`429` with `too_many_attempts` and a `Retry-After` header. `POST /api/auth/change-password` proves the
current password, stamps `credentials_changed_at` — which ends every session that predates it,
including the one that asked — and answers `{"signed_out": true}`, so the editor presents the gate
again rather than signing in with a password it would have to hold in memory. `POST /api/auth/logout`
ends the sign-in the caller's cookie carries; the user's other devices stay signed in.

Every session response — a sign-in, `POST /api/auth/2fa/verify` and `GET /api/auth/me` — carries
`session_expires_in`, the seconds before the cookie expires, or before the sign-in's 30-day limit if that is sooner. `POST /api/auth/refresh` swaps the
cookie for a fresh one for the same sign-in and answers `{"session_expires_in": ...}`; the editor
calls it when the writer is active in the cookie's last five minutes.

**There is no local mode.** Every request needs a session cookie, whatever the
deployment looks like. Having no OAuth provider configured is a password-only
deployment, not a way past the gate. `GET /api/auth/config` reports
`{"login_required": true, "providers": [...]}` — the first is constant, because no
configuration makes it false — so the editor always shows its sign-in gate and
always offers a username and password form.

**A pending password change** is refused separately: `403` with
`{"detail": "password_change_required"}` on every gated route, so a session minted on
a temporary password cannot reach the manuscript. `/api/auth/me`,
`/api/auth/change-password` and `/api/auth/logout` stay open so the user can get out
of it.

**Administrators.** The routes under `/api/admin` are registered with `get_current_admin`, which answers `403` with
`{"detail": "admin_required"}` to a signed-in account without the admin role. The role is read on every
request, and only `dockb users grant-admin` and `revoke-admin` change it. `is_admin` in the session responses
is for the editor's display. The role gives no access to another account's manuscripts, because those routes
are scoped by `get_owner`.

**Password recovery.** `POST /api/auth/password-reset/request` takes `{ "email": "..." }` and
answers `202` with `{"status": "accepted"}` when email delivery is configured. The link is sent
after the response, so a known and an unknown address take comparable time; delivery failures are
logged server-side. Without SMTP configuration the route answers `503` with
`{"detail": "email_unavailable"}`. The email carries an absolute link built from
`DOCKB_PUBLIC_URL` to `/editor/?reset-password=<token>`. `POST /api/auth/password-reset/confirm`
takes `{ "token": "...", "new_password": "..." }`, answers `{"status": "ok"}` on success, and
answers `400` with `invalid_reset_token` for a missing, spent, or expired token or with the password
policy message for an invalid replacement. One address may try 10 resets a minute; past that the answer is
`429` with `too_many_attempts` and a `Retry-After` header. A successful reset ends every session and clears pending
enrollments, email OTPs, and challenges, but keeps the account's 2FA method and secret, so the next
sign-in still asks for the second factor.

**Two-factor enrollment.** An authenticated account with no second factor may enroll in exactly one
method: `totp` or `email`. `POST /api/auth/2fa/enroll` takes `{ "method": "totp" | "email" }` and
answers with `{ "method", "secret", "provisioning_uri" }`; for email both optional fields are
`null`, while TOTP returns a secret and an `otpauth://` URI suitable for an authenticator app and a
QR code. A pending enrollment lasts five minutes. Email enrollment sends a six-digit code that also
expires after five minutes; `POST /api/auth/2fa/resend` sends a fresh one and replaces the old.
`POST /api/auth/2fa/confirm` takes `{ "method": "...", "code": "..." }` and answers
`{"status": "ok"}` only when the code checks out, otherwise `400` with
`invalid_two_factor_code`. Enrollment routes answer `503` with `email_unavailable` or
`email_delivery_failed` when email is required but cannot be sent. Every request that emails an
address — a reset request, email enrollment, a resend, and an email-2FA sign-in — counts against that
address (at most one a minute and five an hour) and against the caller's address (at most 20 an
hour), so the server cannot be used to flood an inbox. The count is by the address asked for, whether
or not an account holds it. Past a limit the answer is `429` with `too_many_requests` and a
`Retry-After` header; an email-2FA sign-in over the limit answers `429` with `too_many_attempts`.
An account that already has a
method gets `409` with `two_factor_already_enabled` from both enrollment routes, because enrolling
would overwrite the method in force; it must remove that one with a current code first. The editor offers enrollment
after interactive logins and lets the writer skip it; no manuscript route depends on it.

**Removing two-factor.** `POST /api/auth/2fa/disable` takes `{ "code": "..." }`, a current code
for the account's method (for email two-factor, one sent by `POST /api/auth/2fa/resend`). A
session alone is not enough, so a stolen session cannot strip the second factor. A valid code
answers `{"status": "ok"}` and clears the method, the secret, pending enrollments, email codes and
challenges; any other code, or an account with no method, answers `400` with
`invalid_two_factor_code`. The session stays signed in, because the code has already proved the
account holder made the request.

The session cookie is scoped to `path="/api"`, so it is sent to these endpoints
and withheld from everything else the host serves — including `/editor` and `/callback`. See
`../infrastructure/session/README.md`.

A `SameSite=Strict` cookie is withheld from a **cross-site** request, and the editor is
same-origin with the API because the backend serves the renderer itself at `/editor/` (see § The
editor shell). A same-origin request also carries the cookie without asking for credentials, so
no `credentials: "include"` is needed anywhere in the renderer.

---

## REST Endpoints

A "summary" response (returned by list endpoints) lists the attrs of model objects, not their content.
Individual GET-by-id endpoints return the full ProseMirror tree from the requested node downward.

## REST responses

**GET** responses return the requested data directly (no envelope).

**POST** / **PUT** / **DELETE** responses are wrapped in a status envelope:

```
response:  { status: status, notifications?: notification+ }
status:    { code: string, message: string }
notification: { type: string, ... }
```

See **Async Notifications** for notification payload definitions.

A non-error response will have code `"ok"` and message `"success"` and a 2xx HTTP status code.

### Document CRUD

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/documents` | List summaries |
| `POST` | `/api/documents` | Create document from the supplied data (See **POST Document Data**) |
| `GET` | `/api/documents/narrative-perspectives` | List the fixed narrative-perspective choices (See **Narrative Perspectives**) |
| `GET` | `/api/documents/{id}` | Returns the document attrs and chapter summaries (plain JSON — see **Wire Format**) |
| `GET` | `/api/documents/{id}/attrs` | Returns just the document attrs — no chapter summaries and no hierarchy/file-tree load (see **GET Document Attrs**) |
| `GET` | `/api/documents/{id}/info` | Return statistics about the document, currently its word count (see **GET Document Info**) |
| `GET` | `/api/documents/{id}/word-frequency` | The names, words and phrases the document uses most, the words it repeats close together, and how many paragraphs each character is in (see **GET Word Frequency**) |
| `PUT` | `/api/documents/{id}` | Replace the document attributes (title, author, narrative perspective — see **PUT Document Data**). Chapters and their content are not affected |
| `DELETE` | `/api/documents/{id}` | Delete doc + all children |
| `GET` | `/api/documents/{id}/mentions` | Return the paragraph → mentioned-character-chapter map from the cached MENTIONS verdicts |
| `GET` | `/api/documents/{id}/related-paragraphs` | The paragraphs of other chapters about the same thing (see **GET Related Paragraphs**) |
| `POST` | `/api/documents/{id}/voice-analysis` | Start analysing how one character, or every character, speaks (see **Voices**) |
| `GET` | `/api/documents/{id}/voice-analysis` | How far that analysis has got |
| `GET` | `/api/documents/{id}/voices?character_id=…` | How each analysed character speaks, and the lines where that wavers |
| `GET` | `/api/documents/{id}/characters/match?name=…` | Name the character a typed name matches, without changing anything (see **GET Character Match**) |

The mention map answers `{ "mentions": { "<paragraph_id>": ["<character_id>", …] } }` —
only paragraphs with a valid (state 3) verdict appear, and only their mentioned
characters. It is the cached verdicts the mention pipeline writes, so an unsaved
paragraph is absent until a save re-evaluates it.

#### GET Related Paragraphs

`GET /api/documents/{id}/related-paragraphs?chapter_id=…&paragraph_id=…` answers the paragraphs of other chapters that
deal with the same thing as the one named (`services/README_passage_search.md`). It calls no model.

```
{
  "indexed": true,
  "passage_paragraph_ids": ["p30", "p31"],
  "related": [{ "chapter_id": "c7", "chapter_title": "Opening 7", "paragraph_id": "p90", "quote": "Oke sat down." }]
}
```

`related` holds ten at most, nearest first, one for each passage. `quote` is the paragraph's first sentence, or its first
ten words and `…`. Every paragraph in `passage_paragraph_ids` has the same answer. `indexed` is false for a book without
an index, and for one that does not exist or belongs to another account. A paragraph that no passage stands for answers
an empty `related`.

#### Voices

`services/README_voice.md` specifies what these routes answer. Only the `POST` calls a model.

`POST /api/documents/{id}/voice-analysis` takes `{ "character_id": "k1" }`, or `null` for every character, and answers
202 as soon as the analysis has started. It answers 404 for a document or character the caller does not own, 409
`voice_analysis_running` while the account has another one running, and 503 `ai_key_missing` without a model key.

`GET /api/documents/{id}/voice-analysis` answers `{ "state": "running", "done": 240, "total": 1200 }`, counted in lines.
`state` is `running`, `finished`, `failed`, or `none` when the server knows of no analysis of the document.

`GET /api/documents/{id}/voices` answers one entry for each analysed character, or for the one that `character_id` names.
A character who was never analysed has no entry.

```
{
  "voices": [{
    "character_id": "k1", "title": "Mara", "description": "Compared with the other main characters, Mara is …",
    "analysed_at": "2026-12-31T09:30:00+00:00", "unscored_lines": 3,
    "wavering": [{ "utterance_id": "p9:0a1b2c3d4e5f:1", "chapter_id": "c1", "paragraph_id": "p9", "text": "Ta, mate.",
                   "note": "More slangy than Mara almost ever is." }]
  }]
}
```

#### GET Utterance

`GET /api/utterances/{utterance_id}` answers the record of one quote for the editor's speaker
dialog: its `paragraph_id`, `ordinal`, `text` and `text_hash`, the chosen `speaker`, any
`superseded_manual` correction, the `other_verdicts`, and `disputed` with its `dispute_reason`.
The shape and its rules are specified in `../services/README_utterances.md`. An utterance the
caller does not own, or one that no longer exists, answers 404 `utterance_not_found`. Nothing is
written; a correction reaches the graph through the chapter file's `data-speakers` on save.

`GET /api/utterances?paragraph_id=…` answers `{ "utterances": [record, …] }`, the same records for
every quote that starts in the paragraph, in reading order. A paragraph the caller does not own, or
one with no quotes, answers an empty list.

#### GET Character Match

`GET /api/documents/{id}/characters/match?name=…` answers `{ "character": { "id", "title" } }`
for the Character chapter the name matches, or `{ "character": null }`. It matches exactly as
`POST /api/chapters/{id}/pov` does (nickname, first name, surname, full name;
ignoring case and accents, hyphens as spaces) but never suggests a near name, because the chapter list
filter treats anything other than a match as no filter. A blank name, or a document the caller's
account does not own, answers `null`. The route lives in the documents router and is served by
the chapter service, which owns character lookup.

#### GET Document Attrs

`GET /api/documents/{id}/attrs` returns just the document's attributes, and is the cheap
read the settings dialog uses. It reads only the `Document` node — no chapters,
paragraphs, sentences or tokens are loaded, and no file tree is materialized or written —
so it is much faster than `GET /api/documents/{id}`. It answers `404` when the caller's
account owns no document with `{id}`, exactly as the full read does.

``` json
{
  "id": "d-uuid-1",
  "title": "Faith",
  "author": "Sha'ul ha-Tarsi",
  "narrative_perspective": "first_person"
}
```

#### GET Word Frequency

`{names: [{name, count, character_id, forms: [{text, count}]}], phrases: [[{text, count}]],
close_repeats: [{text, count}], characters: [{character_id, title, paragraphs, mentioned, speaks}]}`, where `characters` has a row for
every character chapter, counting the manuscript paragraphs it is in, `phrases` holds five lists, of one to five words, `close_repeats` counts the uses of a
word that have another within three paragraphs, and `character_id` is null for a name that belongs
to no character. Every list is ordered, most frequent first. The report is counted from the saved
text on each request, by the rules in [README_word_frequency.md](../services/README_word_frequency.md).
A document the account does not own answers 404.

#### GET Document Info

`GET /api/documents/{id}/info` returns statistics about the document. It begins with
the word count and will grow more statistics as they are needed:

``` json
{
  "word_count": 4213
}
```

The word count is a straight graph aggregate — a count of the document's `Token` nodes
whose `type` is `word` — so no chapters, paragraphs or sentences are hydrated and no
file tree is touched. It answers `404` when the caller's account owns no document with
`{id}`, exactly as the full read does.

#### POST Document Data

Note that the POST document endpoint does not allow you to supply the paragraphs of the document,
it creates an empty document with the supplied attributes.
The body of a POST method to the /api/document endpoint will conform to the following schema:

```
document: { attrs: { id: string, title: string, author: string, narrative_perspective?: string, nightly_attribution?: boolean, nightly_pov_analysis?: boolean, nightly_passage_index?: boolean, nightly_voice_analysis?: boolean, pov_suggestions?: boolean, dialogue_quotes?: "double" | "single", header_name?: string } }
```
`narrative_perspective` defaults to `""` (none). Any other value must be one of the codes from
`GET /api/documents/narrative-perspectives`; an unknown code is rejected with `422`.
`dialogue_quotes`, the kind of quote mark the document puts its dialogue in, defaults to the
one the account chose for new documents (`dialogue_quotes` in `/api/app/state`), or `"double"`.
`header_name` is the name an exported file's running header shows; `""`, the default, stands for the
last word of `author`.
Note also that the POST data for a document does not have a relations field, because a document does
not have a parent or peers. It is a stand-alone entity. However, the database can have many documents in it.

E.g. (no ordering with documents):
``` json
{
  "attrs": {
    "id": "d-uuid-1",
    "title": "Faith",
    "author": "Sha'ul ha-Tarsi",
    "narrative_perspective": "first_person"
  }
}
```

Note that the ID is passed in from the FE, not generated in the BE.

#### PUT Document Data

The body of a PUT method to the /api/document endpoint will conform to the following schema:

```
document: { attrs: { id?: string, title: string, author: string, narrative_perspective?: string, nightly_attribution?: boolean, nightly_pov_analysis?: boolean, nightly_passage_index?: boolean, nightly_voice_analysis?: boolean, pov_suggestions?: boolean, dialogue_quotes?: "double" | "single", header_name?: string } }
```
When using PUT, the ID is supplied in the URL, so is optional in the body of the PUT,
but must be exactly the same if included. PUT replaces the document attributes: omitting
`narrative_perspective`, or sending `""`, clears the stored perspective, and omitting
`nightly_attribution`, `nightly_pov_analysis`, `nightly_passage_index`, `nightly_voice_analysis` or `pov_suggestions` turns it off. Omitting `dialogue_quotes` or
`header_name` keeps the document's own. Turning `nightly_passage_index` on schedules every manuscript
chapter to be indexed after hours.

E.g.
``` json
{
  "attrs": {
    "title": "Love",
    "author": "Yōḥānān ha-Shaliaḥ",
    "narrative_perspective": "epistolary"
  }
}
```

#### Narrative Perspectives

`GET /api/documents/narrative-perspectives` returns the fixed choices in display order. The
route is registered before `GET /api/documents/{id}` so the literal path is not read as a
document id.

``` json
{
  "perspectives": [
    { "code": "first_person", "label": "First Person" },
    { "code": "first_person_present", "label": "First Person Present" }
  ]
}
```

`code` is the stable value stored on the document; `label` is what the editor shows. The list
has twenty-one entries, including `third_person_limited`, `third_person_deep_pov`,
`third_person_omniscient`, and `third_person_cinematic`. The editor adds its own **None**
option for `""`.

### Chapter CRUD

Note that the GET list of chapters is filtered by document_id. Each summary carries the
chapter's `act` attribute, so the editor can group chapters under act headers. It also carries
what the chapter list can show and filter on: `pov` (the POV character's title) and `pov_id`,
`word_count`, and `mentions` — the character chapter ids of the chapter's mentions rollup, so a
chapter whose mentions have not been evaluated yet mentions nobody; and `spoken` — the ids of the
characters chosen as the speaker of at least one of its quotes (see
[`README_utterances.md`](../services/README_utterances.md)). A character row also carries
`first_name`, `surname` and `nicknames`, so the editor's search can tell that a typed word names
that character; they are empty on a manuscript chapter. A word is a word or number
token, or an untyped token holding a letter (such as `O’Donnell`), except the contraction pieces
spaCy splits off (`n’t`, `’s`, `’ll`).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/chapters?document={id}` | List summaries |
| `GET` | `/api/chapters/word-match?document={id}&words={text}` | `{chapter_ids}` of the manuscript chapters with a paragraph containing *words* (see **Word Match**); blank words → 422 |
| `POST` | `/api/chapters` | Create an empty chapter from the supplied data (See **POST Chapter Data**) |
| `GET` | `/api/chapters/{id}` | Returns the full chapter as a ProseMirror JSON tree (paragraphs → sentences → text) |
| `PUT` | `/api/chapters/{id}` | Replace the attributes of a chapter with the supplied data (See **PUT Chapter Data**) |
| `POST` | `/api/chapters/{id}/reorder` | Move the chapter to follow another chapter (See **POST Reorder Data**) |
| `POST` | `/api/chapters/renumber` | Renumber every act chapter of a document, from a requested start (See **POST Renumber Data**) |
| `POST` | `/api/chapters/{id}/pov` | Set, suggest, or clear the chapter's point-of-view character (See **POST POV Data**) |
| `GET`, `PUT` | `/api/chapters/{id}/character` | Read or replace who a character is (See **Character Attributes**) |
| `POST` | `/api/chapters/{id}/analyse` | Judge the chapter's mentions and speakers afresh (See **POST Analyse**) |
| `DELETE` | `/api/chapters/{id}` | Delete chapter + all children |

`GET /api/chapters/{id}/document` returns the chapter's owned markdown file as
canonical text, materialising it from the graph when it is missing. With the
query flag `?readonly=1` an existing file is returned as-is — no
reconciliation, no re-write through the graph — so a read-only view never
disturbs the file.

#### POST Chapter Data

Note that the POST chapter endpoint does not allow you to supply the paragraphs of the chapter,
it creates an empty chapter with the supplied attributes.
The body of a POST method to the /api/chapter endpoint will conform to the following schema:

```
chapter: { attrs: { id: string, title: string, category?: "Chapter" | "Character",
                    first_name?: string, surname?: string, age?: int >= 0, location?: string, gender?: "male" | "female" },
           relations: { document_id: string, after_chapter_id?: string } }
```

The server owns the new chapter's act: it takes the act of the chapter it follows, or, when
placed first, of the chapter it precedes, so a chapter added inside an act stays in that act.
A neighbour of the other category lends no act. The character fields are kept on the chapter
(they drive POV and speaker matching at once) and written to its front matter.

E.g.
``` json
{
  "attrs": { "id": "c-uuid-1", "title": "Chapter 1" },
  "relations": {
    "document_id": "d1"
  }
}
```
Or, to add after an existing chapter:
``` json
{
  "attrs": { "id": "c-uuid-2", "title": "Chapter 2" },
  "relations": {
    "document_id": "d1",
	"after_chapter_id": "c-uuid-1"
  }
}
```

#### Word Match

The chapter list's Word filter. Typed words that begin with a letter or digit must start a word of
the paragraph's text (the character before is not a letter or digit); typed words that begin with
punctuation, such as `-known` or `'s`, may start inside one. Each typed word may run on into a
longer word, whichever word of the phrase it is; the typed words must follow one another in order,
separated in the text by any run of whitespace, however many spaces were typed between them. Case
is ignored, for accented letters too, and regex characters are literal. Because saving a chapter turns typed punctuation into
its typographic form, a typed apostrophe (`'`, `’` or `‘`) finds any of the three, a typed double quote (`"`, `“` or `”`) finds any of those three, and a typed
ellipsis (`...` or `…`) finds either form; spaces next to it count for nothing, whether typed or in
the text, and the word before it may run on. A paragraph's
text joins its sentences with a newline, so a phrase may cross sentences but not paragraphs.
Character chapters are not searched; another account's document matches nothing.

#### PUT Chapter Data

The body of a PUT method to the /api/chapter endpoint will conform to the following schema:

```
chapter: { attrs: { id?: string, title: string, act?: string, category?: "Chapter" | "Character" } }
```

E.g.
``` json
{
  "attrs": { "title": "Chapter 3" }
}
```

#### POST Reorder Data

The body of a POST to `/api/chapters/{id}/reorder` names the chapter the moved chapter goes
**after**; `after_chapter_id: null` moves it first. An `after_chapter_id` that is not a chapter
of the same document is rejected (404). Moving a chapter after itself is a no-op. A move that
would land outside the mover's category — including moving first ahead of the other category —
is rejected (409). Moving to the front of the mover's own block (after the other category's
last chapter, when the next sibling is the same category) is allowed and does not adopt that
chapter's act.

The moved chapter **adopts its predecessor's act** when that predecessor is the same category —
the act of the chapter it is placed after, or, when moved first, the act of the chapter it is
placed before (the document's old first chapter). The adoption overwrites the moved chapter's
act server-side, even to empty.

``` json
{
  "after_chapter_id": "c-uuid-1"
}
```

#### POST Renumber Data

The body of a POST to `/api/chapters/renumber` names the document and the number the first
chapter takes:

``` json
{ "document_id": "d-uuid-1", "start": 1 }
```

`start` defaults to 1; `0` counts from zero; anything else is rejected (422). Every act chapter
(`category` `Chapter`) is numbered from that start in the document's current display order —
the number replaced in place in its title, any letter suffix dropped, a title with no number
gaining one at the end. `Character` chapters are untouched but count for the duplicate-title
check, which is case-insensitive and rejects the whole renumber (409) before anything is
written. The response carries `renames`: `{id, old_title, new_title}` per changed chapter.

#### POST Analyse

A POST to `/api/chapters/{id}/analyse` has no body. It judges every paragraph of a manuscript chapter
afresh (`services/README_mentions.md` §4) and answers `{ "complete": true }` once the chapter's file
is rewritten, which can take minutes. `complete` is false when the model did not judge every
paragraph; the server tries those again in the account's next after-hours run, whatever the document's `nightly_attribution`. A character chapter answers 409, and a
server without `OPENAI_API_KEY` answers 503 before any verdict is deleted. After 10 minutes it answers
504, and the analysis carries on in the background.

#### Character Attributes

`GET /api/chapters/{id}/character` answers, and `PUT` takes, the whole set; a field left out of a
`PUT` is cleared:

``` json
{ "first_name": "Jael", "middle_names": [], "surname": "Adams", "nicknames": ["Jay"],
  "age": 29, "location": "Brisbane", "gender": "female" }
```

A `PUT` is saved as an edit of the file's front matter: the text, the title and every other
front matter key stay, and a changed name or gender evaluates mentions as a save does. It answers
`{ "content": … }`, the chapter's canonical text. Both answer `404` for a chapter that is not a
`Character` chapter of the caller's account.

#### POST POV Data

The body of a POST to `/api/chapters/{id}/pov` is the typed character name:

``` json
{ "name": "Kiral" }
```

An empty name clears the POV. A name matching a `Character` chapter of the same document —
each nickname, then the first name, then the surname, then the full first-plus-middle-plus-surname
name, ignoring case and accents ("jon" matches "Jón") with hyphens treated as word separators — is applied: the graph
stores the character chapter's **id**, the file's front matter `pov:` its **title**. The response is
`{ "applied": true, "pov": {"id": "...", "title": "..."}, "warning": null }`.
A name matching nothing but sitting inside some character's name (at least three characters)
is **not** applied: `applied: false` with a `warning` suggesting the character
(`"...perhaps you meant \"Karakas\""` and `"suggestion": "Karakas"`); no near match gives the
warning alone. The editor's own chapter-file saves validate a hand-edited front-matter `pov`
the same way: an invalid title warns (the stored id is kept, the save continues), an absent
one clears, and a pov id whose character chapter was deleted warns on read and is emptied
from the front matter until a save clears it. Both the save and the read of a chapter's
document carry a `warnings` list for this.

### Paragraph CRUD

Note that the GET list of paragraphs is filtered by chapter_id.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/paragraphs?chapter={id}` | List summaries |
| `POST` | `/api/paragraphs` | Create paragraph from the supplied data (See **POST Paragraph Data**) |
| `GET` | `/api/paragraphs/{id}` | Returns the full paragraph as a ProseMirror JSON tree (sentences → text) |
| `PUT` | `/api/paragraphs/{id}` | Full replacement from the supplied data (See **PUT Paragraph Data**) |
| `DELETE` | `/api/paragraphs/{id}` | Delete paragraph + all children |

#### POST Paragraph Data

The body of a POST method to the /api/paragraph endpoint will conform to the following schema:

```
paragraph: { attrs: { id: string, layout?: { kind: "normal"|"quoted", variant: ""|"reading"|"writing" } }, content: "sentence+", relations: { chapter_id: string, after_paragraph_id?: string } }
sentence:  { content: "text*", attrs: { id: string } }
text:      { inline: true, marks?: format+ }
format:    { type: "format", attrs: { style, weight, family, size } }
```

E.g.
``` json
{
  "attrs": { "id": "p-uuid-1", "layout": { "kind": "quoted", "variant": "reading" } },
  "content": [
    {
      "type": "sentence",
      "attrs": { "id": "s-uuid-1" },
      "content": [
        {
          "type": "text",
          "text": "Hello world."
        }
      ]
    }
  ],
  "relations": {
    "chapter_id": "c-uuid-1"
  }
}
```
Or, to add after an existing paragraph:
``` json
{
  "attrs": { "id": "p-uuid-2" },
  "content": [
    {
      "type": "sentence",
      "attrs": { "id": "s-uuid-2" },
      "content": [
        { "type": "text", "text": "Hello Mars." }
      ]
    }
  ],
  "relations": {
    "chapter_id": "c-uuid-1",
	"after_paragraph_id": "p-uuid-1"
  }
}
```

#### PUT Paragraph Data

The body of a PUT method to the /api/paragraph endpoint will conform to the following schema:

```
paragraph: { attrs: { id?: string }, content: "sentence+", relations?: { chapter_id?: string, after_paragraph_id?: string } }
sentence:  { content: "text*", attrs: { id: string } }
text:      { inline: true, marks?: format+ }
```

The id is optional, but if it is included, it must match the id used in the URL.
The `relations` block is optional. If omitted, the paragraph stays in its current
chapter and position. If `chapter_id` is provided, the paragraph is re-parented to that
chapter. If `after_paragraph_id` is also provided, it is inserted after the specified sibling
within the target chapter.

E.g.
``` json
{
  "attrs": {},
  "content": [
    {
      "type": "sentence",
      "attrs": { "id": "s-uuid-1" },
      "content": [
        { "type": "text", "text": "Hello world." }
      ]
    }
  ]
}
```

**Re-parenting and sentence life cycle:** When a sentence ID that was a child of
this paragraph is absent from the PUT body, the sentence is **unlinked** from the
paragraph (its parent is set to `None`) but is **not deleted**. True deletion
only happens via `DELETE /api/sentences/{id}`. This allows the FE to move a
sentence between paragraphs by first calling `PUT /api/sentences/{id}` with a
`relations.paragraph_id` pointing to the target paragraph (see **PUT Sentence
Data**), then PUTting the source paragraph without that sentence — the sentence
is re-parented rather than destroyed.

#### POST or PUT Paragraph data response

The POST or PUT returns immediately after the paragraph is saved. If NLP processing
detects sentence or paragraph splits, the changes are delivered asynchronously via
notifications (see **Async Notifications**).

**Sentence split** — a single sentence in the paragraph body was found to contain
multiple sentences after spaCy processing. Payload shape:

```
notification: { type: "sentence_split", paragraph_id: string, changed_sentences: "sentence+" }
sentence:     { content: "text*", attrs: { id: string } }
text:         { inline: true }
```

E.g.
``` json
{
  "type": "sentence_split",
  "paragraph_id": "p-uuid-1",
  "changed_sentences": [
    {
      "content": [
        { "type": "text", "text": "The quick brown fox jumps over the lazy dog." }
      ],
      "attrs": { "id": "s1" }
    },
    {
      "content": [
        { "type": "text", "text": " " },
        { "type": "text", "text": "Additional text." }
      ],
      "attrs": { "id": "s2" }
    }
  ]
}
```

**Paragraph split** — the combined text across sentences was found to contain
paragraph boundaries. Payload shape:

```
notification: { type: "paragraph_split", chapter_id: string, changed_paragraphs: "paragraph+" }
paragraph:    { content: "sentence+", attrs: { id: string } }
sentence:     { content: "text*", attrs: { id: string } }
text:         { inline: true }
```

Note that it is possible for a paragraph split to also include sentences that were split.

### Sentence CRUD

Note that the GET list of sentences is filtered by paragraph_id.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/sentences?paragraph={id}` | List summaries |
| `POST` | `/api/sentences` | Create sentence from the supplied data (See **POST Sentence Data**) |
| `GET` | `/api/sentences/{id}` | Returns the sentence as a ProseMirror JSON tree (text) |
| `PUT` | `/api/sentences/{id}` | Full replacement from the supplied data (See **PUT Sentence Data**) |
| `DELETE` | `/api/sentences/{id}` | Delete sentence + all children |

#### POST Sentence Data

The body of a POST method to the /api/sentence endpoint will conform to the following schema:

```
sentence:  { attrs: { id: string }, content: "text+", relations: { paragraph_id: string, after_sentence_id?: string } }
text:      { inline: true, marks?: format+ }
format:    { type: "format", attrs: { style, weight, family, size } }
```

E.g.
``` json
{
  "attrs": { "id": "s-uuid-1" },
  "content": [
    {
      "type": "text",
      "text": "First ",
      "marks": [
        { "type": "format", "attrs": { "style": "italic", "weight": "", "family": "", "size": "" } }
      ]
    },
    { "type": "text", "text": "sentence." }
  ],
  "relations": {
    "paragraph_id": "p-uuid-1"
  }
}
```
Or, to add after an existing sentence:
``` json
{
  "attrs": { "id": "s-uuid-2" },
  "content": [
    { "type": "text", "text": "First sentence." }
  ],
  "relations": {
    "paragraph_id": "p-uuid-1",
	"after_sentence_id": "s-uuid-1"
  }
}
```

#### PUT Sentence Data

The body of a PUT method to the /api/sentence endpoint will conform to the following schema:

```
sentence:  { attrs: { id?: string }, content: "text+", relations?: { paragraph_id?: string, after_sentence_id?: string } }
text:      { inline: true, marks?: format+ }
```

The id is optional, but if includede, must match teh id in the URL.

The `relations` block is optional. If omitted, the sentence stays in its current
paragraph and position. If `paragraph_id` is provided, the sentence is re-parented to that
paragraph. If `after_sentence_id` is also provided, it is inserted after the specified sibling
within the target paragraph.

E.g. (update content only):
``` json
{
  "attrs": {},
  "content": [
    { "type": "text", "text": "First sentence." }
  ]
}
```

E.g. (update content and reparent):
``` json
{
  "attrs": {},
  "content": [
    { "type": "text", "text": "First sentence." }
  ],
  "relations": {
    "paragraph_id": "p-uuid-2",
    "after_sentence_id": "s-uuid-3"
  }
}
```

#### POST or PUT Sentence data response

The POST or PUT returns immediately after the sentence is saved. If NLP processing
detects a sentence split, the changes are delivered asynchronously via notifications
(see **Async Notifications**). The payload shape:

```
notification: { type: "sentence_split", paragraph_id: string, changed_sentences: "sentence+" }
sentence:     { content: "text*", attrs: { id: string } }
text:         { inline: true }
```

See the **POST or PUT Paragraph data response** section for an example.

### History API

| Method | Path | Purpose |
|---|---|---|
| `GET`  | `/api/history/{chapter_id}?limit={limit}&offset={offset}` | Get change history list |
| `PATCH` | `/api/history/{chapter_id}` | restore the particular version of the chapter by commit ID |

The snapshot file is rewritten before every chapter edit; see
[`src/dockb/infrastructure/history/README.md`](../infrastructure/history/README.md)
for details.

Both history routes are scoped to the signed-in account like every other manuscript
route: a chapter of another account has no history to list (`200` with `[]`) and cannot
be restored (`404`). Snapshots themselves are keyed by chapter id, not by account, so a
restore re-attaches the rebuilt chapter to whichever document the account's graph says
owns that chapter — the chapter id is not assumed to belong to the document the client
last had open.

Syntax of the response payload of a GET history list request:
```
history: snapshot*
snapshot: { datetime: string, commit_id: string } 
```

Syntax of the payload of a PATCH history commit request will be:
```
commit: {commit_id}
```

The back end will read the snapshot file as it was at that commit, and re-hydrate the neo4j database, and
return the full chapter data as a ProseMirror JSON tree (paragraphs → sentences → text) in exactly the
same format as a 
`GET /api/chapters/{id}` would return it.

#### Paging

The GET history request will support paging using the typical format of limit and offset, e.g.
| Method | Path |
|---|---|
`GET`  | `/api/history/{chapter_id}?limit=20&offset=40`

#### Order of return

The history is returned in reverse chronological order: most recent first.

### Batch typing (FE coalesces rapid keystrokes)

The FE will not send all keystrokes, that would be an excess of I/O. It uses a debounce
timer, coalesces rapid keystrokes, and returns a single POST or PUT.

### Async Notifications

NLP processing (sentence splitting, paragraph splitting) runs asynchronously after a
POST or PUT returns. When processing completes, the results are stored in the session
context and delivered to the FE via two mechanisms:

**Piggy-back.** Any subsequent `POST`/`PUT`/`DELETE` response includes a `notifications`
array if there are pending notifications. Once delivered, notifications are cleared from
the queue and will not be repeated.

**Poll.** The FE can explicitly fetch pending notifications:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/notifications` | Returns all pending notifications and clears the queue |

Returns an empty `notifications` array if the queue has nothing pending (no blocking), e.g.:

```json
{
  "notifications": [
    {
      "type": "sentence_split",
      "paragraph_id": "p-uuid-1",
      "changed_sentences": [...]
    }
  ]
}
```

#### Delivery scenarios

| Scenario | How the FE receives the notification |
|---|---|
| User typing rapidly | Piggy-back on next PUT request |
| User pauses briefly | Poll (`GET /api/notifications`) catches it within the poll interval |
| User closes and reopens chapter | `GET /api/chapters/{id}` returns current tree — no notification needed |
| Long idle | Poll delivers within the poll interval |

#### Notification types

| Type | Payload | Trigger |
|---|---|---|
| `sentence_split` | `{ paragraph_id, changed_sentences }` | spaCy detects multiple sentences in a sentence's text |
| `paragraph_split` | `{ chapter_id, changed_paragraphs }` | spaCy detects paragraph boundaries in combined text (bulk import only) |

Note that a paragraph split can include sentence splits, and a sentence operation could cause a paragraph split.

### Proofreading checks

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/check/languages` | List the language codes and labels the checker supports |
| `PUT` | `/api/check/language` | Store the signed-in writer's chosen proofreading language |
| `POST` | `/api/check` | Check one paragraph and return its spelling, grammar and style diagnostics |

Session-gated like every editor route. Both `GET /api/check/languages` and `POST /api/check` are
interactive-only: they read the request and never write the file, the graph, or a snapshot, so they
are not part of the save path. `PUT /api/check/language` is the one write: it records the writer's
preference per account and answers with the same payload as the `GET`.
`GET /api/check/languages` answers `{ "languages": [{ "code": "en-US", "label": "English (US)"
}, ...], "default": "en-US" }`, or `503` with `proofreading_unavailable` when proofreading is
disabled. `default` is the language the sign-in account last stored with
`PUT /api/check/language`, when it is still supported; otherwise the configured
`DOCKB_PROOFREADING_LANGUAGE`. The editor restores its language from this value on startup.

`PUT /api/check/language` takes `{ "language": "fr" }`, answers the same `{ languages, default }`
payload, and returns `422` for a code the checker does not support. The stored choice is per user,
so it survives a server restart without affecting another account.

The body is:

```json
{
  "text": "the paragraph text",
  "language": "en-US",
  "document_id": "doc-uuid",
  "paragraph_id": "p-uuid",
  "focus": { "start": 12, "end": 47 }
}
```

`language` is one of the codes the service supports. When omitted it falls back to the account's
stored choice, then to `DOCKB_PROOFREADING_LANGUAGE` (default `en-US`) — the same value the
`languages` endpoint reports as `default`. A language in the body always wins over the stored
choice. `focus` is the sentence the writer is editing,
as offsets into `text` (see **Text offsets**); diagnostics overlapping it carry `in_focus`. `document_id` and
`paragraph_id` identify the text so the server can apply that document's glossary, and the
client can discard a reply that arrived after the text moved.

The reply is a bare payload, not the status envelope:

```json
{
  "language": "en-US",
  "diagnostics": [
    {
      "rule_id": "MORFOLOGIK_RULE_EN_US",
      "category": "TYPOS",
      "severity": "warning",
      "message": "Possible spelling mistake found.",
      "start": 4,
      "end": 7,
      "replacements": ["the"],
      "pair": null,
      "in_focus": true
    }
  ]
}
```

Offsets are paragraph-relative (see **Text offsets**), so each view maps them onto the sentence text it displays.
Spelling diagnostics for the document's glossary and character names are filtered server-side.
A quote diagnostic (`EN_QUOTES`, `EN_UNPAIRED_BRACKETS`) whose partner quote sits in the same
paragraph also carries `pair`: `{ "replacement", "partner_start", "partner_end",
"partner_replacement" }`, describing the flagged quote's correction and its partner's, so the
editor can offer a one-click fix of both quotes to matching curly quotes. The partner is found by
a same-paragraph scan, so it is best-effort and absent (`null`) when no partner exists.
A `NESTED_DOUBLE_QUOTE` warning (category `TYPOGRAPHY`, no replacements, `pair` `null`) covers a
double quote that opens inside a quotation that is still open, up to the quote that closes it. When
the document's `dialogue_quotes` is `"single"`, a `NESTED_SINGLE_QUOTE` warning covers a single quote
in the same way instead. It comes from DockB rather than LanguageTool (see `services/README.md`, Proofreading).
Errors: `422` for an empty or oversized paragraph or an unsupported language, `404` when the
document is not owned by the caller, `503` when proofreading is disabled or the engine cannot be
reached, `502` when a check fails.

### Document glossary

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/documents/{document_id}/glossary` | Return the document's stored accepted words |
| `PUT` | `/api/documents/{document_id}/glossary` | Replace the document's stored accepted words |
| `POST` | `/api/documents/{document_id}/glossary` | Add one word (`{ "word": "..." }`), idempotent |
| `DELETE` | `/api/documents/{document_id}/glossary/{word}` | Remove one word (case-insensitive), a no-op when absent |

Session-gated like every editor route, and scoped to the signed-in account: a document the caller
does not own answers `404` just as a missing one does. The body of `PUT` is
`{ "words": ["Karakas", "teh"] }`; blank entries and case-insensitive duplicates are dropped
before the row set is replaced. All four routes answer `{ "words": [...] }`, with `GET` returning the
stored words in case-insensitive order. `POST` and `DELETE` are the single-word editing surface: a
client adds or removes one word at a time instead of reading the list, mutating it, and putting it
back, which two editor windows could otherwise race over. An added word is trimmed and folded in
case-insensitively. Character names are deliberately not part of this list:
they are merged only when `POST /api/check` builds the effective glossary, so a renamed character
does not leave stale words behind. `503` when the glossary service is unwired.

### Exporting a manuscript

What is exported, and what a template holds, is specified in
[`README_export.md`](../../../README_export.md). The request and response bodies are in
`schemas/exports.py`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/export/templates` | The built-in template, then the account's own by name; `?document_id=` also fills `last_used_id` |
| `POST` | `/api/export/templates` | Create a template from `{name, settings}`; the server makes its id |
| `PUT` | `/api/export/templates/{template_id}` | Replace a template's name and settings |
| `DELETE` | `/api/export/templates/{template_id}` | Delete a template (`204`) |
| `GET`, `PUT` | `/api/export/contact` | The account's `{legal_name, address, email, phone}` |
| `POST` | `/api/documents/{document_id}/export/headings` | `{template_id}` → the heading lines of each chapter that can be exported |
| `POST` | `/api/documents/{document_id}/export` | `{template_id, format: "docx", chapter_ids}` → the file |
| `PUT` | `/api/documents/{document_id}/export/last-template` | `{template_id}`, sent once a file has been saved (`204`) |
| `POST` | `/api/documents/{document_id}/export/template-preview` | `{settings, chapter_id}` → a `.docx` file |

- `chapter_ids: null` means the whole document. The field is required, so that a client which
  forgets it does not export everything.
- `chapter_id: null` previews the title page.
- An exported file carries its name in `Content-Disposition`, always as `filename*`.
- A setting left out of `settings` takes its standard value, and an unknown one is refused.

| Code | HTTP status | Meaning |
|---|---|---|
| `document_not_found`, `template_not_found` | 404 | It does not exist or belongs to another account |
| `template_read_only` | 403 | The built-in template cannot be changed or deleted |
| `duplicate_template_name` | 409 | The name is taken, ignoring case |
| `export_refused` | 422 | A chosen chapter is never exported, or there is nothing to export |
| `chapter_unreadable` | 422 | A chapter's file cannot be read; the message starts with its title |
| `export_service_unavailable` | 503 | The server has no account database or no chapter files |

### Word notes

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/word-notes` | Find the words in a chapter's paragraphs that the editor marks for a second look |

Session-gated, and it writes nothing. The body is `{ "paragraphs": ["His approaching the door made her nervous.", ...],
"language": "en-US" }`, and the reply holds each paragraph's notes in the same order:

```json
{ "paragraphs": [[{ "kind": "gerund", "start": 0, "end": 15, "message": "\"His approaching\" turns an action into a thing. ..." }]] }
```

Offsets are paragraph-relative (see **Text offsets**). `message` is the text the editor shows. A language other than English
gets empty lists. Errors: `422` when the paragraphs together exceed 500,000 characters, `503` when no
language model is loaded.

### Token usage

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/admin/usage/filters` | The accounts and purposes a report can be limited to |
| `GET` | `/api/admin/usage` | What accounts used on OpenAI in a period |

For administrators only. [`README_token_usage.md`](../../../README_token_usage.md) §4 gives the parameters and the
reply. A `+` in an instant's offset must be sent as `%2B`, because a query string reads it as a space.

### AI chat

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/ai/chat` | Send the editor's prompt, and the open document's id, to the model; returns the reply |

Session-gated like every editor route. Not a manuscript mutation, so the reply is a bare
payload rather than the status envelope: `{ "reply": "..." }`. The body is
`{ "prompt": "..." }`, sent to the model as-is (the signed-in account is bound
to the call's MCP access, not sent by the client). The
`OPENAI_API_KEY` lives only on the server; the model is `DOCKB_CHAT_MODEL`
(default `gpt-5.4`). Each call logs its token usage with purpose `chat`, in the line
`src/dockb/services/README_mentions.md` §4 describes. When `DOCKB_MCP_PUBLIC_URL` is set and the per-prompt
issuer is wired, the call carries DockB's MCP server as a Responses-API tool
with a per-prompt bearer token in the tool's `authorization` field, minted for
this prompt and scoped to the signed-in account (`README_mcp_auth.md` §2–§4),
and restricted to the tools named in `allowed_tools`;
the token never enters model-visible text. The reply is constrained to the
editor's response syntax (the renderer's `README_response_area.md` specifies the
shape), so a plain answer arrives as a single text item instead of prose, and
every paragraph presented as an answer carries a `highlight` button. The
instructions also tell the model that a tool match only shares the searched
words and names: it calls `find_paragraphs` once (and again only when nothing matched, or when
matches that did not fit in the first answer remain and none so far answers), judges each returned paragraph
solely from its sentences, includes only those that
actually state the answer, describes a related-but-non-answering paragraph as
such, and keeps each `text` item a neutral description of the paragraph that does
not assume the question's premise. For each person it puts in a character
criterion it first calls `get_character` for that person's first name,
middle names, surname, and nicknames, so it knows every way the person is named.
It answers a question about the books or chapters themselves from `list_documents` and `list_chapters`, and one
about who a character is from `get_character`. A question that tells what happens, or what a passage is about, goes to
`find_passages`, and one that asks where else the book deals with the same thing to `find_related_passages`. It judges
their results in the same way. Where a phrase occurs comes from `find_text`, what a
character says from `find_quotes`, who speaks or is mentioned in a chapter from `list_quotes` and `list_mentions`, and
what a whole chapter says from `get_chapter`. It answers these as plain text, with a button only for a paragraph that
the answer points to.
When a name fits several characters, it uses the one that the question means, or asks the writer which one is meant.
For a first-or-earliest-occurrence question
it presents only the earliest paragraph that actually answers — lower chapter
position first, then lower paragraph position within that chapter — rather than
the first tool match, and searches manuscript chapters only. When either the URL or the issuer is missing,
the prompt is sent without MCP, without the syntax constraint, and without the
syntax instruction, so the reply may be prose.
Each account may make `DOCKB_CHAT_CALLS_PER_DAY` chat calls (default 100) in any 24 hours, so that chat
from one account cannot run up the OpenAI bill. A failed call counts, because OpenAI may bill it. The count is in
memory and restarts with the server. Point-of-view analysis has no such limit, because one pass over a novel
makes about 250 calls.
Errors: `422` for an empty prompt or one over 50,000 characters, `429` (`ai_chat_limit`) with `Retry-After`
when the account has no call left, `503` when the service is
unwired or the key is missing, `502` when the model call fails or ends without a
reply. The `502` and `503` never carry the cause, which can describe the server or its OpenAI account; it is in
the server's log. This holds for point-of-view analysis too.

### Point-of-view analysis

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/ai/analyse-pov` | Find where paragraphs break the document's narrative perspective |
| `POST` | `/api/ai/pov-results` | Return what earlier analyses say of a chapter's paragraphs, without the model |
| `PUT` | `/api/ai/ignored-pov-sentences` | Ignore a sentence's point-of-view problems, or stop ignoring them |

Session-gated, and it changes nothing in the manuscript. The body is `{ "chapter_id": "...", "paragraphs": ["He ran. ...", ...],
"preceding": "...", "scene_starts": [0] }`. `paragraphs` is the text as the editor holds it, saved or not. `preceding` is the
paragraph before the first of them; the model reads it for context and reports nothing in it, and it may
be left out. `scene_starts` lists the positions in `paragraphs` of those that come straight after a scene
break, 0 when a break stands between `preceding` and the first; it may be left out. The reply holds each paragraph's problems in the same order:

```json
{ "paragraphs": [[{ "start": 0, "end": 7, "problem": "Head hop", "explanation": "...", "ignored": false, "suggestion": "" }]] }
```

Offsets are paragraph-relative (see **Text offsets**) and cover whole sentences. An empty list means no problem was found.
`suggestion` says how to fix the problem when the document's `pov_suggestions` is on and the model had something
to add, and is empty otherwise.
Errors: `404` for a chapter the account does not own, `409` (`no_narrative_perspective`) when the
document has no perspective set, `422` when there are no paragraphs or the text exceeds 50,000
characters, `503` when no language model is loaded or the key is missing, and `502` when the model call
fails or its answer cannot be read.

`POST /api/ai/pov-results` takes `{ "chapter_id": "...", "paragraphs": [...] }` with every paragraph of the
chapter as the editor holds it, and answers for each one in order:

```json
{ "paragraphs": [{ "analysed": true, "problems": [] }] }
```

`analysed` says whether exactly this text was judged under the document's current perspective and the
chapter's current POV character; it is true for a blank paragraph. An edited paragraph is not analysed
but can still carry the problems of its unedited sentences. With no perspective set, nothing is
analysed. Errors: `404` as above, `422` over 500,000 characters, and `503` when no language model is
loaded.

`PUT /api/ai/ignored-pov-sentences` takes `{ "chapter_id": "...", "sentence": "He ran.", "ignored": true }`
and answers `{ "ignored": true }`. `sentence` is the sentence word for word, and the choice covers it
wherever the chapter holds it. Both routes above go on returning its problems, with `ignored` true.
Errors: `404` as above, `422` for an empty sentence or one over 50,000 characters, and `503` when no
language model is loaded.

### Import

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/import` | Import a document directory sent as a multipart upload |

Brings a whole document into the graph in one request. It runs the same
directory walker as the command line (`python -m dockb.cli.import_document`), so
the on-disk layout and the change-detection rules are identical — the endpoint
only replaces "name a path on the server" with "send the files".

The body is `multipart/form-data`:

| Part | Type | Meaning |
|---|---|---|
| `files` | file, repeatable | One per file in the document. The part's filename is its path, relative to the upload root. |
| `single_newline_paragraphs` | text, optional | Same meaning as the import CLI flag. Default `false`. |

Each filename must name a real file below a single shared document directory, and
that directory name becomes the document's default title. So a valid upload
looks like:

```
Linchpin/document_metadata.yaml
Linchpin/Act I/Opening 1.md
```

A flat upload (`Chapter 1.md` with no document directory) or an upload spanning
two document directories is refused with `422`: both mean the caller did not send
one document directory. So does a set of parts that does not describe a tree — one
part's path being another's directory — and a document the walker cannot read: an
unnumbered act directory, an unnumbered chapter file, two acts or two chapter files
numbering the same, or front matter naming a chapter that is not this document's.
Those are `DocumentFormatError` and `ChapterMismatchError`, and only those named
failures are the caller's document being wrong: anything else escaping the import —
a full disk, a bug of ours — answers 500 rather than being reported as a bad
document.

The server writes the parts to a temporary directory, walks it, and deletes it.
Nothing is written back to the uploaded files, and the caller's own files are
never touched. The document belongs to the session's account. The `user_name` the body
carries is not an owner — it is the new document's `author`, the name a reader of the
manuscript sees — and a username is mutable, so it is never used to decide who may open
the document.

Returns one summary per chapter file in the document, whether or not that file had
changed (`created` and the three counts say which):

```json
{
  "imports": [
    {
      "chapter_id": "c-1",
      "title": "Opening 1",
      "category": "Chapter",
      "created": true,
      "changed": 3,
      "added": 1,
      "deleted": 0
    }
  ]
}
```

The path and size rules are the security boundary of the feature and live in
`src/dockb/uploads.py`. In short, a filename must be a relative POSIX path of real
segments, and the file it resolves to has to stay inside the temporary directory.
An upload is capped at 64 MiB and 2000 files, counted across the whole request
rather than per file. Note the cap bounds what DockB writes; the web server in
front of it is what bounds the size of the request itself.

The editor is the caller, from `File > Import…`. `ApiClient.importDocument` in
`frontend/src/renderer/api/client.ts` builds the `FormData` — one part per file
named `files`, each filename `<directory name>/<file.webkitRelativePath>`, plus
`single_newline_paragraphs` when the user ticks the box. The directory name is a
parameter rather than something the client infers, because `webkitRelativePath`
omits the picked directory's own name and the server needs it as the shared first
segment. The client applies this section's path rule before sending, so the user
gets a plain message rather than a `422`; the server check remains authoritative.

### The editor shell

`GET /editor/` serves the built renderer — the `index.html` from `npm run build` in `frontend/`,
plus its hashed assets under `/editor/assets/`. The desktop shell loads that URL, so the editor
is same-origin with `/api` and the session cookie above reaches it. `README_auth.md` §4 records
why that matters and what it replaced.

The mount is skipped when the build output is absent (`DOCKB_FRONTEND_DIST`, default
`frontend/dist`), so a source checkout without `npm run build` serves the whole API and 404s at
`/editor`. It is **not authenticated** — a client cannot present a session before it has loaded
the shell that would read it — and serves only build output, never user data.

Every file is sent with a `Content-Security-Policy`, so that a script that gets into a page through a manuscript
or an AI reply does not run. Scripts come from DockB only, the page talks to DockB only, and no other site can
put it in a frame. Inline styles and Google Fonts are allowed because the editor uses them. A renderer built with
`VITE_API_BASE` on another origin needs that origin added to `connect-src`.

## Error Responses

An error response is indicated by the status.code not being "ok".

```json
{
  "status": {
    "code": "sentence_not_found",
    "message": "No sentence with id 's-999' exists in document 'd-1'."
  }
}
```
Following is a non-exhaustive illustrative list of error responses and HTTP codes.

| Code | HTTP Status | Meaning |
|---|---|---|
| `document_not_found` | 404 | Document ID does not exist, or belongs to another account |
| `sentence_not_found` | 404 | Sentence ID does not exist in this document, or belongs to another account |
| `paragraph_not_found` | 404 | Paragraph ID does not exist in this document, or belongs to another account |
| `chapter_not_found` | 404 | Chapter ID does not exist in this document, or belongs to another account |
| `invalid_payload` | 422 | JSON body does not match expected schema |
| `processing_error` | 500 | spaCy/hydration/internal failure |
| `conflict` | 409 | Document version mismatch (optimistic locking) |
| `upload_too_large` | 413 | The upload passed the 64 MiB / 2000 file caps |
| `invalid_upload` | 422 | A part's filename is unsafe, the parts are not one document directory, or the walker cannot read the document (`DocumentFormatError` / `ChapterMismatchError`) |

