# AGENTS.md — DockB Project Workflow

## Commands

- **"start work"** / **"start-work"** — begin the [Workflow](#workflow) section, from
  A. Understand the request through E. Wrap-up. Do not run any other workflow or skill.
- **"tdd"** / **"TDD"** — begin the [C. Build — the TDD loop](#c-build--the-tdd-loop) section,
  working on the next uncompleted section of the plan breakdown stored at
  `~/.cache/dockb/plan.md`. If that file is missing or stale, ask the user rather than guessing.
- **"wrap up"** / **"wrap-up"** — begin the [E. Wrap-up](#e-wrap-up) section.

## Backend Commands
- RTK: prefix non-interactive bash commands with `rtk` (see `RTK.md`), including every segment of `&&` chains; skip it for shell builtins like `source` and for long-running servers.
- Install dev deps from repo root: `source .venv/bin/activate && rtk pip install -e '.[dev]'`.
- Backend checks: `source .venv/bin/activate && rtk make` — it runs ruff (import sort + lint), mypy, pylint, black, pycycle, and pytest.
- When editing Python code, autofix/format and check via `make`; do not call black or ruff directly.
- Backend dev server: from `src/`, `source ../.venv/bin/activate && python main.py` runs both listeners in one process — the manuscript API on `127.0.0.1:8000` and the MCP endpoint on `127.0.0.1:8001`. To run the API alone with auto-reload, `uvicorn main:app --host 127.0.0.1 --port 8000 --reload` still works via the app's own startup wiring. Requires the `NEO4J_URL`, `NEO4J_USER`, and `NEO4J_PASSWORD` environment variables (`.env` in the repo root, or exported).
- Focused tests: e.g. `rtk pytest tests/dockb/models/test_document.py`.
- Security checks, backend and frontend: `rtk make -j4 -k security` from the repo root — it audits Python and npm dependencies for known vulnerabilities, scans the source with bandit, and scans the git history and the uncommitted files for secrets with gitleaks. Needs `uv`, `npm`, Docker and network access. Plain `make` ends with this scan when the last clean one is a week old, because new vulnerabilities are published against dependencies already in use. A finding fails `make` every time until it is dealt with.
- Integration tests against a real Neo4j: `make test_integration`, which reads the `NEO4J_*` variables from `.env` itself; plain `make` leaves them out.

## Frontend Commands
- Lint: `cd frontend && rtk npm run lint`
- Type-check + build: `cd frontend && rtk npm run build`
- Tests: `cd frontend && rtk npm run test`
- Dev server: `cd frontend && npm run dev` (serves on :3000, proxies /api to :8000)

## Core principles

- **Ask** the user when requirements are unclear or need exploration.
- **Always use Test-Driven Development** (see the Workflow below).
- Never use tools, skills, or any files under `/home/brian-modra/.claude`.
- Prefer **small, focused diffs** and match the patterns of the package you touch.
- For open-ended multi-file searches ("where is X handled?", "how does Y work?"),
  delegate to a subagent (explore/general) instead of searching in the main context;
  return only a concise summary.

## Specification

- `README*.md` files hold the design context and the specification.
- The root [`README.md`](README.md) points to the install command; the whole-project specification lives in [`README.md`](README.md).
- The **relevant** `README*.md` files for any part of the code are the `README*.md` files in the
  same directory as the code, and every parent directory up to the root — and
  likewise for the corresponding test file's directory chain.
- **Read the relevant READMEs before planning or writing/modifying any code or test.**
- **Keep the relevant READMEs up to date** as you add features or fix bugs. Not every directory
  needs one, as long as a README higher in the tree adequately explains the code beneath it. Add
  `README*.md` files where coverage is missing; a directory may hold several named by topic (e.g.
  `README_API.md`, `README_editing.md`). If you restructure a directory tree, re-home the affected
  documentation into new READMEs.

## Workflow

When the user tells you to "start work", that means to start with this workflow.

Follow the following alphabetical steps exactly and each time you move to the next step,
report to the user which step you are working on. If the step contains a numbered list,
then report the letter and the number, e.g. "C.3".

After completing a step, and before moving on to the next, present a short summary
to the user.

Reports and summaries are for information only: continue straight on to the next step or
section without asking for permission. Stop only where a step says to **ask**, or where
you need a decision from the user.

### A. Understand the request

The user may type a prompt directly, point you at a markdown file, or reference a Jira ticket.
Establish what is being built or fixed before planning.

### B. Plan

- Build the plan from the spec and further discussion with the user.
- Break the build into sections according to function, so that each section is small
  and all changes in the section stay in the same logical context.
- **Ask** the user to approve the plan. If not approved, discuss with the user.
- Keep the plan and the breakdown in working memory for this session, and persist it to
  `~/.cache/dockb/plan.md` (keyed by working directory) so a later "tdd" can resume it.
  Do not create a plan document inside the repo.
- **Do not start the build until the user has re-read and approved the plan, including the
  breakdown.** The build may be a single section or a cycle of several sections.

### C. Build — the TDD loop

#### False positive

Following are examples of what is meant by a "False Positive":

- Something that looks like a bug but is not actually a bug
- Pedantic nitpicks that a senior engineer wouldn't call out
- Issues that a linter, typechecker, or compiler would catch (e.g. missing or incorrect imports, type errors,
  broken tests, formatting issues, pedantic style issues like newlines).
  Don't flag these as review findings; the lint/test step in the build already surfaces them.
- Changes in functionality that are likely intentional or are directly related to the broader change

#### How to score issues

- Give an issue a score of 0 if you are not confident about it at all.
  This is a [False positive](#false-positive) that doesn't stand up to light scrutiny.
- Give an issue a score of 1 if you are somewhat confident.
  This might be a real issue, but may also be a false positive.
  Leave it alone; mention it to the user only if notable.
- Give an issue a score of 2 if you are moderately confident.
  It is verified as a real issue, but it might be a nitpick or not happen very often.
  Relative to the rest of the issues, it's not very important.
- Give an issue a score of 3 if you are highly confident.
  You double checked the issue and verified that it is very likely a real issue that
  will be hit in practice. The existing approach in the changes is insufficient. The issue is important
  and will directly impact the code's functionality.
- Give an issue a score of 4 if you are absolutely certain about it.
  After double checking the issue, it was confirmed that it is definitely a real issue
  that will happen frequently in practice. The evidence directly confirms this.

#### How to score security issues

Score a security issue on its impact and on whether an attacker can reach it, not on how often it
would happen in normal use. An exploit is rare until somebody looks for it.

- 0: It is a [False positive](#false-positive), or no untrusted input or account can reach it.
- 1: It is a hardening suggestion with no known way to exploit it.
- 2: It is exploitable only under unlikely conditions, and the impact is small.
- 3: An attacker can plausibly reach it, and it exposes or alters another account's data, exposes a
  secret, runs code, bypasses a check, or costs real money or availability.
- 4: The same as 3, and you have traced the path from the untrusted input to the impact.

If you are unsure whether an attacker can reach a serious issue, trace the path before scoring it.

#### Work through each section of the breakdown, using this sequence:

Follow the following numbered steps exactly and each time you move to the next step,
report to the user which step you are working on, and for which section of the breakdown.
E.g. "Working on step C.4 for section 2."

After completing a step, and before moving on to the next, present a short summary
to the user.

1. **Revisit the specification first.** Review the [Specification](#specification).
   Check for:
   - ambiguity,
   - inconsistency,
   - contradictions,
   - unnecessary repetitions,
   - gaps and unanswered questions,
   - claims that a test could not catch,
   Fix what obviously needs fixing, and **ask** where you need a decision to be made,
   then fix that also.
2. **Skeletons.** Write the class/module skeletons.
3. **Failing tests.** Write the tests; they should fail at this point.
4. **Review.** Note that a misreading of the [Specification](#specification) propagates into
   the skeletons and the tests. In this review step do not look for bugs, style or duplication.
   Read the [Specification](#specification) again and treat the tests with suspicion.
   For each claim in the specification, ask what implementation would satisfy every test in
   this suite and still break this claim?
   Make additional tests as required, and fix tests as required.
   Notify the user about anything you had to fix or add.
5. **Implement.** Write the code so the tests pass.
   Favor readable, self-describing code over compact code or large explanatory comments.
6. **Lint, test, fix.** Run linting and the tests; fix anything that fails.
   Run `source .venv/bin/activate && rtk make` to run all backend tests, linters, and auto-reformatters,
   then run the frontend checks (`rtk npm run lint`, `rtk npm run build`, `rtk npm run test`).
   Run `rtk make -j4 -k security` as well. Fix the findings this section introduced. Report the ones
   that were there before to the user, and do not mix their fixes into this section.
   Never silence a finding without telling the user why it is a false positive.
7. **Code Review**
   a. Find all the unstaged changes and review them in context with the [Specification](#specification).
   b. Do a shallow scan for obvious bugs. Avoid reading extra context beyond the changes.
      This limit does not apply to c-m: follow each changed route, query, tool or IPC channel
      from its untrusted input to its effect, including through code that did not change.
   c. **Injection:** SQL, Cypher, command, git argument, XXE and template injection, path traversal,
      unsafe deserialization (pickle, YAML), `eval`, and XSS (reflected, stored, DOM-based).
   d. **Authentication and sessions:** authentication bypass, privilege escalation, session and token
      flaws, missing throttling, CSRF, and routes left out of the authenticated routers.
   e. **Access between accounts:** every query, route and MCP tool that touches an account's data
      filters by its owner. Each new one has a test that account B is refused account A's data.
   f. **Secrets and cryptography:** hardcoded keys, passwords or tokens, weak algorithms, improper key
      storage, predictable randomness, certificate validation bypasses.
   g. **Data leakage:** manuscript text, prompts, AI replies, personal details or secrets in logs, and
      raw exception text or debug information in API responses.
   h. **AI and MCP:** treat manuscript text, tool results and model output as untrusted. Injected
      instructions must not widen what a tool can read or do, and model output is validated before it
      is stored, rendered or acted on.
   i. **Cost and resource abuse:** size limits on input, rate limits and spending caps on paid model
      calls, timeouts, and unbounded loops, queries, memory or regular expressions.
   j. **Electron and browser:** context isolation, sandboxing, validation of IPC input, limits on
      navigation, new windows and `openExternal`, and the Content Security Policy.
   k. **Dependencies:** each new package is necessary, is the genuine one, is maintained, and is declared
      where it is imported. Review lockfile changes and install scripts.
   l. **Outbound requests and defaults:** SSRF through URLs that a caller influences, listeners on public
      interfaces, permissive CORS or host lists, and checks that let a request through when they fail.
   m. **Races and payments:** checks that can be stale by the time they are acted on, and double spending.
      Payment webhooks verify the signature and handle replayed and duplicate deliveries.
   n. Score each issue found in a-b according to [How to score issues](#how-to-score-issues), and each
      issue found in c-m according to [How to score security issues](#how-to-score-security-issues).
   o. Fix every issue that scored 3 or 4.
      After fixing, tell the user about these and what you did to fix them.
   p. **Ask** the user about any issues that scored 2, whether to fix or not, and if so, how you would fix.
8. **Reflect*** if changes were made to the [Specification](#specification) during steps
   1-7 above, reflect them in the specification by editing the relevant `README*.md` files.

9. **Commit** Git add the unstaged changes, and create a quick summary of the work
   completed in this section and use it as the commit message.
   - This will be limited to one sentence.
   - Use domain words to say what it is for. (Not the mechanism or other details.)
   - Use present tense, verb first, no subject.
   Commit the changes without asking for permission.
   After the commit, continue directly to [D. Loop](#d-loop). Do **not** offer [E. Wrap-up](#e-wrap-up)
   until every section of the breakdown is complete.

### D. Loop

A single build section may contain multiple TDD sections.

If there are multiple sections, and not all sections are completed after C.9, then
start the tdd sequence (C) for the next section immediately, without asking. Do not
mention [E. Wrap-up](#e-wrap-up) while sections remain.
Otherwise, if all sections are complete, proceed to wrap-up (E).

### E. Wrap-up

**Consolidate the specification**

Follow the following numbered steps exactly and each time you move to the next step,
report to the user which step you are working on.

1. Compare the [Specification](#specification) to the code. The code should re-state everything
   that is in the specification, in code rather than in English.
   Remove anything in the READMEs that is adequately re-stated in the code.

2. Executive Summary for each relevant `README*.md` file touched in this work:
   (An executive summary will use simple language, to the point, aimed at someone who is not familiar with the work.
   It will describe the reason for the document and what it achieves.
   It should be no more than two paragraphs.
   It will come under a heading "Executive Summary", and will be at the top of the file.)
   Read the entire file, and generate a new summary.
   If the file already has an "Executive Summary" section — wherever it sits in the file —
   replace it, and place the new one at the top.

3. Check that all environment variables added in this work are included in .env.example.
   Add them if they are missing, with simple explanations.

4. Security review of the whole work: review all the commits that are not yet pushed, together with any
   uncommitted wrap-up changes, as one change against C.7 c-m. Look for problems that no single section
   shows, such as a route added in one section and the check it needs left out of another.
   Run `rtk make -j4 -k security`. Score, fix and ask as in C.7 n-p. After a fix, repeat C.6.
   Do not push while an issue introduced by this work that scored 3 or 4 is unfixed.

5. Commit any wrap-up changes and push all the commits to git, without asking for permission.
   Tell the user what was pushed.
