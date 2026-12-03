# Kiroween 2026 — hard submission checklist

Deadline: **Fri 4 Dec 2026, 2:00 PM Pacific** = 5:00 PM Eastern = **22:00 UTC**. No extensions.
At time of writing: ~32 hours left.

## The hosted-demo question, answered

The rules ask for **both** a repo and a URL. Verbatim:

- "Provide a URL to your working app(s)."
- "Access must be provided ... by providing a link to a website, functioning demo, or a test build."
- "Failure to provide access to the Project for testing when requested may result in disqualification."

So a repo-only submission leaves a required form field empty. The mitigating clause is:

- "Judges are not required to test the Project and may choose to judge based solely on the text description,
  images, and video provided in the Submission."

Read together: a live URL is required on paper, but judging in practice leans on the video and write-up.
**Do not rely on that.** A repo-only entry risks failing Stage One (pass/fail viability check) for being incomplete.
A live URL is a few hours of work and removes the entire risk class.

## Blocking gaps found in the repo (as of 3 Dec)

1. **No git remote.** `git remote -v` is empty — the code has never been pushed anywhere. Nothing else matters
   until this exists.
2. **No deployed URL.** README only references `localhost` / `127.0.0.1`. Nothing is publicly reachable.
3. **~20 files uncommitted** on `main`, including `.kiro/steering/invariants.md` and `README.md`.
4. No YouTube video link. No published blog post link.

Already correct: `.kiro/` is tracked at the repo root (hooks, 3 specs, 4 steering docs), `.kiro` is **not** in
`.gitignore`, MIT `LICENSE` is present at the root.

## Checklist, in deadline order

### 1. Get the repo public (30 min) — do this first

- [ ] Decide on secrets: `git ls-files | grep -i '\.env'` → only `.env.example` should appear
- [ ] `git add -A && git commit -m "Extensyv: submission snapshot"`
- [ ] Create the GitHub repo **public**, then `git remote add origin <url>` and `git push -u origin main`
- [ ] Confirm `https://github.com/<you>/extensyv/tree/main/.kiro` loads in a logged-out browser
- [ ] Confirm the license shows in the **About** sidebar (GitHub detects MIT from `LICENSE` automatically;
      if it doesn't appear within a minute, add it manually via the About gear icon)
- [ ] Confirm the repo has a one-line description and no `.kiro` entry in `.gitignore`

### 2. Get a public URL (2–4 h)

- [ ] Deploy `docker-compose.prod.yml` to a small VPS (Hetzner/DigitalOcean/Fly). This stack has Postgres +
      Redis + Alembic, so a plain static host will not do.
- [ ] Seed a **demo account** with realistic content — empty states judge badly
- [ ] Verify the full path a judge will take works from a clean browser: sign up / log in → create a mandate →
      run a deliberation → receive the card → open the ledger → verify the chain
- [ ] Put the demo credentials in the Devpost form's private testing-instructions field (judges only, not public)
- [ ] Keep it up and free until **29 Jan 2027** (end of judging) — the rules require availability through then

### 3. Record the video (2–3 h, highest scoring leverage)

- [ ] Follow `docs/VIDEO_SCRIPT.md`; hard cap **2:50**, judges are not obliged to watch past 3:00
- [ ] Show the product working end-to-end on the device it was built for — real screen, not slides
- [ ] Say the problem, the audience and why it matters in the first 20 seconds
- [ ] Upload to YouTube as **Public** (not unlisted — the rules say publicly visible)
- [ ] No copyrighted music or third-party trademarks

### 4. Write the Kiro write-up (45 min) — this is a scored criterion

Technological Implementation is 20% and explicitly asks how you used Kiro. Answer each of these concretely,
naming what you actually did, not what Kiro can do:

- [ ] Which surfaces — IDE, CLI, Web, Crew — and how they differed
- [ ] Spec-driven development: the three specs in `.kiro/specs/` (mandate-basis, ledger-head-anchoring,
      meeting-replacement) — how the requirements→design→tasks flow changed the build vs. vibe coding
- [ ] Agent hooks: the three in `.kiro/hooks/` (chain-guard, frontend-typecheck, prompt-guard)
- [ ] Steering docs: the four in `.kiro/steering/` and which one changed Kiro's output most
- [ ] Property-based testing: Hypothesis is in the stack — what property it caught
- [ ] MCP / custom agents / Kiro powers, if used

`docs/KIRO.md` already has the session log; lift the specifics from it.

### 5. Fill the Devpost form (30 min)

- [ ] Pick **one** category — Frankenstein fits the stack (FastAPI + React + SwarmChat + SearXNG + Postgres RLS);
      Costume Contest is the fallback if the UI is the stronger story
- [ ] Paste the description from `docs/SUBMISSION.md`
- [ ] Paste the Built With line
- [ ] GitHub URL, live URL, demo credentials, YouTube URL
- [ ] Bonus prizes, only if the evidence exists:
      - Best Demo — automatic, no action
      - Social Blitz — post with `#KiroweenHackathon26` at the **start** of the post, add the URL
      - Bonus Blog — publish `docs/BLOG_POST.md`, mention Kiroween 2026, add the URL
      - Student / Startup / Ghost of Kiroween Past — need LinkedIn, student email, or 2025 registration proof

### 6. Last 30 minutes

- [ ] Open the submission in a logged-out browser and click every link
- [ ] Confirm the live URL responds on a phone
- [ ] Confirm the video plays without login
- [ ] Submit with **at least an hour of slack** — the form locks at 22:00 UTC

## Do not

- Add `.kiro` to `.gitignore` (explicit disqualifier)
- Push any `.env`, token or key
- Use GitLab or BitBucket (GitHub only)
- Submit anything in a language other than English without a translation
