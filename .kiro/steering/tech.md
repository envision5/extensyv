---
inclusion: always
---

# Extensyv: stack and commands

Windows and PowerShell 5.1 are the primary development environment: no `&&` in scripts, quote paths, and write
PowerShell that also works in `.\scripts\*.ps1`. A Makefile covers macOS, Linux and WSL.

## Stack

- Backend: Python 3.11+, FastAPI, SQLModel/SQLAlchemy, Alembic. SQLite in development and tests, PostgreSQL 17 with
  row-level security in production, Redis for WebSocket fan-out. Entry point `backend/app/main.py`.
- Frontend: Vite, React, TypeScript, Tailwind, TanStack Query, i18next (`en` and `es`), Vitest, Playwright.
- Agents: `AGENT_ENGINE=stations` (one structured model call per step) or `harness` (full agents on a fork of
  DeepSeek Harness, patches in `harness/patches`, Extensyv tools over MCP, SearXNG search). See `docs/AGENTS.md`.
- Bus: SwarmChat, a git submodule at `swarmchat/`. Optional; the orchestrator owns decision state.
- Identity: OIDC (Keycloak in the reference stack), SCIM 2.0, development sign-in only when `DEV_LOGIN_ENABLED=true`.

## Commands

```powershell
.\scripts\setup.ps1                       # once
.\scripts\dev.ps1 -Demo                   # fresh demo, opens the browser
cd backend;  .\.venv\Scripts\python.exe -m pytest              # backend suite (SQLite)
cd frontend; npm run typecheck; npm test                       # types and unit tests
cd backend;  .\.venv\Scripts\ruff.exe check app --select F,E9,B,S --ignore S101,S311,S105,S106,B008,B904,B905,S112
cd backend;  alembic upgrade head; alembic check               # migrations match the models (CI runs this)
```

## Conventions

- Schema changes need an Alembic migration. New tenant tables need an `org_id`, an RLS policy and grants in the same
  migration, in the style of `0002` and `0004`.
- User-facing strings go through i18next in both `locales/en` and `locales/es`.
- Files are UTF-8. Never put `\r`, `\b`, `\a` or `\f` escape sequences in text that is written through a shell or a
  script: they become control characters. A test fails if a prompt contains one.
- Third-party code is disclosed in the README: SwarmChat (MIT), the DeepSeek Harness fork (MIT), SearXNG.
