"""The mentions sweep CLI: backfill a document's mention verdicts.

``dockb mentions sweep <document-title-or-id>`` evaluates the paragraphs whose
verdicts are missing (state 1: never evaluated) or stale (state 4: invalidated
by a text or identity change), stamping each as it is judged — so an
interrupted sweep resumes by simply running again. ``--full`` instead
re-evaluates every paragraph from nothing, ignoring existing MENTIONS.

The sweep is a manual, operator-run job: it never runs at startup and is
never automatic. The per-save evaluation is the MentionsJob; see
``src/dockb/services/README_mentions.md``.
"""

from __future__ import annotations

import argparse
import logging
import sys
from contextlib import ExitStack
from pathlib import Path

from dotenv import load_dotenv
from spacy.language import Language

from dockb.cli.startup import (
    MissingConfigurationError,
    UnknownUserError,
    account_id_for,
    account_store,
    load_spacy_model,
    neo4j_settings,
)
from dockb.composition import resolve_document_base_dir
from dockb.infrastructure.document_store.factory import DocumentStoreFactory
from dockb.infrastructure.document_store.store import DocumentStore
from dockb.infrastructure.neo4j.session_factory import SessionFactory
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.document_repository import DocumentRepository
from dockb.repositories.mentions_repository import MentionsRepository
from dockb.repositories.sentence_repository import SentenceRepository
from dockb.services.chapter_front_matter import write_mentions_markup
from dockb.services.dialogue_pipeline import evaluate_chapter_dialogue
from dockb.services.mentions import evaluate_chapter_tier1, evaluate_chapter_tier2, mentions_titles_by_paragraph, tag_character_names
from dockb.services.openai_usage import set_usage_store
from dockb.services.structured_attribution import evaluate_chapter_structured_attribution
from dockb.services.utterances import speaker_markup

_STATE_NAMES = {1: "never evaluated", 2: "no mentions", 3: "mentions", 4: "stale"}

_SWEEP_SUMMARY = "evaluate the document's pending mention verdicts"

logger = logging.getLogger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    """The mentions CLI's parser: one verb, described wherever help appears."""
    parser = argparse.ArgumentParser(prog="dockb mentions", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sweep = sub.add_parser(
        "sweep",
        help=_SWEEP_SUMMARY,
        description=(
            "Evaluate one document's paragraphs whose mention verdict is missing"
            " (state 1) or stale (state 4) — the characters a paragraph names, first"
            " by name matching (tier 1), then by an LLM pass over the candidates tier"
            " 1 left pending (tier 2). Each verdict is stamped as it is judged, so an"
            " interrupted sweep resumes by running again."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "States: 1 never evaluated, 2 judged - no mentions, 3 judged - mentions found,"
            " 4 stale (the paragraph's text or a character's identity changed after the last judgement).\n"
            "examples:\n"
            "  dockb mentions sweep Linchpin --owner brian            # by document title\n"
            "  dockb mentions sweep d1 --owner brian --full           # by id, re-evaluate everything\n"
            "  dockb mentions sweep Linchpin --owner brian --no-ai    # tier 1 only, no model calls"
        ),
    )
    sweep.add_argument("document", help="the document's id, or its title")
    sweep.add_argument(
        "--owner",
        required=True,
        help="the account the document belongs to, as its username or user id",
    )
    sweep.add_argument(
        "--full",
        action="store_true",
        help="re-evaluate every paragraph, ignoring existing MENTIONS",
    )
    sweep.add_argument(
        "--no-ai",
        action="store_true",
        help="when the pipeline would call the model, log a warning and leave those candidates un-evaluated",
    )
    return parser


def _choice_summary(parser: argparse.ArgumentParser) -> str:
    """A stderr block listing the choices a bad command line could have made."""
    sub = parser._subparsers._group_actions[0]  # type: ignore[union-attr]  # pylint: disable=protected-access
    choices = list(getattr(sub, "_choices_actions", []))
    width = max((len(str(action.metavar or action.dest)) for action in choices), default=0)
    lines = ["", "commands:"]
    lines += [f"  {str(action.metavar or action.dest).ljust(width)}  {action.help}" for action in choices]
    for name, child in sub.choices.items():  # type: ignore[union-attr]  # pylint: disable=protected-access
        lines += ["", f"options for '{name}':", *_option_summary(child)]
    lines += ["", "Run 'dockb mentions <command> --help' for a command's own options."]
    return "\n".join(lines)


def _option_summary(child: argparse.ArgumentParser) -> list[str]:
    """The child command's flags, aligned, with what each is for."""
    lines: list[str] = []
    width = 0
    entries: list[tuple[str, str | None]] = []
    for option in child._actions:  # argparse internals  # pylint: disable=protected-access
        if option.dest == "help" or not option.option_strings:
            continue
        flags = ", ".join(option.option_strings)
        label = option.metavar or (option.dest.upper() if option.const is None else None)
        text = f"  {flags + ((' ' + str(label)) if label else '')}"
        entries.append((text, option.help))
        width = max(width, len(text))
    lines += [f"{text.ljust(width)}  {gloss}" for text, gloss in entries]
    return lines


def _build(
    stack: ExitStack, settings: dict[str, str]
) -> tuple[ChapterRepository, DocumentRepository, MentionsRepository, SentenceRepository]:
    """The repositories the sweep reads and writes through, in its own session.

    The session is entered on the caller's stack, so it stays open for the whole
    sweep and closes (with the connection pool) when the caller's ``with``
    unwinds — not when this function returns.
    """
    session_factory = SessionFactory(
        uri=settings["NEO4J_URL"],
        user=settings["NEO4J_USER"],
        password=settings["NEO4J_PASSWORD"],
    )
    stack.callback(session_factory.close)
    session = stack.enter_context(session_factory.session())
    return ChapterRepository(session), DocumentRepository(session), MentionsRepository(session), SentenceRepository(session)


def _markup_store(owner: str) -> DocumentStore:
    """The account's document store, which the markup write-back writes chapter files into."""
    return DocumentStoreFactory(base_dir=resolve_document_base_dir()).for_account(owner)


def _refresh_markup(  # pylint: disable=too-many-arguments
    chapter_id: str,
    *,
    owner: str,
    document: Document,
    store: DocumentStore,
    nlp: Language,
    chapter_repo: ChapterRepository,
    mentions_repo: MentionsRepository,
    sentence_repo: SentenceRepository,
) -> None:
    """Rewrite one manuscript chapter's file so its ``data-mentions`` and speaker spans match the verdicts just stamped."""
    chapter = chapter_repo.load(chapter_id, owner)
    if chapter is None:
        return
    mentions = mentions_titles_by_paragraph(document.id, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo)
    names = mentions_repo.token_names(owner, chapter_id=chapter_id)
    speakers = speaker_markup(chapter_id, owner=owner, sentence_repo=sentence_repo)
    write_mentions_markup(store, document, chapter, nlp, mentions=mentions, names=names, speakers=speakers)


def _log_chapter_mentions(
    chapter: Chapter,
    *,
    owner: str,
    mentions_repo: MentionsRepository,
    document: Document,
) -> None:
    """Log each mention (character, chapter title, paragraph index) and the chapter's summary."""
    characters = {c.id: c.title for c in document.chapters if c.category == "Character"}
    counts: dict[str, int] = {}
    for state in mentions_repo.paragraph_states(owner, chapter_id=chapter.id):
        raw_mentions = state.get("mentions")
        mentions: list[str] = [str(character_id) for character_id in raw_mentions] if isinstance(raw_mentions, list) else []
        index = int(state.get("index") or 0)
        for character_id in mentions:
            title = characters.get(character_id, character_id)
            logger.info(
                "Character '%s' mentioned in chapter '%s', paragraph %d",
                title,
                chapter.title,
                index,
            )
            counts[title] = counts.get(title, 0) + 1
    if counts:
        summary = ", ".join(f"'{title}' x {count}" for title, count in sorted(counts.items()))
        logger.info("Chapter '%s' mentions summary: %s", chapter.title, summary)
    else:
        logger.info("Chapter '%s' mentions summary: none", chapter.title)


def _run_dialogue_pass(
    chapter_id: str,
    *,
    owner: str,
    chapter_repo: ChapterRepository,
    sentence_repo: SentenceRepository,
    full: bool,
) -> None:
    """Run the save pipeline's dialogue pass, first clearing the chapter's stamps under ``--full``.

    The pass skips every sentence that already carries a ``dialogue_checked_at``
    stamp, so without the reset a full sweep would leave earlier speaker verdicts alone.
    """
    if full:
        sentence_repo.reset_dialogue(chapter_id, owner=owner)
    evaluate_chapter_dialogue(chapter_id, owner=owner, chapter_repo=chapter_repo, sentence_repo=sentence_repo)


def _resolve_document(document_ref: str, owner: str, document_repo: DocumentRepository) -> str | None:
    """The document id for *document_ref* — an id when it loads, else a title match."""
    document = document_repo.load(document_ref, owner)
    if document is not None:
        return document_ref
    for summary in document_repo.list_all(owner):
        if summary["title"].lower() == document_ref.lower():
            return str(summary["id"])
    return None


def _print_help_with_every_commands_options(parser: argparse.ArgumentParser) -> None:
    """Print the top-level help followed by each subcommand's options."""
    parser.print_help()
    sub = parser._subparsers._group_actions[0]  # type: ignore[union-attr]  # pylint: disable=protected-access
    for name, child in sub.choices.items():  # type: ignore[union-attr]  # pylint: disable=protected-access
        options = _option_summary(child)
        if options:
            print(f"\noptions for '{name}':")
            print("\n".join(options))


def _settings_owner_and_nlp(owner_ref: str) -> tuple[dict[str, str], str, Language] | None:
    """The Neo4j settings, the owner's account id and the spaCy model, or ``None`` once a refusal is printed.

    All three are resolved before a session is opened, so a misconfigured shell or a
    mistyped owner is one ``error:`` line rather than a traceback mid-sweep. The model
    loads last because it is the slowest of the three to fail.
    """
    repo_root = Path(__file__).resolve().parents[3]
    load_dotenv(repo_root / ".env")
    load_dotenv()
    try:
        return neo4j_settings(), account_id_for(owner_ref), load_spacy_model()
    except (MissingConfigurationError, UnknownUserError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:  # pylint: disable=too-many-locals
    """Run the sweep over one document, printing the per-chapter state counts."""
    parser = _build_parser()
    if argv and argv[0] == "help":
        _print_help_with_every_commands_options(parser)
        return 0
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_error:
        code = exit_error.code if isinstance(exit_error.code, int) else 2
        if code == 2:
            # argparse only says which choices exist; say what they are for
            print(_choice_summary(parser), file=sys.stderr)
        return code
    except argparse.ArgumentError as error:
        # a subparser's bad command line surfaces here rather than as an exit
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
        print(_choice_summary(parser), file=sys.stderr)
        return 2

    started = _settings_owner_and_nlp(args.owner)
    if started is None:
        return 1
    settings, owner, nlp = started
    set_usage_store(account_store())
    with ExitStack() as stack:
        chapter_repo, document_repo, mentions_repo, sentence_repo = _build(stack, settings)
        markup_store: DocumentStore | None = None

        document_id = _resolve_document(args.document, owner, document_repo)
        if document_id is None:
            print(f"error: no document '{args.document}' for that account", file=sys.stderr)
            return 1

        document = document_repo.load(document_id, owner)
        assert document is not None

        for chapter in document.chapters:
            states = mentions_repo.paragraph_states(owner, chapter_id=chapter.id)
            counts = {state: sum(1 for row in states if row["state"] == state) for state in (1, 2, 3, 4)}
            before = " ".join(f"state {state} ({_STATE_NAMES[state]}): {counts[state]}" for state in (1, 2, 3, 4))
            print(f"{chapter.title}: {before}")

            if args.full:
                mentions_repo.reset(owner, chapter_id=chapter.id)
            if chapter.category == "Chapter":
                tag_character_names(chapter.id, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo)
                _run_dialogue_pass(chapter.id, owner=owner, chapter_repo=chapter_repo, sentence_repo=sentence_repo, full=args.full)
            evaluate_chapter_tier1(
                chapter.id,
                owner=owner,
                mentions_repo=mentions_repo,
                chapter_repo=chapter_repo,
            )
            evaluate_chapter_tier2(
                chapter.id,
                owner=owner,
                mentions_repo=mentions_repo,
                chapter_repo=chapter_repo,
                nlp=nlp,
                no_ai=args.no_ai,
            )
            if chapter.category == "Chapter":
                if args.no_ai:
                    logger.info("Structured attribution skipped for chapter '%s' (--no-ai)", chapter.title)
                else:
                    evaluate_chapter_structured_attribution(
                        chapter.id,
                        owner=owner,
                        mentions_repo=mentions_repo,
                        chapter_repo=chapter_repo,
                        sentence_repo=sentence_repo,
                        force=args.full,
                    )
                if markup_store is None:
                    markup_store = _markup_store(owner)
                _refresh_markup(
                    chapter.id,
                    owner=owner,
                    document=document,
                    store=markup_store,
                    nlp=nlp,
                    chapter_repo=chapter_repo,
                    mentions_repo=mentions_repo,
                    sentence_repo=sentence_repo,
                )
            _log_chapter_mentions(chapter, owner=owner, mentions_repo=mentions_repo, document=document)

            after_rows = mentions_repo.paragraph_states(owner, chapter_id=chapter.id)
            pending = sum(1 for row in after_rows if row["state"] in (1, 4))
            print(f"{chapter.title}: pending after sweep: {pending}")

        remaining = mentions_repo.paragraph_states(owner, document_id=document_id)
        pending = sum(1 for row in remaining if row["state"] in (1, 4))
        if pending:
            print(f"{pending} paragraph(s) still pending (an LLM outage leaves them for the next sweep)")
        else:
            print("every paragraph's mention verdicts are settled")
        return 0
