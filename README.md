# DockB

## Executive Summary

DockB is a writing tool that stores each book as a knowledge graph
(Document → Chapter → Paragraph → Sentence → Token) in Neo4j, with a FastAPI
backend and spaCy for language analysis. Writers get structure a plain text
editor cannot: sentence splits, parts of speech, and a version history of every
chapter. The editor can renumber chapters after a move, match a chapter's
point of view against the characters' own name parts, and divide a chapter into
scenes with scene breaks between paragraphs. This file is the front
door: install, run the dev servers, import Markdown, and find the per-layer docs.

The browser editor is a thin API client; the desktop editor also keeps a local
markdown file cache chosen in **Settings → File Cache**, but the backend remains
the writer of record. Every manuscript belongs to an account that decides which
documents a writer sees and where their markdown and git history live. Accounts
can use TOTP or email one-time-code two-factor authentication and recover a
forgotten password through a 24-hour email link. The backend logs a per-stage
timing breakdown for every HTTP request, so a slow save or open shows where the
time went, and no log line holds manuscript text or AI answers.

## Summary

### Front End

The front end is the part of DockB that a writer sees and types into: a desktop Electron app
with CodeMirror 6 (raw markdown) and ProseMirror (WYSIWYG) as two views of the same canonical
chapter. Save and open go through `GET/PUT /api/chapters/{id}/document`; app state and login live
on the backend. The browser build is a thin API client, while Electron adds the local cache below.

The backend's analysis of the text (sentence and word annotations) is embedded in the markdown
as spans, and the chapter's identity lives in the YAML front matter. The raw view shows the
canonical file exactly as stored. The WYSIWYG view shows only the body text: front matter and
span markup are hidden, and edits save back canonical spans that keep each paragraph's
`data-par-id`, so the backend's change detection sees edited paragraphs as changed and
untouched ones as identical.

Inside a span the sentence-delimiting newlines are read as a single space, so the sentences of
a paragraph flow and wrap together. A line ending in a backslash is an escape: the backslash is
hidden and the newline stays a line break. The double-newline paragraph delimiter renders as a
single line gap between paragraphs.

A scene break stands between two paragraphs, never inside one, and is stored as
`<hr data-scene-id="…">` on a line of its own. A rule typed on a line of its own (`---`, `***`,
`___`, `* * *`, or longer) becomes a scene break: in raw mode when the chapter is saved, and in the
WYSIWYG view when Enter is pressed after it. The graph holds each break as a `SceneBreak` node
linked to the paragraph it stands before, so it can later carry what belongs to a scene, such as
its point-of-view character. The rules are in `src/dockb/infrastructure/markdown/README.md` and
`src/dockb/repositories/README.md`.

### Desktop file cache and offline mode

In Electron, **Settings → File Cache** chooses a directory for a local mirror of the current
manuscripts. The layout mirrors the backend store — `<document title>/<Act X | Act None |
Characters>/<chapter title>.md` — and the chosen directory is kept in renderer localStorage; no new
environment variable is needed. Loading a chapter refreshes its cached copy, edits autosave to the
cache after five seconds, and the save icon keeps its existing meaning: it shows changes still owed
to the backend. If the cached copy differs from the backend, the editor asks whether to save the
cached text first or overwrite it. The cache follows structural changes too: chapter renames,
renumbers, moves (including act changes) and deletes move or remove files, and document renames and
deletes move or remove the directory.

A failed backend request in the desktop editor offers **Go offline?**. Offline, chapter loads and
saves use only the cache, and backend-changing actions are disabled; going back online flushes
pending cache writes and uploads every backend-dirty chapter of the open document before the editor
returns online. The browser build has no cache UI, no offline toggle, and no filesystem IPC.

### Back End

The back end is where the manuscript's structure and meaning live. It is a FastAPI (Python) service backed by a Neo4j graph database, and it stores every manuscript as a hierarchy of Document, Chapter, Paragraph, Sentence, and Token nodes. Writing a sentence into the front end calls this service, which saves the node, then runs spaCy (a natural-language library) to split sentences, detect words, and assign grammatical roles. This analysis runs as a background job so the writer is not kept waiting; when it finishes, the results are queued and delivered back to the editor as notifications.

The back end also keeps a version history of each chapter. Every time a chapter changes, it writes a markdown snapshot committed to a local git repository, and the author can later list those snapshots or restore any one of them. The documentation under `src/dockb/` describes each layer of this service — the models, how data is stored and retrieved, the analysis jobs, and the API endpoints that tie it all together — and it is currently being reshaped around the redesign that makes markdown the single source of truth.

Every HTTP request also logs one INFO line (`src/dockb/timing.py`) with the total time and a per-stage breakdown, so a slow save or open shows exactly where the time went. Both `GET` and `PUT /api/chapters/{id}/document` measure the same graph loads (`repo.chapter.load`, `repo.chapter.find_document_id`, `repo.document.load`); the chapter is loaded once and handed through to the import (`preloaded=`), so `repo.chapter.load` appears a single time. A save adds the pipeline stages (`stage.write_chapter`, `stage.apply_chapter_file` with its inner `stage.parse_file`, `stage.spacy`, `stage.persist`, `stage.render`, then `stage.git_commit`, `stage.trigger_mentions`, `stage.read_chapter`), and an open reconciles through `stage.apply_chapter_file` (or `stage.materialize` for a missing file) before `stage.git_commit` and `stage.read_chapter`. The stage names come from `measure()` calls in the service code; outside an HTTP request they are no-ops, so the backend behaves identically in unit tests and from the CLI.

Logs carry ids, chapter titles and counts, but never manuscript text, search words, prompts or AI answers, at any log level. The log is outside the account checks that protect a manuscript.

## Further reading

- [`README_markdown_redesign.md`](README_markdown_redesign.md) — the markdown-based redesign decision and plan.
- Auth: [`README_auth.md`](README_auth.md) (user sign-in, accounts), [`README_mcp_auth.md`](README_mcp_auth.md) (MCP server authentication, the per-prompt token, the process and listener boundary), [`src/dockb/infrastructure/mcp/README_tools.md`](src/dockb/infrastructure/mcp/README_tools.md) (the specification of the MCP tools).
- Backend: [`src/dockb/controllers/README_API.md`](src/dockb/controllers/README_API.md) (API design), [`src/dockb/services/README.md`](src/dockb/services/README.md) (hydrators, reconstructors, jobs), [`src/dockb/services/README_mentions.md`](src/dockb/services/README_mentions.md) (character mentions), [`src/dockb/services/README_passage_search.md`](src/dockb/services/README_passage_search.md) (search by meaning, in progress), [`src/dockb/services/README_model_costs.md`](src/dockb/services/README_model_costs.md) (the plan for cheaper after-hours AI work: models and flex processing), [`src/dockb/services/semantics/README.md`](src/dockb/services/semantics/README.md), [`src/dockb/infrastructure/history/README.md`](src/dockb/infrastructure/history/README.md), [`src/dockb/models/README.md`](src/dockb/models/README.md), [`src/dockb/repositories/README.md`](src/dockb/repositories/README.md), [`src/dockb/cli/README.md`](src/dockb/cli/README.md) (command-line tools).
- Frontend: [`frontend/README.md`](frontend/README.md).
- Billing: [`README_billing.md`](README_billing.md) (the plan for free use, credits and credit packs), [`README_paddle_mock.md`](README_paddle_mock.md) (the Paddle connection and its mock).
- Scaling: [`README_auth_scaling.md`](README_auth_scaling.md) (the plan for self-registration and hundreds of users), [`src/dockb/infrastructure/neo4j/README.md`](src/dockb/infrastructure/neo4j/README.md) (Neo4j access by many concurrent users, and the load test).
- Token usage: [`README_token_usage.md`](README_token_usage.md) (how OpenAI tokens are recorded per account, the admin role, and the page that reports on usage).
- Export: [`README_export.md`](README_export.md) (sending a manuscript to a publisher as a Word file).
- Deferred work: [`README_todo.md`](README_todo.md) — the log of known-but-not-yet-done tasks,
  with pointers to the design docs for each.
- Development workflow: [`AGENTS.md`](AGENTS.md).

## Install

```bash
source .venv/bin/activate && pip install -e '.[dev]'
```

This installs the `dockb` command. `dockb --help` lists its commands, and
[`src/dockb/cli/README.md`](src/dockb/cli/README.md) documents each of them.

## Import an existing set of Markdown files

```
dockb import-document "/home/brian-modra/Documents/Linchpin" --owner abby --single-newline-paragraphs --no-write-back
```

`--owner` is the username of the account the document belongs to; the imported
manuscript is filed under that account and titled against that account's own
documents, so two accounts may each import a document with the same title. Create
the account first (below).

Or, in the editor, `File > Import…`, which picks the same directory and sends it
to `POST /api/import`; the editor's own notes are in `frontend/README.md`.

The Document title in this example will be "Linchpin".

Note that the directory structure under Linchpin must be a set of subdirectories called "Act I", "Act II", "Act III" etc.
In each "Act..." dubdirectory, a set of markdown files, each with a consecutive number after the chapter title name. E.g. "Opening 1".
And also supported in a subdirectory called "Characters", which will hold the markdown files (one per character) to describe the characters.
A character's front matter carries their name parts, age, location, and gender (`male` or `female`); a chapter's front matter may name the character whose point of view it is written from (`pov:`), matched against those name parts ignoring case and accents, with a suggestion when only part of the name matches.
Moving chapters can put the title numbers out of step with the reading order; the chapter
context menu's "Renumber" rewrites every act chapter's number in the current order,
counting from 1, or from 0 when "Start from 0" is ticked.

## Create the first account

There is no sign-up form, so the first account is made from the command line:

```
dockb users create --username abby --email abby@example.com
```

That prints a temporary password once; signing in asks for a new one. Once SMTP is configured, a
writer who forgets their password can request a 24-hour reset link from the sign-in screen. The
other `dockb users` subcommands list accounts (including 2FA state), reset passwords, disable 2FA,
block and unblock, and delete and undelete.

Deleting an account is a **soft** delete: it refuses logins and keeps the row, its state and its
manuscripts, because a deleted account cannot sign in and would otherwise take its work with it.
Every document belongs to an account, and each account's markdown lives in its own directory and
its own git repository, so the account a document belongs to decides where its files are kept —
and nobody can read another's. A manuscript whose account was deleted is handed to another account
with `dockb users assign`, which moves the markdown tree with it:

```
dockb users assign d-1 abby                       # one document, by id
dockb users assign --all-to abby --yes            # every document that belongs to no account
```

The command reference is in [`src/dockb/cli/README.md`](src/dockb/cli/README.md); the reasoning is in
[`README_auth.md`](README_auth.md) §7 and §10.

## Run the dev servers

You'll also need to have Neo4j running. on Ubuntu, I do this:
```bash
sudo systemctl start neo4j
```

Backend (from the repo root):

```bash
source .venv/bin/activate && pip install -e '.[dev]'   # once per checkout
uvicorn main:app --host 0.0.0.0 --port 8000 --reload --reload-dir src
```

The API needs `NEO4J_URL`, `NEO4J_USER`, and `NEO4J_PASSWORD`
(or a `.env` in the repo root). Password-reset links and email one-time codes need the SMTP settings
in `.env.example`; without them those routes answer `503 email_unavailable`. `DOCKB_PUBLIC_URL`
sets the origin in reset links and defaults to `http://localhost:8000`. `--reload-dir src` watches
only the Python code, so the chapters under `run/` and other generated files never trigger
reloads.

Frontend (from `frontend/`):

```bash
npm install
npm run dev    # Vite on :3000, proxying /api to :8000
```
Or on port 4000:
```
npm run dev -- --port 4000
```

Or as an Electron app:
```bash
npm run build && npm start
```

`npm start` needs the backend already serving on `:8000` — the built editor is
loaded from the backend at `/editor/` rather than from disk, so that the renderer is
same-origin with the API and the session cookie is sent. Point the window elsewhere with
`DOCKB_API_ORIGIN` (default `http://localhost:8000`).

Checks: `make` from the repo root for the backend, and
`npm test && npm run lint && npm run build` in `frontend/`. Once a week `make` also scans the
dependencies, source and git history for security problems, which needs `uv`, `npm`, Docker and network access.

Run everything from the repo root. See [`AGENTS.md`](AGENTS.md) for the full developer workflow.

## Start up ngrok for MCP

```
ngrok http 8001 --url https://wispy-maximize-vividness.ngrok-free.dev
```

## Licence

I used the OSI MIT licence
See `LICENCE`
