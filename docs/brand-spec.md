# Extensyv interface spec

Extensyv is an operational tool. People open it to answer "what needs me?" and to act on it. The interface is dense, quiet and table-first, and color is used only to show state. Tokens live in `frontend/src/index.css`. Primitives live in `frontend/src/components/ui/`, and the shell lives in `frontend/src/components/shell/`.

## Principles

- **One verdict per screen.** Each screen has one verdict, top left, in the largest type: "3 things need you", "Chain verified · 32 entries", "1 item waiting for you".
- **Density is a feature.** Records go in tables with sticky headers, right-aligned tabular figures and muted gridlines. Hierarchy comes from weight and spacing, not from boxes inside boxes.
- **Make action cheap.** Every item that waits on a person shows what it is, where it came from, how old it is and its one action, inline.
- **Color only for state.** A status color always comes with an icon and a label.
- **No dead ends.** Every screen has designed loading, empty and error states with a next step.
- **The URL is the state.** Tabs, filters, the selected Inbox item, the Room's decision and Ledger filters are all deep-linkable.

## Type

| Role | Face | Size / line | Weight |
|---|---|---|---|
| Page title (the verdict) | Geist Sans | 24 / 32 (`text-xl`) | 600 |
| Section / panel title | Geist Sans | 20 (`text-lg`), 14 (`text-base`) | 600 |
| Lead, objective | Geist Sans | 16 / 24 (`text-md`) | 400 |
| Body, controls, table cells | Geist Sans | 14 / 20 (`text-base`) | 400–500 |
| Meta, secondary lines | Geist Sans | 13 / 20 (`text-sm`) | 400 |
| Labels, chips, column heads | Geist Sans | 12 / 16 (`text-xs`) | 500 |
| Ids, hashes, durations | Geist Mono | 11–12 | 400 |
| Wordmark, decision card title | Newsreader | 17–28, 22 on the card | 500 |

Newsreader appears only in the wordmark and the decision card's memo title. All numbers use `tabular-nums`. Text is in sentence case. A pending label uses the ellipsis character ("Saving…"). Inputs are 16px on phones so iOS does not zoom.

## Color

Neutrals are on a 12-step scale. Light has a slight warm undertone. Dark is true neutral. In dark mode a lighter surface means closer to the viewer: bg < sidebar < panel < raised.

| Token | Light | Dark |
|---|---|---|
| `bg` | #FBFAF9 | #0F0F0E |
| `sidebar` | #F4F2EF | #131312 |
| `panel` | #FFFFFF | #181817 |
| `raised` (menus, dialogs) | #FFFFFF + shadow | #1F1E1D + 1px ring |
| `subtle` / `hover` | #F1EFEC | #1F1E1D / #232221 |
| `selected` | #EBE8E4 | #2A2927 |
| `border` | #E6E3DE | #2A2927 |
| `border-strong` | #D6D2CB | #3A3835 |
| `fg` | #1A1918 | #ECEAE6 |
| `muted` | #6B6762 | #A19C94 |
| `faint` | #9A958E | #6F6B65 |

**Accent, vermilion** #C8462B (dark #E06446). It is used only for primary buttons, the focus ring, the active nav marker and the strongest objection on the decision card, nowhere else. The current tab and the selected list row are marked in `fg`, not in vermilion.

**Status** colors are desaturated. Each has a tint (`*-subtle`) for chip and notice backgrounds.

| Tone | Light | Dark | Icon |
|---|---|---|---|
| success | #2F7D57 | #56AE80 | CircleCheck |
| warning | #B07A12 | #D5A043 | CircleAlert / Hourglass |
| danger | #B42318 | #EC6A5C | CircleX |
| info | #3B6FB6 | #74A1E2 | CircleDot |
| neutral | `faint` | `faint` | Circle |

Chip labels stay in `fg`. Only the icon carries the tone, so the chip text always passes contrast.

**Agent hues.** Eight muted hues, `--glyph-0` to `--glyph-7`, with one set per theme. None of them is vermilion.

## Shape, space and elevation

- Radius: 6px for controls, 8px for panels, 10px for dialogs. Corners nest concentrically: a panel holds 6px controls with its padding in between.
- Spacing is on a 4px base: 4 / 8 / 12 / 16 / 20 / 24 / 32 / 48.
- Elevation in light mode is a two-layer shadow on popovers and dialogs, plus a 1px hairline on panels. In dark mode it is a lighter surface plus a 1px ring, with no drop shadow.
- No gradients, no emoji, no decorative illustration.

## Density

- Comfortable rows are 40px. Compact rows are 32px.
- The setting lives in the user menu and on the Account page. It is persisted in `localStorage` and applied as `<html data-density>`. Tables read `--row-h` and `--cell-y`.

## Controls and targets

- Buttons come in primary, secondary, ghost and danger. Sizes are sm 28px, md 32px and lg 40px.
- Icon-only buttons carry an `aria-label`.
- A loading button shows a spinner and keeps its label.
- On touch screens (`pointer: coarse`) every control grows to 44px. On desktop no target is smaller than 24px.
- Icons are lucide at 16px with a 1.5 stroke.

## Shell

**Sidebar**
- 248px wide. It collapses to a 56px icon rail (persisted), and becomes a drawer below 1024px.
- Top: the workspace switcher shows the org tile, name and role, and switches orgs with `POST /api/me/org`.
- Primary items: Home, Inbox (badge = pending cards + pending check-ins), Extensyvs, Action items, Ledger.
- An "Organization" group follows: People, Documents, Insights, Integrations, Settings. It only lists what the role can use.
- Footer: the time-returned meter, help and shortcuts, and the user menu (profile, organization settings, theme, density, sign out).
- Guests see only Extensyvs and Inbox.

**Top bar**
- 48px tall.
- Holds the breadcrumbs, "Search or jump to… ⌘K", the live connection dot (its popover shows model, agent engine and bus) and "New Extensyv". The New Extensyv button is hidden for auditors and guests.

**Keyboard**
- ⌘K or Ctrl+K opens the command palette. It jumps to Extensyvs and pages, and runs actions: new Extensyv, open inbox, toggle theme, toggle density, switch organization.
- `g h / g i / g m / g a / g l` navigate. `?` opens the shortcuts dialog.
- In the Inbox, `j / k` move, `Enter` opens, and `a / o / t` approve, object or take over.

## Signature details

**Agent identity glyph**
- Every person's agent gets one of 16 geometric marks in one of 8 hues, derived from an FNV-1a hash of the user id.
- Wherever an agent acts (Room messages, the Agents panel, ledger rows whose actor is `agent:<id>`), its avatar shows the initials inside a 1.5px ring in the agent's hue, with the glyph as a small badge at the lower right.
- Humans show plain initials. The tooltip ("Alice Chen's agent", with lucide `Bot`) is the only place the bot icon appears.

**Round rail**
- A sticky stepper at the top of the Room thread: Sealed · Reveal · Evidence · Objections · Revision · Card.
- Completed rounds are checked and the current round has a ring. A skipped round has a dashed marker and a struck-through label.
- The glyphs of agents working right now pulse under their round. The rail is derived from message rounds and the `agent_working` events.

**Decision memo card**
- Header: To / From / Re / Due lines with small-caps labels.
- The Newsreader title comes next, then the recommendation as the lead paragraph and a three-fact strip (agent agreement, stakes, reversibility), then one line saying how many of the agents argued from a mandate their person wrote.
- Options are a tight table with tabular figures. The recommended row is checked.
- The strongest objection sits in the right margin behind a 2px vermilion rule, labelled "Strongest objection". On narrow cards it stacks below the lead.
- Blockers are listed with an hourglass icon.
- The actions form a bottom toolbar with keyboard hints.
- The login page shows a real card rendered by the same component.

**Time returned**
- The sidebar footer reads "6.5 h returned this month" with the change against last month at the right ("+2 h vs last month").
- Under it is a line chart of hours returned per calendar month, at most six, from the first month with data to the current one. It has a zero baseline, a dashed line at a round top value (both labelled), a month name under every point, and a hover title with the exact hours. The current month's point is larger and solid. A month with no data is plotted at 0, not skipped.
- The line and its points are neutral (`--fg`). The accent stays reserved for the objection.
- Admins and auditors get it from `GET /api/trust/org`. Others get it from `GET /api/trust/me` when the server reports it. Otherwise the meter is hidden.

## States

- Skeletons mirror the content they replace and wait 200ms before showing.
- Empty states are an icon, one sentence and the primary next step.
- Errors say what failed and offer "Try again". The line under the message depends on the kind of failure (`lib/errors.ts`).
- The ghost is the only mischief: empty states where nothing is due (`EmptyState ghost`), the 404, and the crash screen. It never replaces the message, the next step or the retry.
- Unknown addresses show a 404 page inside the shell. A render crash shows a full-page fallback (`ErrorBoundary`).
- Endpoints a server does not have yet (404) hide their block instead of erroring.
- Toasts and new Room messages are announced through `aria-live`.
- `prefers-reduced-motion` turns animation off.
- `color-scheme` and `theme-color` follow the resolved theme.
