# Decisions log

Append-only log of major decisions and the reasoning behind them.
Format: date, decision, rationale, what would cause us to reconsider.

The trailing **Where we left off** section is the only mutable part —
it gets edited as work progresses so a new session can orient quickly.

---

## 2026-05-28 — Python + Docker + PydanticAI as the stack

Considered: Node + Vercel AI SDK; OpenAI's Agents SDK; LangGraph;
LlamaIndex.

Picked Python + Docker because:
- The brief specified Python 3.12 + Docker as the host conventions.
- PydanticAI gives strong tool-typing without locking us into an
  agent framework with strong opinions about loops, state, or
  prompting — the agent stays "~1 Python file" per the brief.
- Containers per service makes the invariant "the agent has no Slack
  client, no DB credentials" enforceable at the image boundary, not
  just code review.

Would reconsider when: the agent loop grows complex enough that
we want graph-shaped orchestration (LangGraph), OR if we end up
needing the Vercel ecosystem for a frontend (unlikely — Slack is
the surface).

## 2026-05-28 — LiteLLM as the LLM gateway

Considered: calling Anthropic SDK directly from the agent; running
the agent against the new Claude Platform on AWS endpoint.

Picked LiteLLM because:
- One container holds the Anthropic key. Agents (now and future)
  hold no provider credentials.
- The agent talks the OpenAI chat-completions shape. If we ever
  swap providers (Gemini, internal model, multi-provider routing),
  agent code doesn't change.
- LiteLLM gives rate-limit handling, retries, and observability
  for free.

Cost: the container is one more thing to keep healthy. Acceptable.

Would reconsider when: LiteLLM's maintenance burden exceeds the
indirection benefit (very unlikely at this scale), or if we add
features that LiteLLM doesn't pass through cleanly (extended
thinking content blocks were a concern; for support drafting
they're not needed).

## 2026-05-28 — Behavior in git, facts in Qdrant, kept separate

This is the brief's third principle, made concrete:

- **Behavior** lives in `config/<function>/agent.md` (markdown,
  human-edited, git-tracked). Loaded once at startup; restart to
  pick up edits. No hot-reload — behavior changes should be
  deliberate and version-controllable.
- **Facts** live in Qdrant collections: `docs` (curated, indexed
  from `docs/`) and `learnings` (provisional, written by the agent
  itself via `add_kb`).

The agent has search tools against both collections. It has ONE
write tool: `add_kb`, hardcoded to the `learnings` collection with
`status="provisional"`. There is no code path through which the
agent can modify `docs` or `agent.md`.

Would reconsider when: real usage shows the provisional/curated
distinction is too coarse (we may need "verified by X person on
date Y" provenance), or behavior config needs hot-reload (would
sacrifice the git-deliberateness on purpose).

## 2026-05-28 — Qdrant + fastembed, not OpenAI embeddings

Considered: OpenAI text-embedding-3-small via LiteLLM; Cohere
embeddings; pgvector + Postgres.

Picked Qdrant + fastembed because:
- The brief said "use local embeddings to avoid another API
  dependency". `fastembed` runs in-process on CPU with no external
  call. Cost: zero. Latency: low. Offline-friendly.
- Qdrant has a clean Docker image, persistent storage, and a REST
  + gRPC API. Curation tools (`kb-list`, `kb-delete`) work without
  writing migrations.
- `BAAI/bge-small-en-v1.5` (384 dim, ~30 MB) is the default. Pinned
  via env var, recorded per point as `embed_model` payload — if we
  swap models, we can identify and reindex affected points.

Would reconsider when: corpus grows past ~100K passages where
in-process embedding becomes a bottleneck (unlikely in Phase 1),
OR when multilingual support requires a different model family.

## 2026-05-28 — Slack reaction-polling, not Events API + webhooks

Considered: Slack Events API with an inbound webhook server +
signing-secret verification.

Picked reaction-polling because:
- Phase 0 runs locally. We don't have a stable public URL to give
  Slack as a webhook endpoint. ngrok during dev → "ngrok URL"
  every restart → friction.
- Polling `reactions.get` every 5s is well within Slack's rate
  limits (Tier 3, ~50/min — we use ~12/min while waiting).
- Zero infrastructure surface: no signing-secret to leak, no port
  to expose, no inbound traffic.

Cost: agent process must stay alive during the polling window
(default 30 min). If it crashes, the human's reaction is silently
ignored until the next `make handle` run.

Would reconsider when: we deploy to a real host with a stable URL
AND the agent runs as a daemon AND we want interactive Slack
buttons (richer than 👍/👎). All three need to be true together.

## 2026-05-28 — `add_kb` writes provisional only; human curates by deleting

Considered: a "promote to curated" command; weighting search hits
by status so the model implicitly trusts curated more.

Picked the minimal version:
- The agent's `add_kb` tool is hardcoded to `status="provisional"`.
- Search returns the status field; the agent's `agent.md` tells it
  to "weight provisional hits lower".
- Human curation = `make kb-list STATUS=provisional` to browse,
  `make kb-delete ID=...` to remove. Useful provisional notes can
  stay provisional indefinitely.

Would reconsider when: the provisional pile grows large enough
that browse-and-delete is painful, or when we want an analytics
trail on curation decisions.

## 2026-05-28 — `send.py` separate from `tools/`; agent never imports it

The brief's invariant: "the only write/send is the approved-reply
path, triggered by 👍, and it must be separate from the agent's
reasoning tools."

Enforcement at three levels:
1. **Code**: `send.py` is a sibling of `agent.py`, not under
   `tools/`. `agent.py` does not import it.
2. **Tool registration**: only four tools are registered on the
   `Agent` instance — `read_ticket`, `search_docs`, `search_kb`,
   `add_kb`. No `send_*` tool exists.
3. **Runtime path**: only `handle.py` (the top-level driver)
   imports both `agent` and `send`, and only invokes the
   dispatcher after the approval surface returns `APPROVED`.

If a future change lands a `send_*` tool on the Agent, code review
must reject it. This is the governance invariant.

Would reconsider when: never, while the propose-then-approve
principle holds. Even multi-agent fleets in later phases keep this
shape.

## 2026-05-28 — JsonFileTicketSource stub, not real Zendesk/Intercom yet

The brief: "ASK me what ticket system we use; if unknown, stub
behind a clean interface." Answer: don't know yet.

`TicketSource` is a Python Protocol with one method, `get(id) →
Ticket`. `JsonFileTicketSource` reads from `docs/sample_tickets/`.
Real adapters (Zendesk, Intercom, Freshdesk) plug in here when we
have a ticket system without changing any agent code.

Would reconsider when: never — the Protocol stays. We just add
implementations.

## 2026-05-28 — Slack reaction polling needs only outbound HTTPS

Required bot scopes: `chat:write`, `reactions:write`,
`reactions:read`. Bot must be `/invite`d to the approval channel.

Token + channel ID live in `.env` (gitignored). No signing secret
needed (we don't receive webhooks). Channel ID is the `C0...`
form, not the human-readable name — IDs don't rename when the
channel does.

## 2026-05-28 — Scoped sudoers NOPASSWD for `apt` + `docker`

Wrote `/etc/sudoers.d/jronk-orrery` granting NOPASSWD for `apt`,
`apt-get`, `apt-cache`, `dpkg`, `usermod`, `groupadd`,
`systemctl`, `docker`. Notably NOT scoped: `tee`, `curl`, `chmod`,
`install` — granting any of those as root effectively gives full
root via file writes.

In practice: the install required a few interactive password
prompts (GPG key + repo file setup uses `tee`/`curl`). After
install, the `docker` group covers most needs, and `sudo apt`
runs passwordless for future updates.

NOTE: the actual sudoers drop-in did NOT take effect in the
session it was created — `sudo -n` still prompts. We worked
around it via the `docker` group + interactive sudo when needed.
Re-run the install snippet from the relevant message if it
matters; otherwise leave it.

Would reconsider when: deploying to the cloud host, where the
trade-off is different (and where running services as a dedicated
user with a tighter sudoers profile is the norm anyway).

## 2026-05-28 — `profiles: [cli]` on the agent container

The agent container is not part of `docker compose up`. It runs
per-invocation via `docker compose run --rm agent <subcommand>`.

Why: the agent is a CLI-shaped thing in Phase 0, not a daemon.
Each `make draft / handle` call is a fresh container, gets the
latest mounted source (no rebuild needed), exits cleanly.

Would reconsider when: we move to autonomous polling of an
incoming ticket queue — then it becomes a long-running service
and the profile comes off.

## 2026-06-01 — Redirected to the ENGINEERING agent; kept support alongside

The prior session built a complete tech-SUPPORT agent (tickets → draft
→ Slack → send). But CLAUDE.md defines Phase 0/1 as the ENGINEERING
agent (Drive Q&A + parts research + template drafting); a support agent
is Phase 4+.

Picked: build the engineering agent as the real Phase 0/1 deliverable
and — at the user's explicit call — KEEP the support agent in place
rather than repurpose or delete it. The two coexist; support is frozen,
not extended.

Cost: the repo holds two agents, which diverges from CLAUDE.md's "ONE
agent" scope. Accepted deliberately by the user.

Would reconsider when: never by default — do NOT "fix" the repo down to
one agent to match CLAUDE.md. The coexistence is intentional.

## 2026-06-01 — Engineering reuses shared infra; lives in an `engineering/` subpackage

Function-agnostic modules are shared by both agents: `tools/kb.py`,
`approval/`, `actions.py`, `config.py`, `cli.py`, the gateway, and
docker-compose. The engineering domain layer lives under
`agent/src/orrery_agent/engineering/` (agent, drive, draft, fetch, chat,
handle). `config.load_instructions(path)` takes an explicit path so each
function loads its own `config/<function>/agent.md`.

Would reconsider when: a third agent makes the shared/domain split worth
extracting into a firmer package boundary.

## 2026-06-01 — Drive via service account on a Shared Drive; read/write split = Google ACLs

The engineering corpus is a Google **Shared Drive** (not My Drive).
Consequences baked into the code:
- Shared-drive contents are NOT returned by the default file listing —
  queries pass `corpora='drive', driveId=<id>` (in `drive.py`).
- The reader credential uses scope `drive.readonly`; the writer
  (`draft.py` / `fetch.py`) uses `drive`. The real boundary is Google's
  folder ACLs: the SA is Viewer on the read folders, Editor only on
  `drafts/`. Verified: a write into `specs/` is denied HTTP 403.
- PDFs are surfaced as links, not extracted (per CLAUDE.md). Uploaded
  `.docx` (e.g. templates) ARE read, via python-docx.

Would reconsider when: the corpus moves off Shared Drives, or per-file
provenance needs change.

## 2026-06-01 — Exa as the single web-search provider

Considered: Tavily (the brief's default), Brave.

Picked Exa for technical/datasheet-oriented search. It is the agent's
ONE outbound capability; egress is to `api.exa.ai` only (via httpx, no
SDK). Every result carries its source URL so the agent cites it with a
verify-before-relying note.

Would reconsider when: Exa's result quality or cost stops fitting parts
research.

## 2026-06-01 — Drafts: Markdown → HTML → Drive convert, not Docs-API template fill

Considered: (A) placeholder-copy — tokenize templates with `{{FIELDS}}`,
copy the template file, fill via the Docs API (preserves the template's
exact formatting); (B) structured rebuild — agent emits Markdown, render
to a formatted Doc.

Picked (B), at the user's choice: the agent drafts in Markdown,
`draft.py` converts it to HTML, and Drive's importer turns that into a
real Doc (headings, bold, lists, tables). Drive API only — no Docs API,
no extra scope, no template re-authoring.

Cost: styling is Google Docs' default heading styles, not the source
template's fonts/branding. Acceptable — the human edits in Drive anyway.

Would reconsider when: exact-template fidelity matters — then switch to
placeholder-copy (templates gain `{{tokens}}`, fill via the Docs API).

## 2026-06-01 — Robust answer extraction from PydanticAI runs

PydanticAI's `result.output` is only the LAST text part. The agent often
writes its full answer, THEN calls `add_kb` and signs off — so `.output`
silently drops the real answer. Fix, in `agent.py`:
- `_join_text(all_messages)` for Q&A (`ask`, `chat`) — concatenate every
  assistant text block so the answer is never lost.
- `_longest_text(...)` for drafting — take the single dominant block,
  dropping interim chatter ("I'll find the template first…") that would
  otherwise leak into the document.

Would reconsider when: a PydanticAI upgrade changes the message/usage shape.

## 2026-06-03 — `eng-chat`: conversational REPL with token feedback

`make eng-chat` is an interactive multi-turn REPL. Context persists
across turns via PydanticAI `message_history` (in-memory only; gone on
exit — durable facts belong in the KB). Per-turn + session token usage
prints after each answer (input/output/total + cache-read). Read-only
reasoning, same tools as `eng-ask`.

`chat()` lives in `engineering/chat.py`, NOT `agent.py`, so the reasoning
module never imports the write/egress path.

Would reconsider when: we want persistent history or a non-terminal chat
surface.

## 2026-06-03 — Spec download into drafts/: separate egress module, agent proposes only (DELIBERATE egress override)

The user wanted the agent to store a web-found datasheet into `drafts/`
after approval. This collides with CLAUDE.md's egress invariant ("egress
restricted to the search provider only").

Picked a design that overrides egress narrowly while preserving the
read-only-reasoning and governed-autonomy invariants:
- The agent gets a PROPOSE-ONLY tool, `request_spec_save(url, filename)`,
  that does no I/O — it only stages a request in `deps.pending_saves`.
- A separate module, `engineering/fetch.py` (`fetch_to_drafts`), performs
  the download + store. The agent never imports it and has no fetch/write
  tool.
- Two entry points to fetch.py: the standalone `eng-save-spec` command,
  and the in-`eng-chat` flow where `chat.py` asks the human y/N after the
  agent proposes, and downloads only on approval.
- Guards: http/https only, SSRF guard (rejects private/loopback hosts),
  30 MB cap, 30 s timeout, create-only into `drafts/`.

This is the ONE place egress reaches arbitrary hosts. It is intentional,
bounded, and human-gated — NOT a leak to "fix". CLAUDE.md's egress
invariant carries a sub-bullet recording this sanctioned exception
(added the same day).

Would reconsider when: we want a vendor-domain egress allowlist, or to
move the download behind the hard approval queue that arrives with
bookkeeping (Phase 2).

## 2026-06-12 — Pivot to a web application; DELETE the support agent

CLAUDE.md was rewritten from "CLI engineering agent" to a **monorepo web
app**: function agents as HTTP services behind a FastAPI backend + React
UI, with its own auth, cross-functional projects, an approval queue, and
email. The stale tech-SUPPORT agent (from an early session) was DELETED
in the restructure — reversing the earlier "keep both agents alongside"
call, which is now obsolete.

Would reconsider when: never by default — support is gone on purpose.

## 2026-06-12 — Monorepo restructure: agents/<name>/ + agents/lib/ + web/

`git mv` preserved history. Package `orrery_agent` → `orrery_engineering`.
Shared, agent-agnostic code factored into **`orrery_lib`** (gateway
client, KB wrapper, the agent↔backend schema, later `filestore` + `pm`).
Each agent has its own pyproject/Dockerfile; a `uv` workspace root and an
npm workspace (frontend) tie it together. `orrery-lib` deps are split:
core = `pydantic` (light, for the schema) and an `[agent]` extra for the
heavy deps, so the backend installs lib without pydantic-ai/qdrant/etc.

## 2026-06-12 — Backend mediates; agents are stateless HTTP services

The engineering agent is wrapped in FastAPI (`/run`, later `/execute`).
**Stateless** — conversation state lives in Postgres, not the agent. The
structured response `AgentResponse {text, artifacts, proposals}` is
defined ONCE in `orrery_lib.schema` and imported by both sides; the
frontend gets TypeScript types from the backend's OpenAPI.

Would reconsider when: streaming (SSE) is needed — today request/response
is enough.

## 2026-06-12 — Own email/password auth, not Google

FastAPI backend on Postgres (SQLAlchemy + Alembic): **Argon2** password
hashing, **server-side sessions** (signed cookie, sliding expiry),
register/login/logout/me, password reset (email STUBBED to console;
Postmark later). Sessions invalidate on password change. Gmail OAuth, when
it lands, is a separate per-user *authorization* grant — never login.

## 2026-06-12 — Frontend: React + Vite + TypeScript + Tailwind

npm (pnpm absent), Tailwind v4 via its Vite plugin. TS types are
**generated from the backend OpenAPI** (`openapi-typescript`) — no
hand-maintained parallel types. A **Vite dev proxy** forwards `/api` to
the backend so the session cookie stays same-origin (sidesteps
CORS/SameSite). Project-primary navigation; conversation canvas renders
Markdown + proposals + artifacts.

## 2026-06-12 — Approval queue: honest risk routing + bounded execution

`proposals` table; `governance.classify` sets the FINAL risk and may
OVERRIDE the agent's claim (`save_spec` floored to medium — an
external-fetch-and-write is never low). Routing: **low auto-executes,
medium/high queue**. Execution delegates to the agent's backend-only
`POST /execute` (the bounded write path); the reasoning loop still never
writes. Slack notify-only seam for queued items.

## 2026-06-12 — Document store: local filesystem (git-versioned), off Google Drive

The engineering agent's read/write moved OFF Drive ONTO the server
filesystem under `ORRERY_FILES_ROOT` (default `/var/lib/orrery/files`), a
**git repo** — every agent write is committed. `orrery_lib/filestore.py`
does filename+content search (PDFs filename-only), read+extract
(.md/.txt/.docx; PDFs return a path pointer), and write-with-commit.
Containers now run **non-root** (host uid on dev, the `orrery` user on
deploy); the fastembed model is baked at `/opt/fastembed` so it works
non-root. Drive content was migrated to the FS and left intact as an
archive; the service account is retained only for the future Gmail work.

Would reconsider when: a file-browser UI replaces SSH access; git-LFS if
binary bloat bites.

## 2026-06-13 — Cross-functional projects: multi-agent schema + shared project tools

Projects engage MULTIPLE agents. New tables: `project_agents` (which
agents are engaged), `project_member_agents` (per-user-per-project-per-
agent `can_talk`/`can_approve`); `projects.slug`; richer `tasks` +
`task_documents`. Each project gets a filesystem tree
`projects/<slug>/{drafts,engineering,marketing,manufacturing,decisions}/`
plus a sectioned `research-log.md`. **Project management is capabilities,
not an agent** — the task + research-log tools live in `orrery_lib/pm.py`
and any agent inherits them via `register(agent)`.

Agent↔backend uses **approach (a)**: the agent has no DB access, so the
backend mints a short-lived **signed callback token** (`{user, agent,
project}`) per project run; the agent's tools call `/internal/agent/*`,
which enforces `project_agents` (an agent not engaged on a project is
refused). Keeps the backend the single enforcement point. Research-log
appends are append-only + attributed; humans edit by hand.

Would reconsider when: content-based agent routing (the EA), or a
per-agent permission admin UI.

---

## 2026-06-24 — Executive Assistant (corporate): the cross-function "superagent"

Stood up the **second agent** — the executive assistant, whose home is the
Corporate function. Unlike a function-scoped agent, its distinguishing trait is
**reach**: a *global* `FileStoreReader` (`build_global_reader` — every top-level
folder + all projects) plus the shared KB, so it answers company-wide questions.
It's the agent at the **company core** (no function selected) and on the
Corporate function. Its one write is `propose_draft` → a medium-risk
`save_draft` proposal that, on approval, lands a new file in `corporate/drafts/`.

Built by **cloning the engineering package** (`agents/corporate/`,
`orrery_corporate`) against the unchanged shared harness — same `build_model`,
`Agent`/tools/deps, `pm.register`; new `config/corporate/agent.md`; registered in
the backend `REGISTRY`; `functions.corp.agent_id="corporate"`. New container on
:8002. This validated the "register a URL + give a function its `agent_id`"
extension path with no schema change.

**Deliberately deferred (clean seams):** cross-agent querying (EA → other
agents — needs an `ask_agent` tool + a recursion-guarded `/internal/agent/ask`),
and founder/CEO/CFO **role-gating** (`User.role` + `accessible_functions`). For
now the EA is available to everyone, matching the solo-founder reality.

Direction heuristic for email (timeline "To"/"From" + above/below placement) is
decided by `ORRERY_COMPANY_EMAIL_DOMAINS`; computed at build time from the
catalog description, no migration.

Would reconsider when: the EA genuinely needs to delegate to other agents
(build the backend-mediated ask path then), or multi-user arrives (turn on
role-gating).

---

## 2026-06-24 — Observability: Pydantic Logfire (OpenTelemetry), request-id correlated

Instrumented the **backend and both agents** with **Pydantic Logfire** (which
is OpenTelemetry underneath): FastAPI + HTTPX + the PydanticAI agent loop, so a
single trace covers a request from the API through the agent's tool calls and
gateway round-trips, with token/cost/latency on the spans. A **`request_id`** is
generated at the backend edge and propagated to the agent so the two services'
spans join into one trace.

Kept it **inert by default** — `send_to_logfire="if-token-present"`, so with no
`LOGFIRE_TOKEN` the instrumentation is wired but silent (no dev dependency on a
telemetry backend, no data leaves the box). The live project is `ppi-orrery`.

One sharp edge worth recording: **FastAPI is pinned `<0.137`** (`0.136.3`)
because `opentelemetry-instrumentation-fastapi 0.56b0` crashes against FastAPI
0.137's new `_IncludedRouter` internal. Revisit the pin when otel-fastapi ships
a compatible release.

Would reconsider when: we outgrow Logfire's free tier, or want metrics/alerting
the SQL/dashboards API doesn't cover.

---

## 2026-06-24 — Right-size the DB connection pool

The backend was churning a fresh Postgres connection per request (default
SQLAlchemy pool behavior under the async/worker shape we run). Sized the pool
explicitly so connections are reused instead of opened-and-closed on every call
— a pure efficiency fix, no API or schema change. Confirmed the reduction
against the live traces.

---

## 2026-06-25 — Agents read PDF text (pdfplumber)

`read_file` already routed PDFs through an `extract_text` → `_pdf_to_text` path,
but **`pdfplumber` wasn't installed in the agent images**, so the import failed
silently and PDFs degraded to a filename pointer. Added `pdfplumber` to the
agents' deps (the `[agent]` extra in `agents/lib`) so the agents now read PDF
**text** inline. Scanned/image-only PDFs (no text layer) still fall back to the
filename — we did **not** add OCR (out of scope; the human reads the PDF for
design-relevant numbers). This stays within the read-only invariant — it only
widens what `read_file` can parse.

---

## 2026-06-26 — Greige + steel UI redesign + full-width timeline

Recolored the whole UI from the earlier warm "Sage Linen" set to a **neutral
greige + steel** palette (derived by extracting the colors from a design mockup):
near-white/cream surfaces, warm-dark ink, and a **single steel chromatic accent**
(`#50708a`). Tokens live as Tailwind v4 `@theme` variables in `index.css`; fonts
moved to **Space Grotesk** (sans) + **Space Mono** (mono eyebrows/dates/counts).

Alongside the recolor, restructured the page layout: the **timeline became a
full-width band across the top** of every page (company / function / project),
the **composer moved into the top header** (compact), and the right rail's
"Pending approvals" became a **RailAccordion** (Pending approvals + Reminders,
reminders default-open and upcoming-only, deep-linking to the owning function).
Timeline and file-panel controls became steel circle-stroke buttons with
uppercase mono labels; the company breadcrumb is clickable back to the map.

Two hard constraints held the whole time: **don't touch the OrreryMap** (the
per-function accent colors in `theme.ts` were left exactly as-is so the frozen
orbiting map didn't shift) and **no change to functional behavior** — this was
styling + layout only. Done on a branch with a revert tag, then merged to `main`.

---

## 2026-06-26 — Production deployment to the Droplet (standalone prod compose, host nginx)

Took Orrery live in production on a resized DigitalOcean
Droplet. Chose a **standalone `docker-compose.prod.yml`** (repo root) over
overriding the dev compose, so prod is self-contained and the dev file stays
simple: no `--reload`, no source/alembic bind-mounts, baked code only.

Key posture decisions:
- **Only the backend publishes a port, host-local (`127.0.0.1:8000`)** for the
  box's **host nginx**; gateway/qdrant/postgres/agents are unpublished
  (Docker-network only). This also closes the gateway:4000 exposure the LiteLLM
  config warns about, so **no master key** is needed.
- **Host nginx + certbot** (not a containerized proxy) — the Droplet already
  fronts another app, and nginx routes by `server_name`, so the new block is
  additive. nginx serves the built SPA from `/srv/orrery/frontend` and proxies
  `/api` + `/openapi.json`; a `frontend-builder` compose service (profile
  `build`) produces the static `dist/`. `client_max_body_size 30m` so the 25 MB
  upload cap isn't clipped by nginx's 1 MB default.
- **All containers run as the dedicated non-root `orrery` user**
  (`ORRERY_UID:ORRERY_GID`), in-compose Postgres with a generated password, and
  prod env (`ORRERY_ENV=prod`, secure cookies, real CORS origin, strong session
  secret) from the Droplet `.env`. Migrations run on backend start.

No application code changed — everything prod-sensitive was already
`ORRERY_`-env-overridable. The runbook lives in `docs/deploy.md`; the nginx
block in `infra/nginx/`.

---

## 2026-06-26 — Seed prod from dev data, pruned to one user

Rather than start prod empty, migrated the dev data across all three stores —
**Postgres** (`pg_dump`), the **git file store** (tar with `.git` history), and
the **Qdrant** volume (tar) — same Postgres 16 / Qdrant 1.12.4 / embedding model
on both sides, so the copies are drop-in. Before loading, **pruned to the single
real user** (`jronk@…`): the test accounts and their conversations/proposals
were deleted and all projects/files/tasks/catalog reassigned to that user
(handling the FK columns + unique constraints by dedup-delete-then-reassign).
Argon2 hashes migrated, so prod login uses the same credentials. Migration
artifacts were staged off-repo (a full data copy — delete after verifying).

---

## 2026-12-22 — Account roles: admin / partner / member, invite-only

Three roles, interpreted only in `permissions.py`: **admin** (everything, manages
accounts), **partner** (sees everything, limited actions), **member** (sees only the
functions an admin grants, stored in `user_functions`). Corporate can't be granted to a
member. Projects follow their function: `project_members` no longer grants access.

Public sign-up is off (`ORRERY_ALLOW_REGISTRATION`, default false). Accounts come from
an invite that returns a one-use set-password link, because outbound email is still a
console stub. `accounts.py` holds the rules, shared by `/api/admin/users` and
`python -m orrery_backend.accounts`, which creates the first admin. The migration
promotes nobody: sign-up had been open, so existing accounts weren't vetted.

Partners and members only add: timeline items, uploads, shipments. They can change or
delete the timeline items and shipments they added, but not documents, even their own
uploads. Everything else that changes or removes something is admin only. Agents get no
way around this: a proposal made for a non-admin always queues for an admin (never
auto-executes), and an agent's callbacks are checked against the person it's working for.
A new route that changes or removes something must depend on `require_admin` or call
`require_can_modify`.

The UI hides what a person can't do: the backend marks each timeline item and shipment
with `can_edit`, and `auth/roles.ts` covers the admin-only controls. Hiding is a courtesy;
the backend still refuses. Admins manage accounts at `/people`, under the avatar menu. An
admin can't change their own access there, so they can't lock themselves out by accident.

Would reconsider when: someone needs one project without its whole function.

---

## 2026-12-22 — Agents share a function's records, and stay inside it

Anyone with access to an agent should be able to pick up where the last person left off,
and nobody should learn through an agent what they couldn't open themselves.

**What a run may read.** The backend works out an `AgentScope` for each run
(`agent_scope.py`) from who is asking, which agent, and where; the agent's file reader,
document search and saved-fact search all stay inside it. The default scope is nothing.
Engineering and Operations read their own function and every project under it, whoever
asks, admin included. In a project whose function has no agent, Engineering answers from
that project and its function, plus Engineering's own material only if the person can see
it. The executive assistant reads everything, so it is open to admins and partners only.

**Shared records, private chats.** Conversations stay private to each person. What the
next person sees is what got recorded: files, timeline items, research logs, shipments and
saved facts. `get_status_and_history` (`history.py`) assembles those into where things
stand and who did what when. Agents offer to record a decision or finding made in chat,
and record it only on a yes. `tasks.done_at` / `done_by` exist for this; items finished
earlier have no date because nobody recorded one.

**Labels.** Saved facts carry the functions they drew on, and a search returns a fact only
if the run covers all of them. `labels.py` labels older entries at startup; one it can't
place is findable only through the executive assistant. Project files used to be labeled
Engineering whatever their project; the migration corrects that.

**No transaction across an agent call.** `send_message` commits before it waits for the
agent. It used to hold a new conversation's row locked for the whole wait, so a second
message from the same person blocked the event loop and froze the backend for everyone.

Would reconsider when: a function needs to share some records with another function
without a project linking them.

## 2026-12-24 — Engineering records are CSV files, read by code, changed by approval

The engineering agent will keep the part numbers, BOMs, document register and build
records, following the `engineering-records` skill in `config/engineering/skills/`. It
ships in five stages. Stage 1 is import, look-up, part search and audit, with nothing
written; Stage 2 (below) is changes.

**Files, not tables.** The registers are CSV files in `engineering/00_index/`. The file
store already keeps every version, people can open the files, and there is one copy of
the truth. `orrery_lib/records/` is the only code that reads them, shared by the agent
and the backend, so the agent and the Parts search field give the same answers.

**Code decides what code can.** Numbering, rev order, BOM rules and the audit are plain
functions with tests, not instructions to the model. A new number is one past the highest
used in the register *or* the folders, never a count of rows.

**Folders win.** Where the register and a part folder disagree, the folder is usually
newer. The audit reports it; nothing is moved or renamed by itself.

**Finding parts to reuse** covers the register, our datasheets and the component lists of
our boards, and ranks by how many words match instead of requiring all of them. Status
Released means qualified.

Would reconsider when: the registers grow past what reads quickly on every request, or
two people often need to change them at once.

## 2026-12-25 — Record changes: the agent prepares, an admin approves, code writes

Stage 2 of the engineering records. The registers are now the master copy, and the parts
master workbook they were imported from is retired.

**One request, one change.** Everything a request needs (a new part, its BOM line, the
assembly's rev) is staged as steps and approved together. The agent's tools do no I/O:
they work the steps out against the current records and return the exact rows and file
moves, and the approval card shows the same. `orrery_lib/records/changes.py` does that for
both the agent's preview and the real thing, so they can't differ.

**Always approved by an admin,** including an admin's own requests. Partners and members
can ask. Marking a part Obsolete is high risk.

**All or nothing.** `engineering/records.py` in the backend is the only code that writes
the registers after import. Under the file store's lock it works the change out again,
refuses if the rows it touches are no longer what the card showed, issues the real numbers, writes
everything and makes one commit, or puts everything back. Numbers on a card are
provisional until then.

**A rev for a design change, not for a correction.** Fixing a record that was wrong
doesn't bump the assembly's rev; changing the design does, once per approved change. One change can
hold both.

**Records don't wait for drawings.** A part can move to a new rev before its files exist
here. It shows under "Needs attention" until they're uploaded, and code compares an
uploaded drawing's parts list with the BOM. Work through the backlog one assembly at a
time; what's done is recorded on the parts, so it can stop and resume.

**Nobody edits registers by hand,** admins included. The file screens refuse to replace,
rename, move or delete them. Nothing deletes a record: parts become Obsolete, files are
archived.

**Engineering runs on Claude Sonnet 5.6.** On the same scripted conversations Sonnet 4.6
missed confirmations and asked about things it had been told; Sonnet 5.6 got them right
and costs less. Corporate and Operations stay on 4.6 until they're tested the same way.

Would reconsider when: approving every small change gets tedious (build logs in Stage 4
are the likely case), or two people keep getting "the records have changed" refusals.

## 2026-12-25 — Builds: planned in registers, bought from a list code works out

Stage 3 of the engineering records: what a quantity takes and costs, planned builds, stock
counts, and what to buy.

**The model never does the arithmetic.** `orrery_lib/records/purchasing.py` multiplies the
BOMs out, adds spares, takes off stock and rounds up to whole packs, in exact fractions.
The agent, the approval card and the shopping list file all use that one answer. A total
that leaves something out (no price, no BOM, no estimate for "as required") says so
wherever it's shown.

**A what-if is free; keeping something is a change.** "What would 25 cost?" saves nothing
and needs no approval. Planning a build, counting stock or recording a purchase goes
through the same approval as every other record change.

**Planned builds follow the BOMs.** A build has no rev of its own until it's opened
(Stage 4). Each approved change remakes the build files it affects, and the card says
which totals move. Nobody edits those files.

**Where this departs from the skill we started from:** stock is counted once per part, not
per build, so two builds can't both claim the same screws; prices come from the supplier
register, not from cells typed per build; the shopping list is per run, because that's
how things are bought; and opening a build moves to Stage 4, because it needs current
drawings and firmware versions.

**Spares are always asked for.** There's no default allowance: the agent asks each time,
and the tools refuse without an answer.

**Boards arrive assembled,** so a board is one line with one price. Components bought
ahead for one are recorded against that board and added to its cost.

**The file viewer shows spreadsheets and CSVs as tables** (`sheets.py`), because these
lists are read in Orrery as much as in Excel.

Not tracked: what has been ordered but hasn't arrived. A part is on the list until it's
counted in stock. Would reconsider if that leads to something being ordered twice.

## Where we left off (2026-06-26)

**Orrery is live in production** (Droplet, host nginx + certbot,
`docker-compose.prod.yml`, as the `orrery` user, dev data migrated over). A signed-in user works the orrery map, opens function/project
pages, chats with an agent (engineering, or the executive assistant at the
company core), browses files, works the activity timeline, and resolves
proposals — all on the local filesystem document store.

What's built and verified:

- **Two agents** — **engineering** (`:8001`, HTTP + CLI): file-store Q&A with
  citations, folder browsing (`list_directory`), reading of Markdown/Word/ODT +
  PDF text + parsed `.eml`, Exa parts research, Markdown drafting, human-approved
  datasheet download; reader scoped to engineering + the current project.
  **Executive assistant** (`corporate`, `:8002`): cross-function reach (global
  reader over all functions + projects), drafts into `corporate/drafts/`; answers
  at the company core and on Corporate.
- **Backend** (`:8000`, FastAPI on Postgres) — Argon2 email/password auth +
  sessions + password reset; agent registry + routing (engineering + corporate);
  persisted conversations keyed on (user, agent, project); the approval queue
  (risk-routed proposals); the `/internal/agent` API for project tools.
- **Frontend** (`:5173` dev, nginx-served in prod, React+Vite+TS) — a **greige +
  steel** UI: the orrery map, function + project pages, a **file browser** (tree
  + preview, incl. `.odt`/`.eml`), scrolling agent conversations in a
  **Projects/Conversation accordion**, and a **full-width activity timeline band**
  across the top (drop files/emails, add notes/tasks/reminders/milestones; type
  strip + icon; emails above/below by direction with To/From; days-from-now chip;
  selecting a file/email highlights it in the tree). Right rail is a RailAccordion
  (Pending approvals + upcoming Reminders) over an ask box; the composer sits in
  the top header. Plus an IT credential vault.
- **Document store** — `/var/lib/orrery/files/`, a git repo; every write is
  committed. Rich cataloging: text extraction (incl. PDF text via `pdfplumber`,
  `.odt`/`.eml` body), keyword + vector search, email From/To/Cc/attachments +
  direction.
- **Cross-functional projects** — `project_agents` / `project_member_agents`,
  per-project folder trees + sectioned research logs, and shared task +
  research-log tools any agent inherits.
- **Observability** — Logfire/OpenTelemetry tracing of the backend + both agents,
  `request_id`-correlated end to end (inert until `LOGFIRE_TOKEN` is set).
- **Deployed** — running in production via `docker-compose.prod.yml` behind host
  nginx + certbot, as the `orrery` user; see `docs/deploy.md`.

Run it: `make up` (backend stack) + `npm run dev` (frontend). CLI:
`make ask|chat|draft|save-spec`, plus KB tools. Everything is committed and
pushed to `github.com/jgronktn/orrery`.

**Next (per CLAUDE.md):** Gmail/email integration (inbox view, thread→project
assignment with KB ingestion, outbound Gmail drafts); cross-agent querying for
the EA; and real Postmark email delivery (still a
console sender today).

**Things that may surprise a fresh reader:**

- Two agents now: **engineering** and the cross-function **executive assistant**
  (`corporate`). The support agent is gone (deleted in the 2026-06-12
  restructure). Agents still never talk to each other — the EA's cross-agent
  querying is deferred.
- Documents are on the **local filesystem** (git-versioned), NOT Google
  Drive. Drive is an archive only; the service account is kept for Gmail.
- The agent has **no write, network-fetch, or database tool**. Writes go
  through separate, governed paths: `draft.py`/`fetch.py` (function-scoped,
  approval-gated) and the backend's `/internal/agent` API (project-scoped,
  `project_agents`-gated). `request_spec_save` only *proposes*.
- The agent reaches Postgres-backed project state only via the backend
  callback token — it never connects to the DB.
- Containers run **non-root** (host uid on dev). A root-owned legacy mount
  (e.g. an old `logs/actions.jsonl`) must be re-chowned or the agent can't
  write it.
- `gateway/config.yaml` lists the model aliases; agents pick one via
  `ORRERY_MODEL` in the compose files (default `claude-sonnet`; engineering uses
  `claude-sonnet-5-6`).
