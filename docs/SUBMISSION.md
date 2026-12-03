# The submission (Kiroween 2026)

Everything you paste into the submission page, in one place. Deadline: **Friday 4 December 2026, 2:00 PM PT**.
Kiro credit requests close **Tuesday 1 December 2026, 12:00 PM PT**.

## Description (paste-ready)

> **Extensyv — the evolution of the meeting.** The problem isn't that meetings talk; it's how many of them there
> are: the same people going round in circles, a deadline nobody keeps. So Extensyv runs the meeting without the meeting.
>
> Each participant writes a private mandate for their own advocate agent. The agents deliberate under a fixed protocol,
> and a person gets exactly one card — and only when a decision needs one. Every decision lands in an append-only
> ledger with the exact card that was shown, and anyone can verify the chain.
>
> It also teaches (lessons, a quiz, grading by people, a certificate), asks (a poll that informs and never decides)
> and collects signatures.
>
> Apache 2.0.

## Built With

> Kiro IDE (steering, spec-driven development, agent hooks) · React + TypeScript + Tailwind · FastAPI + SQLModel ·
> PostgreSQL 17 + Alembic with row-level security · Redis · SwarmChat · SearXNG · Hypothesis

## Links

| What | Where |
|---|---|
| Repository | `<your GitHub URL>` — must be **public**, and `.kiro/` stays at the root (it is not in `.gitignore`) |
| Demo video | `<YouTube URL>` — under three minutes, public |
| Blog post | `<link>` — include `#KiroweenHackathon26` |

A blog post draft is in [BLOG_POST.md](BLOG_POST.md); the video shot list is in [VIDEO_SCRIPT.md](VIDEO_SCRIPT.md).

## The thirty-second test

A stranger should understand what it does, who it is for and why it matters in half a minute. The paragraph above is
written for that reader: what it is, the problem it removes, who uses it, and what it leaves behind (the ledger).

## Before you hit submit

- [ ] Kiro credits requested (Credits tab) — **before Tue 1 Dec, 12:00 PM PT**. The announcement warns of a
      Thanksgiving-week slowdown, so do it early.
- [ ] The repository is public, has no secrets, and the code is pushed: `git add -A`, `git commit`, create the GitHub
      repo, `git remote add origin <url>`, `git push -u origin main`.
- [ ] `.kiro/` is in the repository, with `steering/`, `specs/` and `hooks/`.
- [ ] The video is on YouTube, public, under three minutes, and the link is on the project page.
- [ ] The blog post is published with `#KiroweenHackathon26`.
- [ ] The description and the Built With line above are pasted into the page.

## Checking the repository before you submit

```sh
git ls-files .kiro                       # steering, specs and hooks are tracked
git ls-files | grep -i '\.env'           # only .env.example should appear
grep -rInE '(sk-|ghp_|AKIA|api[_-]?key *= *["'"'"'][^"'"'"']{12,})' --exclude-dir=.git .
git status --short                        # nothing left uncommitted
```

Nothing in the tracked source is a key. `backend/.env.example` and `deploy/.env.example` hold `change-me` placeholders,
and the real `.env` files are ignored.
