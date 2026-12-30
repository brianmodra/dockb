"""Composition root — wires infrastructure to route-level DI globals.

``wire()`` is called once at startup after the ``SessionFactory`` is ready.
``unwire()`` is called at shutdown to tear down all DI globals.
"""

# pylint: disable=invalid-name,global-statement

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import spacy
from dotenv import load_dotenv

from dockb.controllers.admin import set_usage_report_service
from dockb.controllers.ai import set_ai_service, set_pov_service
from dockb.controllers.app_state import set_after_hours_listener
from dockb.controllers.auth import set_auth_service
from dockb.controllers.chapters import set_ch_service
from dockb.controllers.documents import set_doc_service
from dockb.controllers.exports import set_export_service, set_export_template_service
from dockb.controllers.glossary import set_glossary_service
from dockb.controllers.history import set_history_service
from dockb.controllers.imports import set_import_service
from dockb.controllers.mcp_mint import set_mint_issuer, set_mint_secret
from dockb.controllers.mentions import set_mentions_repo
from dockb.controllers.notifications import set_session_context
from dockb.controllers.paragraphs import set_para_service
from dockb.controllers.proofreading import get_proofreading_service, set_proofreading_service
from dockb.controllers.related_paragraphs import set_passage_search
from dockb.controllers.sentences import set_sent_service
from dockb.controllers.utterances import set_utterance_repo
from dockb.controllers.voices import set_voice_analysis
from dockb.controllers.word_notes import set_word_notes_service
from dockb.dialogue_quotes import AccountDialogueQuotes, default_new_document_quotes
from dockb.infrastructure.accounts.store import AccountStore
from dockb.infrastructure.document_store import DocumentStoreFactory
from dockb.infrastructure.email.service import EmailService, EmailSettings
from dockb.infrastructure.history.snapshot_reader import SnapshotReader
from dockb.infrastructure.mcp.prompt_tokens import PromptTokenIssuer
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.infrastructure.neo4j.pooled_session import PooledSession
from dockb.infrastructure.neo4j.unit_of_work_factory import UnitOfWorkFactory
from dockb.infrastructure.oauth.factory import providers_from_env
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.passwords import pepper_from
from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.document_repository import DocumentRepository
from dockb.repositories.mentions_repository import MentionsRepository
from dockb.repositories.paragraph_repository import ParagraphRepository
from dockb.repositories.paragraph_search_repository import ParagraphSearchRepository
from dockb.repositories.passage_repository import PassageRepository
from dockb.repositories.sentence_repository import SentenceRepository
from dockb.repositories.voice_repository import VoiceRepository
from dockb.services.after_hours import AccountAfterHours
from dockb.services.ai_chat import AiChatService
from dockb.services.attribution_scheduler import AfterHoursScheduler
from dockb.services.auth_service import AuthService
from dockb.services.crud_services import ChapterService, DocumentService, ParagraphService, SentenceService
from dockb.services.document_locks import DocumentLocks
from dockb.services.export_service import ExportService
from dockb.services.export_templates import ExportTemplateService
from dockb.services.glossary_service import GlossaryService
from dockb.services.history_service import HistoryService
from dockb.services.import_service import ImportService
from dockb.services.mentions_scheduler import MentionsScheduler
from dockb.services.openai_usage import set_usage_store
from dockb.services.passage_index import PassageIndexer
from dockb.services.passage_search import PassageSearch
from dockb.services.pov_analysis import PovAnalysisService
from dockb.services.proofreading import DEFAULT_LANGUAGE, ProofreadingService
from dockb.services.session_context import SessionContext
from dockb.services.usage_report import UsageReportService
from dockb.services.voice_analysis import VoiceAnalysis
from dockb.services.voice_scoring import VoiceScorer
from dockb.services.word_notes import WordNotesService

_ctx: SessionContext | None = None

_wired_factory: Any | None = None

_attribution_scheduler: AfterHoursScheduler | None = None

_mcp_issuer: PromptTokenIssuer | None = None

_mcp_readers: ManuscriptReaders | None = None

_DOCUMENTS_DIR_NAME = "dockb_chapters_dir"


def set_mcp_issuer(issuer: PromptTokenIssuer | None) -> None:
    """Set the shared MCP prompt-token issuer DI global."""
    global _mcp_issuer  # noqa: PLW0603
    _mcp_issuer = issuer


def get_mcp_issuer() -> PromptTokenIssuer:
    """Return the shared MCP prompt-token issuer, or raise when unset."""
    if _mcp_issuer is None:
        raise RuntimeError("MCP prompt-token issuer is not wired")
    return _mcp_issuer


def set_mcp_readers(readers: ManuscriptReaders | None) -> None:
    """Set (or clear) what the MCP tools read through."""
    global _mcp_readers  # noqa: PLW0603
    _mcp_readers = readers


def get_mcp_readers() -> ManuscriptReaders:
    """Return what the MCP tools read through, or raise when unset."""
    if _mcp_readers is None:
        raise RuntimeError("MCP manuscript readers are not wired")
    return _mcp_readers


def resolve_document_base_dir(base_dir: Path | None = None) -> Path:
    """Return the effective server-owned markdown base directory, provisioning it.

    Defaults to ``cwd/dockb_chapters_dir`` when neither ``DOCKB_CHAPTERS_DIR``
    nor *base_dir* is set. A missing directory is created.

    The base directory is not itself a git repository: each account's directory
    below it is, so that a commit cannot span accounts (``DocumentStore`` owns
    that provisioning). ``SnapshotWriter`` keeps its own separate base directory
    and repository, which is why nothing here depends on this one being a repo.
    """
    if base_dir is not None:
        base = Path(base_dir)
    else:
        configured = os.environ.get("DOCKB_CHAPTERS_DIR")
        if configured:
            base = Path(configured)
        else:
            base = Path.cwd() / _DOCUMENTS_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def _secret_key() -> str:
    """Return the configured secret, loading ``.env`` first.

    ``DOCKB_SECRET_KEY`` is required. It signs session cookies, encrypts OAuth refresh
    tokens and peppers password hashes, so an ephemeral substitute would invalidate all
    three on every restart — locking out every user, not merely degrading a cache. Failing
    to start is the honest response to a missing secret.

    Without a secret there is no way to verify a password either, which is the more
    important reason: the previous fallback existed because a local-mode install signed
    nobody in, so there were no sessions or hashes to invalidate. There is no local mode
    now, so there is no deployment in which nothing is signed.
    """
    repo_root = Path(__file__).resolve().parents[2]
    load_dotenv(repo_root / ".env")
    load_dotenv()
    secret = os.environ.get("DOCKB_SECRET_KEY")
    # Stripped, not merely tested for truth: a whitespace secret is truthy, and would be a
    # weak Fernet key as well as an HMAC key that behaves like an empty one.
    if not secret or not secret.strip():
        raise ValueError(
            "DOCKB_SECRET_KEY must be set: it signs session cookies, encrypts provider "
            "tokens and peppers password hashes. Without it every restart would "
            "invalidate all three."
        )
    return secret


def _build_auth_service(
    account_store: AccountStore,
    secret: str,
) -> AuthService:
    """Build the AuthService around the shared *account_store* and *secret*."""
    return AuthService(
        providers=providers_from_env(),
        pending_store=PendingLoginStore(),
        account_store=account_store,
        signer=SessionSigner(
            secret,
            ttl_hours=int(os.environ.get("DOCKB_SESSION_TTL_MINUTES", "60")) / 60,
        ),
        pepper=pepper_from(secret),
        email_service=EmailService(EmailSettings.from_env()),
    )


def _build_proofreading_service() -> ProofreadingService:
    """Build the proofreading service from the environment.

    The LanguageTool engine starts lazily on the first check, so constructing the
    service costs nothing and keeps a disabled or misconfigured engine from
    blocking startup. Turning it off stays observable: the route answers 503
    rather than pretending the paragraph is clean.
    """
    enabled = os.environ.get("DOCKB_PROOFREADING_ENABLED", "true").strip().lower()
    language = os.environ.get("DOCKB_PROOFREADING_LANGUAGE") or DEFAULT_LANGUAGE
    return ProofreadingService(
        enabled=enabled not in {"0", "false", "no", "off"},
        default_language=language,
    )


def _set_prose_services(nlp: Any, chapter_repo: Any, account_store: AccountStore | None) -> None:
    """Wire the services that check the open chapter's prose."""
    set_proofreading_service(_build_proofreading_service())
    set_pov_service(PovAnalysisService(nlp, chapter_repo, store=account_store) if nlp is not None else None)
    set_word_notes_service(WordNotesService(nlp) if nlp is not None else None)


def _wire_voice_analysis(session: PooledSession, repos: dict[type, Any]) -> VoiceAnalysis:
    """Build the voice analysis that the routes and the after-hours work share."""
    voice_repo = VoiceRepository(session)
    analysis = VoiceAnalysis(
        voice_repo=voice_repo,
        chapter_repo=repos[Chapter],
        sentence_repo=repos[Sentence],
        scorer=VoiceScorer(voice_repo),
    )
    set_voice_analysis(analysis)
    return analysis


def wire(  # pylint: disable=too-many-locals
    session_factory: Any,
    *,
    snapshot_base_dir: Path | None = None,
    document_base_dir: Path | None = None,
    accounts_base_dir: Path | None = None,
) -> SessionContext:
    """Wire repositories, services, and session context to route DI globals.

    Returns the created SessionContext for use by the caller (e.g. startup
    needs it to pass to the JobQueue / DocCache wiring later). Calling ``wire``
    again with the *same* session factory while already wired is a no-op that
    returns the existing context, so a second caller in the same process cannot
    duplicate the schedulers or the shared issuer. A different factory
    re-wires (the previous wiring is replaced, as before this guard existed);
    ``unwire`` returns the module to the unwired state.
    """
    global _ctx, _wired_factory, _attribution_scheduler  # noqa: PLW0603
    if _ctx is not None and session_factory is _wired_factory:
        return _ctx
    _wired_factory = session_factory
    session = PooledSession(session_factory, account_locks=DocumentLocks())

    repos: dict[type, Any] = {
        Document: DocumentRepository(session),
        Chapter: ChapterRepository(session),
        Paragraph: ParagraphRepository(session),
        Sentence: SentenceRepository(session),
    }

    uow_factory = UnitOfWorkFactory(
        repos=repos,
        session_factory=session_factory,
        reconstructor=None,
        session=session,
    )

    document_store_factory = DocumentStoreFactory(base_dir=document_base_dir) if document_base_dir is not None else None
    nlp = spacy.load("en_core_web_sm") if (document_base_dir is not None or snapshot_base_dir is not None) else None
    document_locks = DocumentLocks()
    mentions_scheduler = MentionsScheduler()
    auth_base_dir = accounts_base_dir if accounts_base_dir is not None else document_base_dir
    secret = _secret_key() if auth_base_dir is not None else ""
    account_store = AccountStore(base_dir=auth_base_dir, secret=secret) if auth_base_dir is not None else None
    set_usage_store(account_store)
    _attribution_scheduler = (
        AfterHoursScheduler(may_run=mentions_scheduler.is_idle, store=account_store, after_hours_for=AccountAfterHours(account_store))
        if account_store is not None
        else AfterHoursScheduler(may_run=mentions_scheduler.is_idle)
    )
    set_after_hours_listener(_attribution_scheduler.wake)
    mentions_scheduler.on_idle = _attribution_scheduler.wake
    new_document_quotes = AccountDialogueQuotes(account_store) if account_store is not None else default_new_document_quotes
    ch_svc = ChapterService(
        uow_factory=uow_factory,
        chapter_repo=repos[Chapter],
        document_repo=repos[Document],
        document_store_factory=document_store_factory,
        nlp=nlp,
        mentions_repo=MentionsRepository(session),
        mentions_chapter_repo=repos[Chapter],
        mentions_sentence_repo=repos[Sentence],
        mentions_scheduler=mentions_scheduler,
        attribution_scheduler=_attribution_scheduler,
        document_locks=document_locks,
        pov_analyses=account_store,
        pov_analysis=PovAnalysisService(nlp, repos[Chapter], store=account_store) if nlp is not None else None,
        passage_indexer=PassageIndexer(
            passage_repo=PassageRepository(session), chapter_repo=repos[Chapter], mentions_repo=MentionsRepository(session)
        ),
        voice_analysis=_wire_voice_analysis(session, repos),
    )
    doc_svc = DocumentService(
        uow_factory=uow_factory,
        document_repo=repos[Document],
        document_store_factory=document_store_factory,
        nlp=nlp,
        document_locks=document_locks,
        chapter_service=ch_svc,
        pov_analyses=account_store,
        new_document_quotes=new_document_quotes,
        export_choices=account_store,
    )
    para_svc = ParagraphService(uow_factory=uow_factory, paragraph_repo=repos[Paragraph])
    sent_svc = SentenceService(uow_factory=uow_factory, sentence_repo=repos[Sentence])
    if nlp is not None:
        set_import_service(
            ImportService(
                nlp=nlp,
                document_repo=repos[Document],
                chapter_repo=repos[Chapter],
                uow_factory=uow_factory,
                new_document_quotes=new_document_quotes,
            )
        )

    ctx = SessionContext()
    _ctx = ctx

    set_ai_service(
        AiChatService(
            token_issuer=get_mcp_issuer,
        )
    )
    _set_prose_services(nlp, repos[Chapter], account_store)
    set_doc_service(doc_svc)
    set_ch_service(ch_svc)
    set_para_service(para_svc)
    set_sent_service(sent_svc)
    set_session_context(ctx)
    set_mcp_issuer(PromptTokenIssuer())
    set_passage_search(PassageSearch(PassageRepository(session)))
    set_mcp_readers(
        ManuscriptReaders(
            chapter_repo=repos[Chapter],
            search_repo=ParagraphSearchRepository(session),
            documents=doc_svc,
            chapters=ch_svc,
            utterances=repos[Sentence],
            mentions=MentionsRepository(session),
            passages=PassageSearch(PassageRepository(session)),
        )
    )
    set_mentions_repo(MentionsRepository(session))
    set_utterance_repo(SentenceRepository(session))
    set_mint_issuer(get_mcp_issuer())
    set_mint_secret(os.environ.get("DOCKB_SECRET_KEY"))

    if snapshot_base_dir is not None:
        assert nlp is not None
        reader = SnapshotReader(base_dir=snapshot_base_dir, nlp=nlp)
        history_svc = HistoryService(reader=reader, chapter_repo=repos[Chapter], uow_factory=uow_factory)
        set_history_service(history_svc)

    if account_store is not None:
        auth_service = _build_auth_service(account_store, secret)
        auth_service.forget_ended_sessions()
        set_auth_service(auth_service)
        set_usage_report_service(UsageReportService(account_store))
        set_glossary_service(GlossaryService(account_store, repos[Document], repos[Chapter]))
        export_templates = ExportTemplateService(account_store, repos[Document])
        set_export_template_service(export_templates)
        if document_store_factory is not None:
            set_export_service(ExportService(export_templates, repos[Document], repos[Chapter], ch_svc))
        ch_svc.restore_pending_work(account_store.list_pending_work())

    doc_svc.recover()
    return ctx


def unwire() -> None:
    """Clear all route-level DI globals and release resources."""
    global _ctx, _wired_factory, _attribution_scheduler  # noqa: PLW0603
    set_after_hours_listener(lambda: None)
    if _attribution_scheduler is not None:
        _attribution_scheduler.shutdown()
        _attribution_scheduler = None
    set_usage_store(None)
    proofreading = get_proofreading_service()
    if proofreading is not None:
        proofreading.close()
    set_proofreading_service(None)
    set_word_notes_service(None)
    set_auth_service(None)
    set_usage_report_service(None)
    set_glossary_service(None)
    set_export_template_service(None)
    set_export_service(None)
    set_doc_service(None)
    set_ch_service(None)
    set_para_service(None)
    set_sent_service(None)
    set_session_context(None)
    set_history_service(None)
    set_import_service(None)
    set_mcp_issuer(None)
    set_mcp_readers(None)
    set_mentions_repo(None)
    set_utterance_repo(None)
    set_mint_issuer(None)
    set_mint_secret(None)
    _ctx = None
    _wired_factory = None
