"""Load test: many writers opening and saving chapters at once.

Starts the real server in a process of its own, on temporary directories, and sends it
HTTP requests from one thread per writer. It reports how long each kind of request took,
and then checks that every writer's last save is in the database with nobody else's text.

    python scripts/load_test.py --neo4j-url bolt://127.0.0.1:7699 --writers 1 10 40

Run it on a throwaway Neo4j that has the migrations applied. It refuses a database that
already holds documents, and deletes its own when it finishes.
"""

import argparse
import os
import random
import secrets
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import httpx

_REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
_WRITER_HEADER = "x-load-test-writer"
_SHARE_OF_SAVES = 0.3
_PARAGRAPHS = 25
_PARAGRAPH = (
    "Mara counted the lanterns along the harbour wall and found one missing. "
    '"Somebody has been here," she said, and Tobias looked at the wet stones. '
    "The tide had turned an hour ago, and the boats were already pulling at their ropes."
)


@dataclass
class Writer:
    """One simulated writer, with a document of their own."""

    name: str
    document_id: str
    chapter_id: str
    saves: int = 0


@dataclass
class Results:
    """What the writers measured, by kind of request."""

    seconds: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    errors: Counter[str] = field(default_factory=Counter)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def record(self, kind: str, seconds: float, response: httpx.Response) -> None:
        """Add one request, as a time when it succeeded and as an error when it did not."""
        with self.lock:
            if response.is_success:
                self.seconds[kind].append(seconds)
            else:
                self.errors[f"{kind} {response.status_code}"] += 1


def serve(port: int, neo4j_url: str, base_dir: Path) -> None:
    """Run the server, taking the writer's account from a header instead of a session."""
    # The server module imports are here because only the child process has the source on its path.
    import uvicorn  # pylint: disable=import-outside-toplevel
    from fastapi import Request  # pylint: disable=import-outside-toplevel

    from dockb.app_factory import create_app  # pylint: disable=import-outside-toplevel
    from dockb.composition import unwire, wire  # pylint: disable=import-outside-toplevel
    from dockb.controllers.auth import get_current_user, get_owner  # pylint: disable=import-outside-toplevel
    from dockb.controllers.notifications import get_session_context  # pylint: disable=import-outside-toplevel
    from dockb.infrastructure.neo4j.session_factory import SessionFactory  # pylint: disable=import-outside-toplevel

    def writer(request: Request) -> str:
        return request.headers[_WRITER_HEADER]

    app = create_app()
    app.dependency_overrides[get_current_user] = writer
    app.dependency_overrides[get_owner] = writer
    app.dependency_overrides[get_session_context] = lambda: None
    factory = SessionFactory(neo4j_url, user=os.environ["NEO4J_USER"], password=os.environ["NEO4J_PASSWORD"])
    wire(factory, document_base_dir=base_dir, accounts_base_dir=base_dir)
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        unwire()
        factory.close()


def server_environment(source: Path) -> dict[str, str]:
    """The environment of the server, which must not reach OpenAI or the user's git setup."""
    return {
        **os.environ,
        "PYTHONPATH": str(source),
        # An empty value, because the server loads any variable that is absent from `.env`.
        "OPENAI_API_KEY": "",
        "DOCKB_SECRET_KEY": secrets.token_hex(32),
        "NEO4J_USER": (os.environ.get("LOAD_TEST_NEO4J_USER") or "neo4j"),
        "NEO4J_PASSWORD": (os.environ.get("LOAD_TEST_NEO4J_PASSWORD") or "none"),
        "GIT_AUTHOR_NAME": "Load test",
        "GIT_AUTHOR_EMAIL": "load-test@example.com",
        "GIT_COMMITTER_NAME": "Load test",
        "GIT_COMMITTER_EMAIL": "load-test@example.com",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "commit.gpgsign",
        "GIT_CONFIG_VALUE_0": "false",
    }


def refuse_a_database_in_use(neo4j_url: str) -> None:
    """Exit when the database holds any document, because it may be somebody's manuscript."""
    from neo4j import GraphDatabase  # pylint: disable=import-outside-toplevel

    auth = ((os.environ.get("LOAD_TEST_NEO4J_USER") or "neo4j"), (os.environ.get("LOAD_TEST_NEO4J_PASSWORD") or "none"))
    with GraphDatabase.driver(neo4j_url, auth=auth) as driver, driver.session() as session:
        if session.run("MATCH (d:Document) RETURN count(d) AS documents").single(strict=True)["documents"]:
            sys.exit(f"{neo4j_url} already holds documents. Use an empty, throwaway database.")


def free_port() -> int:
    """A port nothing is listening on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_until_ready(client: httpx.Client, server: subprocess.Popen[bytes]) -> None:
    """Wait for the server to answer."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if server.poll() is not None:
            sys.exit("The server stopped while starting.")
        try:
            client.get("/api/documents", headers={_WRITER_HEADER: "nobody"}).raise_for_status()
            return
        except httpx.TransportError:
            time.sleep(0.2)
    sys.exit("The server did not start within a minute.")


def marker(writer: Writer, save: int) -> str:
    """The sentence that identifies one save of one writer."""
    return f"Saved by {writer.name} number {save}."


def chapter_text(writer: Writer) -> str:
    """The chapter as the writer saves it now."""
    paragraphs = [_PARAGRAPH] * _PARAGRAPHS
    paragraphs[writer.saves % _PARAGRAPHS] += " " + marker(writer, writer.saves)
    return "\n\n".join(paragraphs)


def save(client: httpx.Client, writer: Writer) -> httpx.Response:
    """Save the writer's chapter with one sentence changed."""
    writer.saves += 1
    return client.put(
        f"/api/chapters/{writer.chapter_id}/document",
        json={"content": chapter_text(writer)},
        headers={_WRITER_HEADER: writer.name},
    )


def create_writer(client: httpx.Client, name: str) -> Writer:
    """Give a new writer a document with one saved chapter."""
    headers = {_WRITER_HEADER: name}
    writer = Writer(name, f"document-{name}", f"chapter-{name}")
    client.post(
        "/api/documents", json={"attrs": {"id": writer.document_id, "title": f"Book of {name}", "author": name}}, headers=headers
    ).raise_for_status()
    client.post(
        "/api/chapters",
        json={"attrs": {"id": writer.chapter_id, "title": "Opening"}, "relations": {"document_id": writer.document_id}},
        headers=headers,
    ).raise_for_status()
    save(client, writer).raise_for_status()
    return writer


def write_until(deadline: float, client: httpx.Client, writer: Writer, results: Results) -> None:
    """Open chapters and save them, without pausing, until *deadline*."""
    headers = {_WRITER_HEADER: writer.name}
    choices = random.Random(writer.name)
    while time.monotonic() < deadline:
        started = time.monotonic()
        if choices.random() < _SHARE_OF_SAVES:
            response = save(client, writer)
            results.record("save chapter", time.monotonic() - started, response)
        else:
            response = client.get("/api/chapters", params={"document": writer.document_id}, headers=headers)
            results.record("list chapters", time.monotonic() - started, response)
            started = time.monotonic()
            response = client.get(f"/api/chapters/{writer.chapter_id}", headers=headers)
            results.record("open chapter", time.monotonic() - started, response)


def wrong_chapters(client: httpx.Client, writers: list[Writer]) -> list[str]:
    """Name the writers whose chapter in the database is not the one they saved last."""
    wrong = []
    for writer in writers:
        chapter = client.get(f"/api/chapters/{writer.chapter_id}", headers={_WRITER_HEADER: writer.name}).text
        if marker(writer, writer.saves) not in chapter or chapter.count("Saved by ") != chapter.count(f"Saved by {writer.name} "):
            wrong.append(writer.name)
    return wrong


def report(writer_count: int, elapsed: float, results: Results, wrong: list[str]) -> None:
    """Print one line for each kind of request."""
    total = sum(len(seconds) for seconds in results.seconds.values())
    print(f"\n{writer_count} writers: {total / elapsed:.1f} requests a second")
    for kind, seconds in sorted(results.seconds.items()):
        ordered = sorted(seconds)
        slowest_in_twenty = ordered[int(len(ordered) * 0.95)]
        print(f"  {kind:14} {len(seconds):6} requests   median {statistics.median(ordered):.3f} s   95% within {slowest_in_twenty:.3f} s")
    print(f"  errors: {dict(results.errors) or 'none'}   last saves missing or mixed: {wrong or 'none'}")


def measure(client: httpx.Client, writer_count: int, seconds: float) -> bool:
    """Run *writer_count* writers for *seconds*, and return whether every save was right."""
    with ThreadPoolExecutor(writer_count) as pool:
        names = [f"w{writer_count}x{number}x" for number in range(writer_count)]
        writers = list(pool.map(lambda name: create_writer(client, name), names))
        results = Results()
        started = time.monotonic()
        for running in [pool.submit(write_until, started + seconds, client, writer, results) for writer in writers]:
            running.result()
        elapsed = time.monotonic() - started
        wrong = wrong_chapters(client, writers)
        report(writer_count, elapsed, results, wrong)
        for writer in writers:
            client.delete(f"/api/documents/{writer.document_id}", headers={_WRITER_HEADER: writer.name}).raise_for_status()
    return not wrong and not results.errors


def main() -> None:
    """Parse the arguments and run the load test, or the server it measures."""
    parser = argparse.ArgumentParser(description="Measure many writers opening and saving chapters at once.")
    parser.add_argument("--neo4j-url", required=True, help="an empty, throwaway Neo4j with the migrations applied")
    parser.add_argument("--writers", type=int, nargs="+", default=[1, 10, 40])
    parser.add_argument("--seconds", type=float, default=12, help="how long to measure each number of writers")
    parser.add_argument("--source", type=Path, default=_REPOSITORY_ROOT / "src", help="the source tree to measure")
    parser.add_argument("--serve", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--base-dir", type=Path, help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    if arguments.serve:
        serve(arguments.serve, arguments.neo4j_url, arguments.base_dir)
        return

    refuse_a_database_in_use(arguments.neo4j_url)
    port = free_port()
    with tempfile.TemporaryDirectory() as directory:
        command = [sys.executable, __file__, "--serve", str(port), "--neo4j-url", arguments.neo4j_url, "--base-dir", directory]
        with subprocess.Popen(command, env=server_environment(arguments.source), cwd=directory) as server:
            limits = httpx.Limits(max_connections=None)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=120, limits=limits, trust_env=False) as client:
                    wait_until_ready(client, server)
                    passed = all([measure(client, count, arguments.seconds) for count in arguments.writers])
            finally:
                server.terminate()
                server.wait(timeout=30)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
