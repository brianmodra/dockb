# Command-line interfaces

## Executive Summary

These are DockB's shell commands, all run through the one `dockb` command, for work done without the
editor. `import-document` reads a folder of Markdown chapter files into the knowledge graph, and
`reconstruct-chapter` writes one chapter back out as Markdown. `users` creates and administers
accounts, issues temporary passwords, removes a lost second factor, gives a new account its welcome credits, and, with `assign`, gives a
manuscript to an account so that it can be seen again. `mentions sweep` works out which characters
each paragraph mentions and who speaks each quote, and rewrites the chapter files to match.
`migrate-layout` moves the legacy `quote_type` paragraph property into the structured layout.

The chapter commands and `mentions sweep` name the owning account with `--owner
<username-or-user-id>`, because documents are stored per account. Every command uses the same
settings as the API server, checks for a missing setting before it opens the database, and reports a
refusal as one `error:` line rather than a traceback: exit code 1 for a refusal, 2 for a malformed
command line.

## Entry point and help

`pyproject.toml` installs `dockb` as `dockb.cli.main:main`. `main.py` loads `.env` from the
repository root (then from the working directory) and passes the rest of the command line to the
named command's own `main`. Adding a command means adding it to both `_COMMANDS` and `_SUMMARIES`.

`dockb --help`, or `dockb` on its own, lists the commands and exits 2, because anything that is not
a command name is treated as a malformed command line. `dockb <command> --help` prints that
command's own argparse help; `users` and `mentions` also take `--help` after a subcommand, and
`dockb mentions help` prints the options of every `mentions` subcommand at once.

## Missing settings

The two chapter commands need `NEO4J_URL`, `NEO4J_USER`, and `NEO4J_PASSWORD` — from the environment or a
`.env` file — and the `en_core_web_sm` spaCy model. A variable that is absent or set to an empty
string, or a model that is not installed, is reported as a single `error:` line naming what is
missing, and the command exits 1. Nothing is opened or imported first, so a misconfigured shell
never reaches the database. `startup.py` owns that check for both commands; only a model that is
installed but broken is left to raise, since that is a real fault rather than a missing setting.
Resolving `--owner` also goes through `startup.py::account_id_for`, which needs
`DOCKB_SECRET_KEY` and the accounts database, accepts a username **or** a user id
(a username is tried first, the id when no matching username exists), reports a
reference naming no account as a single `error:` line, and returns the internal
account id the tree is keyed by.

## Import a document directory

`dockb import-document <document_dir> --owner <username-or-user-id> [--single-newline-paragraphs]
[--write-back | --no-write-back]` walks a
directory of markdown chapter files, diffing each against its chapter in the graph and persisting
changes. Each chapter file is matched through its front-matter `id`; changed or new files are
rewritten into the canonical span format (one identity span per paragraph). With
`--single-newline-paragraphs` each body line is read as a paragraph — for files whose paragraphs end
in a single newline and whose sentences run on inside a line — while the write-back stays canonical.
Chapters live only inside top-level `Act <name>` subdirectories — the act's name is its number
(digits, Roman numerals, or the Unicode single-character numerals), which orders the acts, with the
`Act None` directory holding the act-less chapters first — or in the reserved `Characters`
directory, imported last with no act and category `Character`. Root-level files and directories not
named `Act <name>` (and not named `Characters`) hold no chapters and are skipped. A chapter file's
act derives from its containing directory (used verbatim), which wins over any front-matter `act`;
a `Characters` file's category likewise wins over the front matter. The canonical write-back adds
the chapter's `category` to the front matter. Within an act each
file is imported in the order of the sequence number in its name — trailing at the end or embedded
between spaces — with at most one letter (5, 5a, 5b, 6; "Bad Guys Close In 48 Jael" → 48), and an
act file's name must carry that number. `Characters` files need no number: they import by file
name, and numbers in their names (or duplicated across them) are ignored. A file
that is not numbered in an act, two acts numbering the same, or two act files in one act
numbering the same abort the import. See
`../infrastructure/changes/README.md` for the diffing behavior.

The canonical rewrite of the source files, and the front matter it adds, happen only when
write-back is on. By default it is on when `<document_dir>` is the store tree
(`DOCKB_CHAPTERS_DIR`) or lies inside it, and off otherwise, so an external source directory is
left byte-for-byte untouched. `--write-back` and `--no-write-back` override that default.

`--owner` is required: the imported document belongs to that account, its title is matched and
its directory kept within that account's own documents, and it is created there if the account
has no document of that title. Without an owner the import would write a document into the graph
that no account can see, so the command refuses instead of guessing. Two accounts may therefore
each import a directory holding a document of the same title. A new document takes the account's
choice of dialogue quotes for new documents unless its `document_metadata.yaml` names one.

## Administer accounts

`dockb users <command>` is the admin-only account tool. It resolves
`DOCKB_CHAPTERS_DIR` through the server's own `resolve_document_base_dir`, so it cannot end up
administering a different database than the one serving requests, and it requires
`DOCKB_SECRET_KEY` — a store keyed with a different secret could not verify a password it wrote.
A missing or blank variable is reported as one `error:` line naming it, and the command exits 1.

| Command | Effect |
| --- | --- |
| `create --username <name> --email <address> [--display-name <name>]` | Generates a temporary password, prints it once, sets `must_change_password`. |
| `list` | Every account with its state, enrolled second factor and `admin` for an administrator, including soft-deleted ones. Never prints a password, hash, or TOTP secret. |
| `set-password <username>` | Re-issues a temporary password and re-arms `must_change_password`. |
| `disable-2fa <username>` | Clears the second factor and all pending 2FA/recovery state, and ends live sessions. |
| `block <username>` / `unblock <username>` | Refuse logins and end live sessions, or reverse it. |
| `delete <username> --yes` | Soft delete: refuses logins, ends sessions, keeps the row. |
| `undelete <username>` | Clears the soft delete, leaving the credentials alone. |
| `grant-admin <username>` / `revoke-admin <username>` | Let an account see every account's token usage and use AI without paying, or stop it. No HTTP route can. Sessions stay open, and the change applies to their next request. |
| `grant-welcome-credits <username>` | Gives the account its 100 welcome credits, once per account and email address and within the server's monthly limit. Only for an address known to be the writer's, because nothing has confirmed it. |
| `assign <document-id> <username>` | Gives one document to an account, moving its markdown tree with it. |
| `assign --all-to <username> --yes` | Gives every document that belongs to no account to one account. |

Two conventions the commands hold to:

- **No command takes a password as an argument.** An argument is recorded in the shell history and
  the process table, so the password is generated, printed once on stdout, and never logged. There is
  no way to supply your own: an administrator who wants a person's first password to be something
  specific has them sign in on the generated one and change it.
- **A generated password skips the 12-character minimum.** Its strength comes from `secrets`, not
  from somebody choosing it, and the first thing its holder does is replace it with one they chose.
  The maximum still applies.

`disable-2fa` is how a writer who has lost their second factor gets back in, since a password reset
keeps 2FA. Clearing it on the command line removes the enrolled method, its secret, and any pending login challenge or reset
token together. Like `set-password`, it stamps `credentials_changed_at`, so a session issued before
the change does not remain signed in.

`--yes` is required on `delete` because it is the one command whose effect cannot be undone by
running its own name again. `undelete` is deliberate: a soft delete keeps the row, so the username
stays taken and a create reports which deleted account holds it. It stamps
`credentials_changed_at` but touches nothing else, so a session issued before the delete does not
come back with the account.

**Exit codes** are the usual Unix split: `2` for a malformed command line (argparse), `1` for a
command that ran and refused. Every refusal is one `error:` line on stderr, never a traceback.

None of these commands reach into a running server. `block`, `delete`, `set-password`, `disable-2fa`
and `undelete` end a live session by stamping `credentials_changed_at`, which the server compares on
its next request. See
`../../../README_auth.md` §7 for the reasoning.

## Give a document to an account

`assign` is the only command that reaches the knowledge graph, so it is also the only
subcommand that needs `NEO4J_URL`, `NEO4J_USER` and `NEO4J_PASSWORD`; a missing one is
reported the way the chapter commands report it, before a session is opened.

A document created before accounts owned manuscripts belongs to nobody, and one whose
account was soft-deleted belongs to an account that cannot sign in. Neither is in any
library the editor can show, while the manuscript itself is perfectly readable in the
graph. `assign` is the way back, and it is deliberately command-line only: there is no
transfer control in the editor, so there is no question of who a logged-in account may
take a manuscript from.

| Refusal | Why |
| --- | --- |
| `unknown user '<name>'` | No account holds that name. Nothing is opened. |
| `user '<name>' is deleted; run 'dockb users undelete <name>' …` | A deleted account cannot sign in, so a manuscript given to it would be hidden again. A *blocked* account is fine — that is reversible. |
| `error: <n> document(s) have no owner; re-run with --yes …` | `--all-to` needs `--yes`, because it moves a whole library on one command line. |
| `document <id> has a title that cannot be stored: …` | The title is empty or holds a path separator, so there is no directory to move the tree into. Nothing is written. |
| `'<title>' is already held by this account as <id>; …` | Nothing is written. `V003__titles_unique_per_owner.cypher` would refuse it anyway; rename or reassign the other document. |
| `already belongs to this account` | Not a refusal: the document was already the account's, so nothing was written, and the command exits 0. |

Each assignment prints what it did, including whether the markdown tree came with it.
`--all-to` keeps going past a refusal so one title clash does not strand a whole library,
and exits 1 at the end if anything was refused, which is what tells a script the run was
not complete.

## Reconstruct a chapter

`dockb reconstruct-chapter <chapter_id> --owner <username-or-user-id> [--out PATH]` renders the chapter with
`chapter_id` from the knowledge graph as markdown. Without `--out` the canonical chapter file is
written into that account's tree — `<base>/<account id>/<document title>/<Act X>/<chapter title>.md`, or
the `Characters` directory for a `Character` chapter — under
`DOCKB_CHAPTERS_DIR` (defaulting to `cwd/dockb_chapters_dir`) — and git-committed in the account's own
repository; the written path is printed. With `--out` it is written to the exact `PATH` instead,
without touching the store tree. `--owner` is required either way, and it is resolved through
`startup.py::account_id_for` like every other command's: a chapter is read through the account that
owns it, so a chapter id on its own would match no document and reconstruct nothing. A chapter id the
graph does not know — a chapter the named account does not
own, or a chapter with no owning document (so it cannot be placed) —
prints the error message to stderr and exits non-zero. The serialization itself is the shared format
owned by `../infrastructure/markdown/`.

## Sweep character mentions

`dockb mentions sweep <document-title-or-id> --owner <username-or-user-id> [--full] [--no-ai]`
evaluates the document's paragraphs whose mention verdict is missing (state 1) or stale (state 4).
A document reference that loads as an id is used as one; otherwise it is matched against the
account's document titles, ignoring case. Each verdict is stamped as it is judged, so an interrupted
sweep resumes by running again. `--full` re-evaluates every paragraph, ignoring existing verdicts.
`--no-ai` skips the model: the candidates name matching leaves undecided stay pending, and the
structured attribution pass is skipped.

Each manuscript chapter first gets the same dialogue pass a chapter save runs, which needs no
model and so also runs under `--no-ai`. It only checks sentences without a `dialogue_checked_at`
stamp. `--full` clears those stamps first and deletes the chapter's utterances and sentence-level
SPOKEN_BY edges, so every sentence's dialogue and every quote's speakers are found again. Tier 2 is given the spaCy
model, so its NER step can settle a candidate before the model is asked.

Each manuscript chapter's file is then rewritten so its `data-mentions`, name spans and speaker spans match the new verdicts.
The sweep writes those files from its own process, outside the server's per-chapter locks, so run
it while the document is not being edited. It prints each chapter's state counts before the sweep
and the number still pending after it.

Like the chapter commands, it resolves `NEO4J_URL`, `NEO4J_USER`, `NEO4J_PASSWORD`, `--owner` and
the `en_core_web_sm` spaCy model through `startup.py` before opening a session, so any of them
missing is one `error:` line and exit 1. The tiers, the states and the model are described in
`../services/README_mentions.md`.

## Migrate paragraph layouts

`dockb migrate-layout [--dry-run] [--document-id ID]` upgrades a graph written by an earlier
release. A paragraph then carried one `quote_type` string — empty for normal prose, `reading` or
`writing` for a quote — where the model now stores `layout_kind` plus `layout_variant`. The command
copies the old value into the pair and removes the old property. It is idempotent: a second run
finds no paragraph carrying `quote_type` and reports `migrated 0 paragraph(s)`.

It needs the same `NEO4J_URL`, `NEO4J_USER` and `NEO4J_PASSWORD` as the chapter commands, but no
`--owner` and no spaCy model: it walks every paragraph in the graph, or only those under
`--document-id`. `--dry-run` runs the same scan and reports `would migrate N paragraph(s)` without
writing. An old value outside `''`, `reading` and `writing` is refused as one `error:` line naming
the paragraph, and nothing is written, so a hand-edited graph cannot be silently flattened to
normal prose. Stored chapter markdown needs no migration: a file still carrying `data-quote-type`
is read compatibly and rewritten with the new attributes on its next save.

Every command is also a module, so `python -m dockb.cli.users` remains an equivalent
spelling of `dockb users`. Both run the same `main`, so the two cannot drift apart.
