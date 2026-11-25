# Meenoe brand spec: "Editorial — the record"

Meenoe replaces meetings. Participants write a private mandate, their advocate agents deliberate in the Room,
the decider gets one decision card, and everything lands in a hash-chained ledger. The interface should read like
a well-run organization's typeset memo: calm, authoritative, spacious. The product is the record; the UI is its
typesetting.

Implementation: tokens live in `frontend/src/index.css` (`:root` variables, exposed to Tailwind through
`@theme inline`). Tailwind's default palette, type scale, radii and shadows are switched off (`--color-*: initial`
etc.), so only the tokens below exist as utility classes. Base components are in `frontend/src/components/ui.tsx`.

## 1. Color

One accent. Everything else is paper, ink and hairlines. Components use semantic tokens only.

| Token (`--color-…`) | Role | Light | Dark |
|---|---|---|---|
| `paper` | Page background | `#F7F4EE` | `#161412` |
| `surface` | Raised: card, menu, input | `#FFFDF9` | `#1E1B18` |
| `sunken` | Code, raw JSON, hover wash | `#EFEAE1` | `#24201C` |
| `ink` | Primary text | `#1C1A17` | `#EDE8DF` |
| `muted` | Secondary text, captions | `#6E675D` | `#A39B8F` |
| `rule` | Hairlines, dividers | `#E3DDD2` | `#34302B` |
| `line` | Input and control borders (3:1 non-text) | `#8F877B` | `#776F64` |
| `accent` | Oxblood: primary action, focus ring, the objection | `#A23B2A` | `#D4664F` |
| `accent-hover` | Pressed / hover accent | `#8A3022` | `#E07A64` |
| `on-accent` | Text on accent fill | `#FFFDF9` | `#161412` |
| `accent-soft` | Wash behind a broken ledger entry, danger notes | `#F6E9E4` | `#2A1F1B` |
| `approve` | Approve, verified, locked, decided | `#2E6B4F` | `#5FA683` |
| `on-approve` | Text on approve fill | `#FFFDF9` | `#161412` |
| `approve-soft` | Wash behind success notices | `#E8F0EA` | `#1C2A22` |
| `warn` | Ochre rules and icons | `#9A6A12` | `#D9A441` |
| `warn-ink` | Ochre text (AA on paper) | `#8A5D0E` | `#D9A441` |
| `warn-soft` | Wash behind "needs you" notices | `#F3EADA` | `#2A2418` |

Measured contrast (WCAG 2.x):

| Pair | Light | Dark |
|---|---|---|
| ink on paper | 15.8 | 15.1 |
| muted on paper | 5.1 | 6.7 |
| muted on surface | 5.5 | 6.2 |
| accent on paper | 6.0 | 5.1 |
| on-accent on accent | 6.5 | 5.1 |
| approve on paper | 5.7 | 6.4 |
| warn-ink on paper | 5.2 | 8.2 |
| line on surface (control border) | 3.5 | 3.5 |

Ochre `#9A6A12` measures 4.3 on paper, below AA for body text, so text uses `warn-ink`; `warn` is for rules and icons.

Theme: follows `prefers-color-scheme` by default. The user menu offers System / Light / Dark; the choice is stored
in `localStorage["meenoe-theme"]` and applied as a `light` or `dark` class on `<html>` before first render.

## 2. Type

| Token (`text-…`) | Size | Use |
|---|---|---|
| `display` | clamp 32–40px, Newsreader 500, -0.01em | Page titles |
| `title` | 28px, Newsreader | Card headline, Meenoe titles in the index |
| `heading` | 20px, sans 600 | Section headings |
| `lead` | 17px | Lead paragraphs, pull-quote |
| `body` | 15px | Body text (the base size) |
| `caption` | 13px, muted | Helper text, metadata |
| `micro` | 12px, 600, uppercase, +0.06em | Eyebrows, status labels, table heads |

- Display serif: **Newsreader** (variable, self-hosted via `@fontsource-variable/newsreader`). Only for page titles,
  Meenoe titles, the decision card headline, the pull-quote and the wordmark.
- Body: system UI stack `-apple-system, "Segoe UI", system-ui, sans-serif`. Inter and Roboto are not used.
- Figures: amounts, counts, times and durations use `tabular-nums`.
- Monospace (`ui-monospace, "SF Mono", "Cascadia Mono", Menlo, Consolas, monospace`) only for hashes, ids, URLs
  and tokens.

## 3. Space, radius, elevation

- 8px grid: `4, 8, 16, 24, 32, 48, 64` (Tailwind `1, 2, 4, 6, 8, 12, 16`). Nothing else for padding, margin or gap.
- Radius: `sm 4px` (badges, code), `md 6px` (buttons, inputs), `lg 8px` (the card, menus, dialogs). `full` only for
  avatars and status dots.
- Elevation: none on the page. Hairline rules (`rule`) separate sections instead of boxed cards. Only floating
  layers (menu, dialog, toast) get a shadow (`shadow-pop`).
- Measure: running text max ~68ch; the Room's message column max 42rem.

## 4. Components

`Button` (primary, secondary, quiet, danger, approve; sizes sm, md, lg; every size at least 44px tall), `IconButton`,
`Input`, `Textarea`, `Select`, `Checkbox`, `Field` (label + hint), `Badge` (status: dot + small caps),
`Section` (heading, description, action, top hairline), `Rule`, `Avatar` (initials; agents get a square
with a bot glyph), `EmptyState`, `Notice`, `ErrorNote`, `Dialog` / `ConfirmDialog` (native `<dialog>`), `Tabs`,
`Toast`, `PageHeader`, `BackLink`, `Wordmark`, `Loading`.

## 5. Icons

- lucide-react only, 16px in text, 20px in icon buttons, stroke 1.75, `aria-hidden` unless the icon is the only
  label (then the button carries `aria-label`).
- Agent tool steps: search `Search`, read page `Globe`, mandate/context `FileText`, costs `Calculator`,
  constraints `Scale`, precedents `History`, subagents `GitBranch`, plan `ListChecks`, result `CornerDownRight`,
  error `CircleAlert`, retry `RotateCcw`, unknown tool `Wrench`.
- No emoji or pictographic characters as icons anywhere (no ✓ ⚑ ⏳ ⚙ ▪ ✕ ↑ ← →).

## 6. Voice and microcopy

- Plain, declarative, short. Say what happened and what to do next: "Your mandate is not locked.", "A card is waiting."
- Sentence case everywhere. Small caps (`micro`) only for eyebrows and status.
- Name people, not roles, when we know them: "Alice Chen's agent", "Waiting for Bob Rivera".
- No exclamation marks, no "Welcome!", no "Oops". Errors state the cause and the fix.
- Numbers as numerals with units: "$240k/yr", "18 mo", "3 of 4 locked".
- Ledger language is past tense ("Decision made", "Card shown"); actions are imperative ("Lock mandate", "Verify chain").

## 7. Banned

- Purple or blue gradients; any gradient backgrounds.
- Emoji icons.
- Cards with colored left-border accents.
- Centered hero over a gradient; "Welcome" heroes. Real content shows immediately.
- Neon on dark.
- Symmetric 3-column feature grids.
- AI-drawn SVG illustrations. The logo is the typographic wordmark "Meenoe" in Newsreader with a short oxblood rule.
- Raw palette classes (`slate-*`, `indigo-*`, `bg-white` …). They do not exist in the build.

## 8. Accessibility

- Interactive controls are at least 44×44px.
- Focus: 2px accent outline, 2px offset, on every focusable element (`:focus-visible`).
- AA contrast in both themes (table above).
- Every input has a visible label or an `aria-label`.
- Live regions: inbox count, agents working, chain verification, toasts (`aria-live="polite"`).
- Menus: arrow keys, Home/End, Escape returns focus to the trigger. Dialogs: native modal `<dialog>` (focus trap, Escape).
- `prefers-reduced-motion`: animations and smooth scrolling are switched off.
- Responsive from 375px: the main navigation collapses into a menu below 768px.

## 9. Signature detail per screen

- **Decision card / Inbox.** A one-page typeset memo: To / From / Re / Decide-by header lines, a serif headline,
  the recommendation as the lead, facts (confidence, stakes, reversibility) as a hairline row, the options as a tight
  table with tabular figures. The strongest objection is a pull-quote in the right margin under a 2px oxblood rule,
  stacked directly under the lead on phones. Approve (green, primary), Object (secondary), Take over (quiet).
  A blocked approve shows its reason inline under the button.
- **Ledger.** Printed minutes: numbered paragraphs, the time in the left margin, each entry's short hash in the right
  margin in muted monospace. "Verify chain" prints a seal line, "Chain verified · 128 entries · head 3f9a…", or
  highlights the broken entry.
- **Room.** A horizontal round track at the top (R0 Sealed → R1 Reveal → R2 Evidence → R3 Objections → R4 Revision →
  Card) marking the current round; messages in a single readable column; the live "agents working" panel and the
  "Show work" trace as a quiet list with one lucide icon per tool.
- **Home.** An editorial index: one row per Meenoe with the serif title, status, the next action for me
  ("Your mandate is not locked", "A card is waiting") and participants as initials. The empty state names the next step.
- **Setup / Mandate / Admin / Account.** Forms with section headings, helper text under each field, hairlines between
  sections, one primary action per form.
- **Login.** Wordmark, one-line value proposition, SSO button, development sign-in list. No hero.
- **Colophon.** System status (model provider, agent engine, message bus) sits in a quiet footer line, like a
  printer's colophon, instead of competing with navigation.
