# Database sessions

## Executive Summary

This note explains how DockB talks to its Neo4j graph database — for someone changing the storage layer. Every repository shares one serialized session (a Neo4j session is not thread-safe), and a UnitOfWork collects the models a request changed and commits them together as a single transaction — grouping like-typed models so the paragraph and sentence writes go out as a few batched queries, and rolling everything back together if any write fails.

A base repository class carries the shared save dispatch — which query runs for a new, changed, or deleted model — leaving each repository to supply only its own Cypher and how it serializes its children. The note walks through the session, the factory, and the unit of work, including how the strict commit path differs from the lenient flush that recovers after a cancelled reconstruction.

This package has a SessionFactory, a UnitOfWork class, a SerializedSession, and a Repository
base class/mixin for repository classes in @src/dockb/repositories

## SerializedSession

The application shares one session between every repository of the process — FastAPI's request
threads, MCP tool calls, and the daemon-thread mentions jobs run through it at the same time —
and a neo4j session is not thread-safe: two threads interleave the bolt protocol and corrupt the
connection. `SerializedSession` shells the shared session in a re-entrant lock: one query runs
start-to-finish (its rows buffered into a list) at a time, `begin_transaction` holds the lock
across the whole with-block, and unknown attributes reach the raw session unchanged
(`SessionLike` is what repository annotations accept, so a bare or a serialized session both
pass). A slow process between two queries — an LLM evaluation, say — holds no lock:
the lock belongs to each query, never to the caller.

## SessionFactory

This owns the neo4j.Driver and produces Session instances, hiding connection details.
It will be created once at app startup with graphite:// URI, auth, and pool config.
It provides a create_session() method returning a context manager so callers get automatic return-to-pool:
The factory creates real sessions. The repository layer never touches the driver.

The SessionFactory will be constructed soon after startup of the app, and it will be closed when
the app shuts down.
The SessionFactory will be passed to the ...Service class which services incoming requests from the
FE via ...Controller, so that when the AsyncReconstructor is run, the UnitOfWork can gets a Session. 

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

At commit the UoW opens **one** transaction on the shared session and runs every batch's writes through it, so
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

If the UnitOfWork is constructed by the ...Service when an edit request comes in, and committed when all the jobs
related to the edit have completed, then the UnitOfWork can commit, and afterwards be freed up.
If it gets interrupted by an exception, then we have a problem.
The dirty model can't just be skipped because transactions often will contain many models that must be
committed together.
If one of the models is dirty, then we have to handle it carefully.
Note that as the JobQueue is single threaded, then if the UnitOfWork commit was called from that thread,
and no other mutating database accesses are ever done from any other threads (which is the case),
then we can be certain that no other database modifications could be in progress.

Rather than create the UnitOfWork per ...Service function, we have a UnitOfWorkFactory, which
has a get\_unit\_of\_work() function. That does not necessarily return a new one each time, but as needed.
In fact it will always return the same UnitOfWork until that UnitOfWork's commit completes.
UnitOfWorkFactory will also have a SyncReconstructor which it can provide to the UnitOfWork
when it constructs them. The UnitOfWork will use the SyncReconstructor when its flush_pending() method is called.
UnitOfWorkFactory will also have a SessionFactory, DocCache, and nlp.

The ...Service function will synchronously:
1. construct a CommitJob.
2. All the modified models will be added to the CommitJob as it works on them
3. make modifications to the models (this will cause jobs to be added to the JobQueue, and models to be dirty)
4. It will then add the CommitJob to the queue. 
5. Then it will return

What will happen asynchronously:
1. models will have the semantics reconstructed
2. each job will run.
3. while this is happening, it is possible that one of the models will get zapped by another edit and become dirty
4. finally the CommitJob will be run, it will:
    1. call the UnitOfWorkFactory to get\_unit\_of\_work()
	2. add all the models to the UnitOfWork.
	3. The UnitOfWork will check if any of the models in it are dirty.
	If so, it will throw, which will be caught by the CommitJob which will return and let the JobQueue continue processing
	4. UnitOfWork will issue Cypher commands - if any throw, then return and let the JobQueue continue
	5. UnitOfWork will commit (and this will signal the UnitOfWorkFactory to construct a new UnitOfWork next time
	get\_unit\_of\_work() is called.)
	The next time a CommitJob calls get\_unit\_of\_work(), it will get a new one.

If the CommitJob had exited early (due to UnitOfWork throwing), then the UnitOfWork will retain the models and they will
get committed next time - by the next CommitJob.

However, what if there is not another CommitJob?
The JobQueue will sense that nothing is happening in it after a short period of time, maybe 0.5 second.
When its idle timer triggers, it will call the on\_idle() method on a listener, and the listener
will check the UnitOfWorkFactory - calling its get_current\_unit\_of\_work().
The get_current\_unit\_of\_work() function will return None if the previous one was committed successfully.
If it is not None, then that pending UnitOfWork will have its flush_pending() method called,
which will synchronously reconstruct any dirty models, and then commit.
The "listener" in this case is the IdleFlushListener, which will be created from a factory.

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
