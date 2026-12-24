# Database sessions

## Executive Summary

This document explains how DockB reads and saves manuscripts in its Neo4j graph database while many people use it at once. It is for someone changing the storage code. Each query or save takes its own connection from a pool, so one person's slow request does not hold up everybody else. Each save collects its own changes and writes them all or not at all, so overlapping saves cannot mix. One account's reads wait while its own save is written, so nobody sees half of a save.

It also describes the limits that make an overloaded server answer quickly, the automatic second attempt when two saves clash, and the load test that measures what one server can carry. The rest covers the classes that repositories build on, and how a save treats text that is edited again while it is being saved.

This package has a SessionFactory, a UnitOfWork class, a PooledSession, and a Repository
base class/mixin for repository classes in @src/dockb/repositories

## PooledSession

A neo4j session is not thread-safe, and FastAPI's request threads, MCP tool calls and the background
mentions work all query at the same time. `PooledSession` therefore opens a driver session for each
`run()` and for each `begin_transaction()`, and closes it afterwards, which returns the connection to
the pool. `run()` reads all the rows into a list, because they cannot be read once the session closes.

Neo4j isolates transactions only as far as "read committed": a query that overlaps a commit can return
part of the old chapter and part of the new one. A save compares the incoming text with the chapter it
has loaded, so such a mixture must never reach it. `PooledSession` therefore holds a read/write lock for
each account. A query that has an `owner` parameter shares the lock with the account's other queries, and
a transaction, which names its account in `metadata["owner"]`, holds it alone. Different accounts never
wait for each other. The locks live in process memory, so they rely on there being one server process.

`RESULTS_DECODED_AT_ONCE` limits how many results are decoded at the same time, since decoding competes
for the one thread that Python runs at a time. A query waits for Neo4j outside this limit, so a slow query does
not hold up the others. `scripts/load_test.py` measures the effect.

The `neo4j-rust-ext` dependency is never imported by name. The driver finds it by itself and decodes results
with it, which is faster than decoding them in Python.

Every query inside a transaction goes through that transaction. One through the repository's own session
would use another connection, would not see the uncommitted writes, and would wait forever for the
account's lock.

`SessionLike` is what repository annotations accept. A command-line tool, which has one thread, can
therefore hand its repositories a bare neo4j session.

## Limits and retries

`Neo4jLimits` holds the pool size, the wait for a connection, and the time one transaction may take; the
server reads them from the `NEO4J_*` variables in `.env.example`. A request that gets no connection in
time is answered `503 database_busy`, so that an overloaded server fails quickly instead of queueing.

`retry_transient_errors` repeats a transaction that Neo4j ended for a temporary reason, usually a deadlock
between two writes. It takes the whole transaction, because Neo4j has rolled back all of it. A save, a
renumbering and `PooledSession.run()` all go through it.

## Load test

`scripts/load_test.py` starts the server on temporary directories, has many writers open and save chapters
without pausing, and checks that each writer's last save is in the database unmixed. It needs an empty,
throwaway Neo4j with the migrations applied, whose login it takes from `LOAD_TEST_NEO4J_USER` and
`LOAD_TEST_NEO4J_PASSWORD`.

Python's work on a chapter, not Neo4j, is what limits how many people one server process serves. More
request threads or more connections therefore do not raise the number.

Two ways to serve more people do not work as the code stands:

- **Several server processes.** The account locks, document locks, chapter save locks, MCP prompt tokens and
  schedulers live in process memory. A second process would not see them, so saves could interleave and
  valid tokens would be refused.
- **A Neo4j cluster.** It adds read capacity and failover, but the limit is in the application. A session
  would also need bookmarks to read what an earlier one wrote.

## SessionFactory

This owns the `neo4j.Driver`, whose connection pool every session draws on. The server creates one at
startup and closes it at shutdown. `session()` returns a context manager, so that a session always gives
its connection back.

## ...Controller and ...Service

This document uses "...Controller" and "...Service" to mean the DocumentController and associated DocumentService,
ChapterController, ChapterService, ParagraphController, ParagraphService, SentenceController and SentenceService.

## Repository Base Class / Mixin

Avoids repeating the same save() dispatch if dirty → raise logic.
In the repository classes then the only things that vary are:
- The concrete model type
- Whether a parent ID is required (Document: none; Sentence/Paragraph/Chapter: one)
- The Cypher query strings (\_NEW_CYPHER, \_CHANGED_CYPHER, \_DELETE_CYPHER)
- The child serialization method (\_child_to_dict vs \_token_to_dict)
- Whether `save_many()` batches: `ParagraphRepository` and `SentenceRepository`
  override it to write a whole commit's worth of models in one `UNWIND $rows` query
  (three queries per commit — NEW, CHANGED, DELETED — chunked at 500 rows), while
  `DocumentRepository` and `ChapterRepository` inherit the default of one `save()` per
  model.

`save()`, `save_many()`, and the batching `_run_batched()` all take an optional keyword
`session`. When the unit of work is committing, it passes the open transaction here, so
every statement — including each chunk of a batched `UNWIND` — runs inside that one
transaction; when it is absent, a statement runs through the repository's own session.

## UnitOfWork

Groups model saves into a single Neo4j transaction, so partial failure rolls everything back.
Maps model type → repository instance (e.g. {Sentence: SentenceRepository(...)}).
The register(model) adds a model to the unit of work.

At commit the UoW opens **one** transaction on the repositories' session and runs every batch's writes through it, so
the whole commit lands or none of it does. It finds that session from the repositories it was built with — the
first one exposing a `session` — or takes one passed to its constructor; a repository that has none (a test
double) is written to directly. Each `save`/`save_many` accepts an optional `session`, and the UoW passes the
open transaction down so a batch never opens a transaction of its own. The managed transaction commits on a
clean exit and rolls back when any write raises; only after it commits are the tracking lists cleared, so a
failed commit keeps every model for the next attempt.
The UoW holds a list of models whose state == DELETED, ensuring they aren't garbage-collected before the Cypher runs.

At commit time the UoW partitions each state list (`_new`, `_changed`, `_deleted`) by model type and
dispatches each type's batch through that repository's `save_many()` rather than one `save()` per model.
The `_new` and `_changed` batches run parent type first (Document, Chapter, Paragraph, Sentence), because
each child's Cypher MATCHes its parent and writes nothing when the parent does not exist yet. Registration
order is not enough: a save registers a changed paragraph's NEW sentences before an added NEW paragraph.
The `_deleted` batches keep first-appearance order. This lets the paragraph and
sentence repositories collapse dozens of round trips into a handful of `UNWIND` queries.

During re-parenting, if a Sentence moves from Paragraph A to Paragraph B, the UoW must save both paragraphs
(A loses a child, B gains one) and the sentence itself (its parent changed). Each paragraph is registered with
its own chapter\_id. The sentence is registered with the new paragraph\_id.
This all happens in one transaction, ensuring consistency.

A UnitOfWork will effectively delimit the start and end/commit of a transaction, and the granularity of
that will match a single request from the ...Controller via the ...Service.

### UnitOfWork combined with AsynchronousReconstructor and the dirty flag

Things get complicated because the reconstruction must be done before saving to the database, and:
- reconstruction takes time
- saving to database takes time
(This is done asynchronously on purpose because these time-consuming things should not block the editor,
and editing requests should return quickly back to the FE.)

Due to these asynchronous jobs not being super-quick, it's quite likely that another editing request will
come in for the same model objects while in progress. This could make one of the models dirty again.
If this happens during a reconstruct, that is OK - the reconstruct is interrupted and stopped, replaced with
a new reconstruct job.
However, if it happens while saving to the database, then it will throw.

Each save has its own UnitOfWork. Requests save different documents on different threads at the same
time, so a shared one would let one save write, or clear, another's models. `UnitOfWorkFactory`'s
`get_unit_of_work()` therefore returns a new UnitOfWork on every call, and the caller keeps it from
`register()` to `commit()`. A failed save leaves its models in its own UnitOfWork, where no later save
can pick them up.

The factory gives each UnitOfWork the SyncReconstructor that `flush_pending()` uses.

The ...Service function will synchronously:
1. modify the models, which makes them dirty, and add their reconstruction jobs to the JobQueue
2. construct a CommitJob and add the modified models to it
3. add the CommitJob to the queue, and return

The queue then runs the reconstruction jobs, and the CommitJob after them. The CommitJob registers its
models with a UnitOfWork of its own and commits them in one transaction. If another edit has made one of
them dirty again, it calls `flush_pending()`, which reconstructs that model before saving. It does not
leave the save to a later job, because no other job can reach its UnitOfWork. When the save raises, the
JobQueue marks the CommitJob as failed and continues with the next job.

### Deleted-model validation in commit() vs flush_pending()

The following rules apply to the `UnitOfWork` class only.

`commit()` applies **strict** validation to the `_deleted` list — if a model's
state has changed since `register()` was called, or if it is still dirty, the
commit raises `ValueError`. This ensures the caller (e.g. a `CommitJob`) catches
stale registrations early.

`flush_pending()` applies **lenient** rules: it skips models whose state no
longer matches `DELETED` (they may have been resurrected by a subsequent edit),
and saves even dirty models to the database (deletion is unconditional). When a
model is skipped from `_deleted` because its state has changed, `flush_pending()`
**auto-promotes** it to the correct list (`_new` or `_changed`) based on its
current `DataState`, ensuring it is not silently dropped.

`flush_pending()` never calls the reconstructor on DELETED models — reconstruction
is meaningless for deletion. It skips the resurrected, writes the surviving deletions
one at a time (so a dirty model can still be removed), and commits `_new`, `_changed`,
and `_deleted` together in one transaction through the same path `commit()` uses.

| Scenario | `commit()` | `flush_pending()` |
|---|---|---|
| DELETED, not dirty | Saves via repo | Saves via repo |
| DELETED, dirty | Raises `ValueError` | Saves via repo (lenient) |
| State changed to CHANGED | Raises `ValueError` | Skips, auto-promotes to `_changed` |
| State changed to NEW | Raises `ValueError` | Skips, auto-promotes to `_new` |
