# Demo video: 0:50 – 2:24 (94.0 s), shot by shot

Every shot is real use of `app.extensyv.com` in Chromium at 1440×810, rendered at 1920×1080, 30 fps, H.264.
The cut is built from the take's own timestamps, so each shot starts on its word and the whole segment is exactly 94.0 s.

| Voice-over | Shot | On screen | What the hand does |
|---|---|---|---|
| 0:50.0 – 1:01.1 | s1 · 11.1 s | **My mandate** — *Your agent's mandate · Locked*: priorities in order, red lines, rules, escalation | Hovers *Locked*, reads down to *Red lines*, then *Back to the space* → *Documents* |
| 1:01.1 – 1:13.8 | s2 · 12.7 s | **Room** — the thread, four advocates arguing in rounds | Clicks *Room*, reads down the thread |
| 1:13.8 – 1:33.7 | s3 · 20.0 s | **Inbox** — the decision card: *To: You, as decider · Awaiting you*; *We recommend…*; the recommended row; *See all 4 options*; *Object* form with a new perspective typed; *Take over* form; *Ask about this card* — question and the clerk's answer | Clicks *Inbox*, hovers the header, the recommendation, opens the options menu, opens *Object* and types, opens *Take over*, opens the clerk, asks a question. The wait for the answer is cut; nothing is sent to the agents |
| 1:33.7 – 1:43.3 | s4 · 9.6 s | **Activities** of the closed pricing space: *Add an activity* (New poll · New course · Request signatures); poll *$24 in the middle, with a cap won · 66.7%*; open poll with its vote form; the course; then *Overview* — *Decisions · 1 of 1 closed · Decided* | Clicks *Add an activity*, reads down, clicks *Overview* |
| 1:43.3 – 1:48.3 | s5 · 5.0 s | **View mandate** of that space — red line *No price change that leaves existing accounts on a worse deal*, rules, escalation | Clicks *View mandate*, reads the red lines and rules |
| 1:48.3 – 1:51.4 | s6 · 3.1 s | **Inbox** — *1 item waiting for you · You are asked only when a decision needs you. Silence means the agents are handling it.* | Clicks *Inbox*, rests on the heading |
| 1:51.4 – 1:59.1 | s7 · 7.7 s | *Read the deliberation* → **Room**; then **Ledger** — *Verify* → *Chain verified · 16 entries · head 71fb…*; then the **Documents** tab, ready for the upload | Clicks the link, the *Ledger* tab, *Verify*, then *Documents* |
| 1:59.1 – 2:01.8 | s8 · 2.7 s | **Documents** — *Choose files*; the file lands in the list | Uploads *Usage-metering-notes-from-the-data-team.md* |
| 2:01.8 – 2:07.9 | s9 · 6.1 s | **Home** — *Did your agent represent you?*; *Time returned this month 19.2 h · Decisions closed 9 · Your agent's representation 5/5 · 1 active space* | Clicks *Home*, hovers the ratings and the hours |
| 2:07.9 – 2:09.8 | s10a · 1.9 s | **Home** | Reads |
| 2:09.8 – 2:14.4 | s10b · 4.6 s | **extensyv.com** — *Clear your calendar, not your social life.* … *Your lunch and your party are not on the list.* | Scrolls the list of meetings it replaces |
| 2:14.4 – 2:24.0 | s10c · 9.6 s | **extensyv.com** hero — *Your agents do the meeting. The decisions stay yours.* | Clicks *Cancel a meeting* on "Get more done. Cancel that meeting." |

## Before the final take: the server still has two visible faults

Both are fixed in the repository (`6deea57`, `188a13d`) and both are visible in the picture until the droplet is rebuilt:

1. **s2 · the Room prints the fallback note.** The agents answer well, but each turn carries
   *“Single model call (agent fallback: harness runtime failed to start …)”* because the harness container cannot load its
   native binding under `read_only: true` with a `noexec` `/tmp`. The fix sets `NARB_DISABLE_NATIVE_CACHE=1` on the worker.
2. **s8 · the upload ends in “Internal server error.”** The document store defaults to `/.data/documents` inside a
   read-only root filesystem. The fix gives `api` and `worker` a `documents` volume at `KNOWLEDGE_STORAGE_DIR`.

```
# on the droplet, in the repository checkout
git pull
sudo docker compose -f docker-compose.prod.yml --env-file deploy/.env up -d --build api worker web
```

After that the take above is repeatable as-is: the same space, the same clicks, and s8 shows the file landing in the list.

## Re-take

```
cd frontend
node .take.mjs --out ../video/raw/take6 --space 181d724de8c1460f8bdbcd56f01ae8d6   # ~4 minutes
cd ..
python video/build.py video/raw/take6 video/extensyv-0m50-2m24.mp4 --sheet video/sheet.png
```

`--dry` uploads nothing. `--only s3,s9` records some shots (the others are opened directly).
