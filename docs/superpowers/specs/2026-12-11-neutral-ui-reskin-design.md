# Neutral UI: a calm, verifiable group-chat interface

Status: reviewed, awaiting approval · Owner: Gideon · Board: GI-004 · Related: #49

## Why

Kevin's concept for Zof Neutral is a room where people and their coding agents (Claude Code, Codex)
work in one thread and Zof verifies what they change: "@Zof, check this" → a live checklist → a
verdict (Hold) → evidence (the ledger) → read aloud → retest. Amin and Delight have built the
behaviour on `dev` (#43–#48). This work gives Neutral its own interface, based on the Arcas design
language (our own product), so a room reads like that concept film. **The backend does not change.**

## Goals

1. Neutral looks like one quiet, precise product: Arcas's monochrome palette, type scale, radii and
   motion, in dark and light.
2. In a room, you can tell at a glance who is speaking: each person shows their initials and email
   identity, and each agent its logo and name.
3. Zof's work reads as in the video: a checking row while it runs, a result card (Passed, Failed,
   Inconclusive for now; Pass, Hold, Block once the Control Plane verdict exists), an evidence card,
   and a Read aloud control.
4. `@` can address people and agents in the room, not only files and sessions.

## Non-goals

- No backend, API, database or protocol changes. Anything that needs one becomes a board item for
  its owner.
- No new verification behaviour; the receipts, check flow and advisory chat from #43–#48 stay as they are.
- Not the two-agents-in-one-room feature (Amin, #49 item 4). The UI must not block it either.
- No change to Omnigent's other screens beyond what the theme change restyles.
- Future board items, not this work: people's display names on session grants (backend); a
  policy-verdict field on Zof's check result from the Control Plane (GI-003); per-check results from
  the verifier (Delight); typing indicators for people.

## Anti-goals (a failure even if it works)

- Colour as the only signal: every verdict and identity colour also has a word or name.
- Clutter: one accent per view, no new badges or dots beyond those listed here.
- Breaking Amin's or Delight's work: receipts, speaker logos and the Zof check action keep working
  and their tests stay green.
- A hard fork of `web/`: we change it in place so upstream fixes still merge.

## Constraints

- Code lives in `web/` (React 18, Vite, Tailwind 4, Radix, lucide icons). Arcas is React 19; ported
  components must not use React 19-only APIs.
- Colours come only from theme tokens; no raw hex in components.
- WCAG AA contrast for every text tier on every surface, in both themes, checked by a test.
- Keyboard first; respect reduced motion.
- Every PR is checked at 390, 640, 768, 853, 1024 and 1440 px wide, in both themes.
- Small PRs into `dev`, each with tests; post on the board before touching the chat bubble,
  composer, agent picker or branding (GI-004).

## Approaches considered

1. **Reskin Neutral's existing web app in place (chosen).** Move the default palette onto Arcas's
   values, then port Arcas parts one at a time. Ships in small PRs, keeps teammates' work, and the
   app works at every step.
2. **A new web app from Arcas's shell on Neutral's API.** Cleanest look, but it would have to rebuild
   what `web/` already does (about 1,700 components) before it is usable, and it would split from
   Amin and Delight's UI work.
3. **Theme only.** Cheap, but leaves the room without agent identity, verdict or evidence cards,
   which is the point of the video.

## Design

### 1. Theme (PR 1)

The default palette `omni` ("Zof Mono") takes Arcas's values from
`arcas: packages/design-tokens/src/tokens.css`. Two mechanisms, because tokens live in two places:

- **Palette tokens** (`background`, `card`, `muted`, `border`, `primary`, selection colours and the
  swatch metadata) change in the `omni` entry of `web/src/lib/themePalette.ts`; the generator emits
  them as `:not([data-theme])` blocks.
- **Brand tokens outside the palette** (`--primary-cta`, `--foreground-tertiary`, `--destructive`,
  `--success`, `--warning`) live in `web/src/index.css` `:root`/`.dark` and apply to every palette.
  They change only through new hand-written `:root:not(.dark):not([data-theme])` and
  `.dark:not([data-theme])` overrides in `index.css`, never by editing `:root`/`.dark` directly, and
  never through the generator (the existing `index.css.test.ts` keeps `--primary-cta` out of it).
- `--chart-*` and `--brand-accent` stay as they are: `lib/userBadge.ts` uses them for avatar colours.
- Amin's open PR #56 edits the same test lines; it merges before PR 1.

| Neutral token | Dark | Light |
|---|---|---|
| `--background` | `#141414` | `#ffffff` |
| `--card` / `--card-solid` | `#1b1b1b` | `#f7f7f7` |
| `--muted`, `--secondary`, `--accent` | `#222222` | `#efefef` |
| `--popover` | `#2a2a2a` | `#ffffff` |
| `--foreground` | `#f7f7f7` | `#0f0f0f` |
| `--muted-foreground` | `#c0c0c0` | `#4a4a4a` |
| `--foreground-tertiary` | `#999999` | `#676767` |
| `--border` | `#343434` | `#dcdcdc` |
| `--border-strong` | `#4a4a4a` | `#a3a3a3` (kept on purpose: Arcas's `#bcbcbc` is too faint for Neutral's input borders) |
| `--primary`, `--primary-cta`, `--ring` | `#ffffff` | `#0f0f0f` |
| `--destructive` | `#ff8a82` | `#c23236` |
| success / warning tokens | `#5cc78e` / `#e0b25a` | `#26744a` / `#8a6100` |

Also: body text 14px / 1.5, agent prose 13.5px / 1.65, meta 11–12px, mono 11px for IDs and timings;
radii no rounder than 12px except pill buttons and the user bubble (applied in the component PRs, not PR 1, since components set their own radii); Arcas's durations and
`cubic-bezier(0.22,1,0.36,1)` easing. Fonts stay Inter and JetBrains Mono (already shipped).
Other selectable palettes keep exactly the same colours (the type scale, line heights and motion tokens are app-wide and change for every palette): any token a palette does not override is pinned to its old value in that palette, and the shared status hues (success, warning, destructive) change only under the default palette. Checked by diffing the generated CSS for the other palettes. The generated palette CSS is regenerated with
`scripts/generate-theme-palettes.mjs`. A contrast test covers every text tier on every surface in
both themes.

### 2. Speaker identity (PR 2)

Agent replies get a header: logo (from #48's `ReplySpeakerLogo`), name, and a thin identity line in
the agent's hue. A new bounded token family, used only at glyph and hairline size and always next
to the name:

- `--agent-claude` warm orange and `--agent-codex` neutral blue (exact values chosen to pass AA on
  every surface; the test enforces it). Zof has no hue: its mark is monochrome, so green stays
  reserved for Passed and a Zof rule never sits beside a Failed card in a clashing colour.

People's messages use Arcas's user bubble: right-aligned for you, and avatar plus name above it for
others in a shared room. The server knows people only by email, and session grants carry no display
name, so a person shows the existing `lib/userBadge.ts` initials and colour with their email
identity. An unknown author shows "Someone". Claude Code and Claude Agent SDK share the Claude logo
and hue, as in #48. Agents that are running keep their existing running status, restyled; there is no typing indicator
for people (no presence data for it).

### 3. Zof's check, verdict and evidence (PR 3)

These restyle the existing receipt flow from #44; the data and API stay the same.

- **Live checklist:** Arcas's process timeline. The data has no per-check list today, so it shows
  what exists: one "Checking commit `abc1234`…" row with elapsed time while `running`, then the
  settled result. Facts the receipt already holds (charge entries, duplicate count, evidence digest)
  go in the evidence card, not as made-up checks. When the verifier exposes per-check results
  (board item for Delight), the same component renders one row per check.
- **Verdict card:** Arcas's card shape (`rounded-md border bg-card`, max 560px). It shows only what
  the data says: `ZofCheck.status` (`web/src/lib/zofVerification.ts`) is `running`, `passed`,
  `failed` or `inconclusive`, so the card reads **Passed** (success), **Failed** (danger),
  **Inconclusive** (neutral) or **Checking…**, with a one-line reason. The client never turns a
  result into Hold or Block: that is a policy decision, and it shows only when the Control Plane
  verdict lands (GI-003). That needs a new field on Zof's check result, so it is a later board item,
not part of this work. Existing label text such as
  `Zof · Passed` stays, so current tests and screen-reader text keep working.
- **Evidence card:** a frameless result card wrapping a table, for example the order and charge
  entries with amounts aligned right. It has a small header with the run ID in mono and a link to
  the full receipt.

### 4. Read aloud (PR 4)

A "Read aloud" icon button on Zof's verdict and evidence cards, and on agent replies. It uses the
browser's built-in `speechSynthesis` and reads the visible text: the result word, the reason, and
the evidence rows as sentences, worded from whatever columns the evidence has (the payment ledger is
one shape, not the only one). No server, no cost. Accessibility:

- the button's name switches between "Read aloud" and "Stop reading", with `aria-pressed`;
- one voice at a time: starting a reader stops any other, and leaving or unmounting cancels speech;
- never plays on its own;
- support is decided after `voiceschanged` fires, and the button is hidden where there is none;
- the control is always visible on touch (not hover-only), including at 390 px.

### 5. Mentions for people and agents (PR 5)

`@` in the composer lists the room's agents (Zof, plus the room's coding agent from `GET /v1/sessions/{id}/agent`) and people, then files
and sessions as today. The server routes Zof only when the message starts
with `@Zof` (`omnigent/server/zof_workspace_answers.py:50`), so Zof is offered only when `@` is the
first thing in the message; elsewhere the menu does not list it. Choosing a person inserts their
email identity, for readers only, with no notification, since that would need the backend. People
come from the room's message authors and the existing presence list.

## Teammates' tests

Where a PR changes visible text on purpose, the builder updates Amin's or Delight's tests to match
and notes it on the board; behaviour assertions (permissions, receipt identity, routing) never change.

## Left to the builder

- Exact agent hue values, within the AA test.
- How the identity header fits each existing bubble component (`chatBubbleParts`,
  `ReplySpeakerLogo`).
- Whether the checklist reads live state from the existing receipt events or only from the final
  result; use whatever #44 already exposes, without API changes.
- Story and test layout, following `web/`'s existing Storybook and Vitest conventions.
