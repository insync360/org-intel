> The plan for M12 as approved on 2026-12-08, before building. What was actually built (and the results) is in `docs/explain/M12.md`.

# M12: make it a proper application (plan)

## Context
Today the app works like a demo:
- **Login changes nothing.** The browser's grey popup only gets you in. The page then picks the access level
  ("Asking as"), and the API trusts it. A Quality engineer can even see the confidential register.
- **Chats are lost when you leave.** Switching tabs or reloading the page wipes the conversation, and there is no
  list of past chats.
- **Some answers are flat.** "hi" or "why is it 24 months?" gets "Not found", even when the documents talk about
  the topic.
- **The route panel overlaps itself** (your screenshot): the grey "Database" detour runs through the labels.
- **You can't start from your own documents:** there is no way to clear the knowledge base and test on your own
  PDFs.

**Your decisions:**
- A real in-app login page.
- An admin can reset the shared knowledge base.
- Conversational replies, "show what IS there" instead of a bare refusal, and what big chat apps do.

**Research (what systems like ChatGPT and Claude do around RAG):**
- **A routing step before retrieval.** One LLM call decides between "meta" (greetings, what can you do) and
  "lookup", so "thanks" never triggers a document search. NVIDIA's AI-Q blueprint does exactly this, and we
  already have a router call to extend.
- **Show the closest sources instead of a bare refusal**, and log every unanswered question. The log shows what
  the documents are missing.
- **Saved history** with a sidebar to switch chats, **suggested follow-up questions**, **thumbs up/down
  feedback**, and a **Stop** button.

Sources:
- [NVIDIA AI-Q intent classifier](https://docs.nvidia.com/aiq-blueprint/2.2.1/architecture/agents/intent-classifier.html)
- [Semantic router for user intents](https://medium.com/@talon8080/mastering-rag-chabots-semantic-router-user-intents-ef3dea01afbc)
- [Closest-sources fallback](https://pub.towardsai.net/better-retrieval-wont-fix-your-rag-bot-9e669a33553f)
- [UAEval4RAG, ACL 2025](https://aclanthology.org/2025.acl-long.415/)
- [Proactive question suggestions](https://arxiv.org/html/2412.10933v1)
- [Enterprise RAG feedback (Manning)](https://www.manning.com/preview/enterprise-rag/chapter-6)
- [Nexla chat docs](https://docs.nexla.com/genai-rag/chat-and-querying)

**Skills:** I'll use the installed ones that fit:
- `security-review` on the login code;
- `code-review` before each commit;
- Chrome to check every screen, locally and on the server.

No RAG-specific skill is installed. I won't install third-party skills from the internet without your OK (that is
code from strangers running on your machine).

This becomes **M12** in `docs/plan.md` (M11, answer completeness, stays as planned). It is built in parts A–F,
committed after each part, and deployed once at the end, since login changes everything at once.

## User stories (also written to `docs/user-stories.md`)
| As a | I want to | So that |
|---|---|---|
| Employee | sign in with my own account and see only what my role allows | confidential contracts stay with procurement |
| Employee | find my chats in a sidebar, reopen, rename or delete them | I can continue tomorrow, and on another device |
| Employee | ask follow-ups, stop a slow answer, copy an answer, rate it 👍/👎 | it feels like a normal chat app |
| Employee | get a friendly reply to "hi" or "what can you do?", and suggested next questions | I know what to ask |
| Employee | see the closest passages when the documents don't answer | I can judge for myself instead of hitting a dead end |
| Admin | add people with a role, reset passwords, disable accounts | I control who sees what |
| Admin | empty the knowledge base (or restore the samples), then upload my own PDFs and watch them go in | I can test on my own data |
| Admin | delete a single document, see the 👎 answers and the unanswered questions | I can fix gaps |
| Admin | "view as" a lower role | I can demo that access rules hold |

**Main flow:**
1. Sign in.
2. The sidebar shows your chats; click "New chat".
3. Ask a question. The route fills in and the answer comes with sources.
4. Ask a follow-up, or click a suggestion.
5. Open a source PDF.
6. Rate the answer.
7. Leave and come back: the chat is still there.

**Admin flow:**
1. Knowledge → Reset → Empty.
2. Upload your PDFs and watch the stages.
3. Ask about them.
4. Admin → check the feedback and the unanswered questions.

## Part A: accounts and login
- **Postgres schema `app`** (owned by `kb_app`, never readable by `kb_reader`, so generated SQL can't see it):
  - `users` (username, display_name, password_hash in bcrypt, role, disabled, created_at);
  - `sessions` (sha256 of the token, user_id, expires_at). This is an opaque cookie: signing out really ends the
    session.
- **Roles in `config/client.yaml`:**
  - `roles` get `admin: true|false`;
  - add an `Administrator` role (confidential, admin).
  - New config values: `accounts.session_days`, `accounts.max_failed_logins`, `accounts.lockout_minutes`,
    `accounts.cookie_secure`.
- **First users, no new secrets:** when the users table is empty, the API creates `owner` (Administrator) and
  `tester` (role from config, default Quality engineer). It uses the names and bcrypt hashes already in
  `.env.prod` (`LOGIN_*`, the same format Caddy used), so **your current passwords keep working**.
- **Endpoints:**
  - `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/password`;
  - admin only: `GET/POST/PATCH /admin/users`.
  - The cookie is HttpOnly, SameSite=Lax, and Secure in production.
  - Failed logins are limited per username and per IP.
- **Access comes from the server:** `current_user` decides the access level. The `access_level` sent by the page
  is ignored, except that an admin may "view as" an equal or lower level.
  - The register, graph, PDFs and Proof all use the user's level. That fixes the confidential register leak.
  - `X-API-Key` still works for scripts and eval, as a system caller.
- **Caddy and Vite stop adding the API key**: otherwise every browser request would be admin.
  - Caddy: drop `basic_auth`, and protect `/classic` with `forward_auth` → `/auth/check`.
  - Dev: the Vite proxy no longer injects the key, so you log in locally too.
- **Web:**
  - a login page in the theme;
  - a user menu in the header (name, role, change password, sign out);
  - "Asking as" is removed. Admins get a small "View as" select instead.
- `security-review` on this part.

## Part B: saved chats, like a chat app
- **Tables:**
  - `app.chats` (id, user_id, title, created, updated);
  - `app.messages` (chat_id, position, question, answer JSON, trace events, access level, feedback, comment).
- **`POST /ask/stream` takes `chat_id`:**
  - with none, it creates the chat and the first event is `chat {id, title}`;
  - the server loads the history from the database and no longer trusts the history the page sends;
  - the turn is saved when the answer is done. If you pressed Stop, it isn't saved.
  - The title is the first question, shortened (no extra model call).
- **Endpoints** (owner-only: another user's chat is a 404):
  - `GET /chats`, `GET /chats/{id}`, `PATCH /chats/{id}` (rename), `DELETE /chats/{id}`;
  - `POST /messages/{id}/feedback`.
- **Web: the Ask screen becomes three columns:**
  - a chat sidebar: New chat; groups Today / Last 7 days / Older; ⋯ menu to rename or delete, with confirm;
  - the conversation: it scrolls; the input stays at the bottom with a **Stop** button; **Copy** and 👍/👎 under
    each answer;
  - the route panel, which can be collapsed.
- **URL `/c/<chatId>`**, so tab switches, reloads and the back button keep the chat. The route is redrawn from the
  stored trace.

## Part C: smarter replies
- **A `chat` route in the router**, in the same single call:
  - it covers greetings, thanks, "what can you do", "which documents do you have";
  - the reply comes from a short prompt with the conversation and a summary of the register (counts, document
    titles), with no document search;
  - the card is marked "General reply, not from the documents".
  - **Safety net:** if the reply prompt sees a company-fact question, it answers `SEARCH`, and the question falls
    back to normal search. A question with a part or document code never goes to `chat`.
- **"Show what IS there":** when a question is declined but some passages scored above a new
  `retrieval.related_threshold` (lower than the decline threshold), the declined answer also carries the top 3
  passages (document, page, snippet).
  - The card says: "The documents don't answer this directly. Closest passages:" followed by clickable cards.
  - No prompt change, so faithfulness isn't put at risk.
- **Suggested follow-ups:**
  - one light-model call after an answer (`suggestions.enabled`, `suggestions.max: 3`, cached), sent as a
    `suggested` event;
  - the questions must be answerable from the cited passages;
  - they show as clickable chips.
- **Unanswered questions** are logged from the stored declines, and the Admin page lists them next to the 👎 ones.
- **Check:** `./dev.ps1 eval` before and after, then `eval-compare`. Accuracy and not-found precision and recall
  must not get worse; unit tests cover the new route.

## Part D: admin knowledge management
- **`POST /admin/reset {mode: empty | samples}`** runs as a job, like uploads, with live stages:
  1. drop the Milvus collection and the fact tables (what `ingest --rebuild` does);
  2. **move** `data/uploads` to `data/removed/<time>/`, so it can be undone, never deleted;
  3. for `samples`, re-ingest `data/samples` (all from the cache, no model calls).
  4. Chats are kept.
- **`DELETE /documents/{source}`** (admin) reuses `remove_document`; the file goes to `data/removed/`.
- **Knowledge page:**
  - for admins: upload, a trash icon per register row, and a "Danger zone" with Reset (type RESET to confirm);
  - for everyone else: read-only, at their own access level.
- **The new Admin page:** People (add, role, reset password, disable), Feedback (👎 answers), Unanswered questions.

## Part E: UI polish
- **Route panel fix:**
  - every label sits in one column to the right of both lanes, so no line runs under text;
  - "not needed" steps get rows of their own, drawn grey on their lane: no overlaps, as in your screenshot;
  - a layout test checks that no label box crosses a path.
- **Layout:** the conversation auto-scrolls to the newest answer; loading skeletons; an error banner with Retry;
  the narrow-screen layout puts the route panel in a drawer.
- **Login page and Admin page** in the existing theme. Compare with `docs/design` where screens exist.

## Part F: docs, deploy, verify
- **Docs:**
  - `docs/user-stories.md`;
  - `docs/explain/M12.md` (files, why, how to run, what to test by hand);
  - `plan.md` (M12 added and ticked); `HANDOFF.md`, `architecture.md`, `deploy/README.md` (login now in the app;
    how to add users).
- **New config and `.env` names:**
  - `SESSION_COOKIE_SECURE` (true on the server); I'll tell you the value. There are no new passwords.
- **Deploy:** commit and push, `./dev.ps1 deploy`. The users are created automatically from the existing `LOGIN_*`
  values.

## Files
| Area | Files |
|---|---|
| New | `src/org_intel/accounts/` (users, sessions, rate limit), `src/org_intel/chats/` (store), `src/org_intel/api/auth.py`, `admin.py`, `chats.py`; `scripts/users.py`; `web/src/auth/*`, `web/src/screens/admin/*`, `web/src/screens/ask/ChatSidebar.tsx`; `docs/user-stories.md`, `docs/explain/M12.md` |
| Changed | `api/app.py` (auth dependency, chat_id, levels from user), `query/router.py` (chat route), `query/pipeline.py` (related passages, chat reply, suggestions), `config/client.yaml` + `client_config.py`, `settings.py`, `deploy/Caddyfile`, `web/vite.config.ts`, `route/routeLayout.ts` + `RoutePanel.tsx`, `screens/ask/*`, `screens/knowledge/*`, `shell/Frame.tsx`, `theme.css` |
| Reused | `pipeline.remove_document`, `refresh_latest`, `JobRunner` (reset job), `MilvusChunkStore.drop` / `PostgresStore.drop`, `routeFromEvents`, `askStream` |

## Verification
- **Unit tests:**
  - login and lockout; the session expires and signing out ends it;
  - access from the user, not the page; "view as" only to a lower level;
  - another user's chat is a 404;
  - history is loaded from the database; a stopped answer isn't saved;
  - the `chat` route and its SEARCH safety net; related passages;
  - reset job stages; admin-only endpoints refuse other users;
  - route layout has no overlaps.
- **Web tests:** login page, sidebar switch/rename/delete, `/c/:id` restore, Stop, feedback, suggestions, admin
  pages.
- **Integration (`test-all`):** chats and users in real Postgres; `kb_reader` can't read `app.*`.
- **Eval before and after:** compare `eval-compare` with no regression.
- **Locally and on the server, in Chrome:**
  1. Sign in as tester (Quality engineer): the confidential contracts are invisible and the register is filtered.
  2. Ask, follow up, open Knowledge, come back: the chat is still there.
  3. Reload, switch chats, rename and delete a chat.
  4. Say "hi" and get a friendly reply; ask "why is it 24 months?" and get the closest passages.
  5. As owner: View as, Reset → Empty, upload a PDF, ask about it, check the Admin feedback and unanswered lists.
  6. Reset → samples restores everything.
  7. The route panel has no overlaps.
