# Neutral UI Reskin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Zof Neutral's web app the Arcas design language and make Zof's work in a room read like Kevin's concept film, without any backend change.

**Architecture:** Change `web/` in place in five PRs into `dev`, one per task group: theme tokens, speaker identity, Zof result and evidence cards, read aloud, and people/agent mentions. Each PR is green on its own and leaves the app working.

**Tech Stack:** React 18, TypeScript, Vite, Tailwind 4, Vitest + Testing Library, Storybook, oxlint, prettier.

**Spec:** `docs/superpowers/specs/2026-12-11-neutral-ui-reskin-design.md`

## Global Constraints

- No backend, API, database or protocol change. If a task seems to need one, stop and post a board item.
- Colours only from CSS tokens; no raw hex in components (`.tsx`).
- WCAG AA (4.5:1) for every text tier on every surface it lands on, dark and light, enforced by tests using `web/src/lib/colorContrast.ts`.
- Colour is never the only signal: every verdict and identity colour sits next to a word or name.
- The client never shows Hold or Block; result words come only from `ZofCheck.status`.
- No React 19-only APIs (the app is React 18).
- Respect `prefers-reduced-motion`.
- Check every PR visually at 390, 640, 768, 853, 1024 and 1440 px, dark and light.
- Other palettes (`dracula`, `github`, `catppuccin`, `gruvbox`, `solarized`, `nord`) keep exactly the same colours; the type scale is app-wide.
- Amin's and Delight's behaviour assertions (permissions, receipt identity, routing) never change. Visible-text assertions may be updated when a task changes the text on purpose; note it on the board.
- Gate for every PR, run from `web/`: `pnpm exec vitest run <touched test files>`, then `pnpm test`, `pnpm type-check`, `pnpm lint`, `pnpm format:check`, `node scripts/generate-theme-palettes.mjs --check`.
- Every PR targets `dev`, names the board item GI-004, includes the real gate output, and gets an independent review before merge.
- Before PR 1: Amin's open PR #56 (edits `src/index.css.test.ts`) must be merged; rebase onto it.

## Review Focus

1. **Another palette selected:** a user on Nord or Dracula sees the same colours (only the app-wide type scale changes). Test: generated CSS for every non-`omni` palette is byte-identical to `dev` (Task 1).
2. **A result with no ledger, such as an inconclusive run or a non-payment scenario:** the cards and read aloud still render and speak sensibly, with no empty table or "undefined". Tests in Tasks 3 and 4.
3. **A browser without speech support, or one where voices load late:** no dead button; it appears after `voiceschanged`. Test in Task 4.
4. **`@` typed mid-sentence:** Zof is not offered, so no one sends an `@Zof` that silently does nothing. Test in Task 5.
5. **A shared room with an unknown author:** a message with no `created_by` shows "Someone", never an empty name. Test in Task 2.

---

### Task 1: Theme — Arcas values on the default palette (PR 1)

**Files:**
- Modify: `web/src/lib/themePalette.ts` (the `omni` entry: `light`/`dark` swatches and `tokens.light`/`tokens.dark`, including selection colours)
- Modify: `web/src/index.css` (new `:root:not(.dark):not([data-theme])` and `.dark:not([data-theme])` blocks after the existing `:root`/`.dark` blocks; type, radius and motion tokens)
- Regenerate: `web/src/themePalettes.generated.css`
- Test: `web/src/lib/themePalette.test.ts`, `web/src/index.css.test.ts`, new `web/src/lib/omniTheme.test.ts`

**Interfaces:**
- Produces: CSS variables used by later tasks: `--success`, `--warning`, `--destructive`, `--foreground-tertiary`, `--duration-quick: 150ms`, `--duration-fast: 250ms`, `--ease-smooth-out: cubic-bezier(0.22,1,0.36,1)`.

- [ ] **Step 1: Write failing tests in `omniTheme.test.ts`**
  - `omni palette matches Arcas values`: for `PALETTES.find(p => p.id === "omni")`, assert the values in the spec's table §1. Dark: background `#141414`, card and cardSolid `#1b1b1b`, muted/secondary/accent `#222222`, popover `#2a2a2a`, foreground `#f7f7f7`, mutedForeground `#c0c0c0`, border `#343434`, borderStrong `#4a4a4a`, primary `#ffffff`. Light: background `#ffffff`, card `#f7f7f7`, muted/secondary/accent `#efefef`, popover `#ffffff`, foreground `#0f0f0f`, mutedForeground `#4a4a4a`, border `#dcdcdc`, borderStrong `#a3a3a3`, primary `#0f0f0f`.
  - `default-only brand overrides exist`: parse `index.css`. Assert `.dark:not([data-theme])` sets `--destructive: #ff8a82`, `--success: #5cc78e`, `--warning: #e0b25a`, `--foreground-tertiary: #999999`, `--primary-cta: #ffffff`. Assert `:root:not(.dark):not([data-theme])` sets `#c23236`, `#26744a`, `#8a6100`, `#676767`, `#0f0f0f`. Assert the plain `:root` and `.dark` values of those tokens are unchanged from `dev`.
  - `every text tier passes AA on every omni surface`: for each theme, every pair of {foreground, mutedForeground, foreground-tertiary, success, warning, destructive} × {background, card, muted, popover} gives `contrastRatio >= 4.5`.
  - `other palettes unchanged`: the generated CSS blocks for every non-`omni` palette equal a snapshot taken from `dev` before this task (`toMatchSnapshot`).
- [ ] **Step 2: Run `pnpm exec vitest run src/lib/omniTheme.test.ts`.** Expected: FAIL on the value assertions. The snapshot test writes its baseline. Commit the baseline snapshot alone first: `test(web): snapshot non-default palettes before the reskin`.
- [ ] **Step 3: Implement.** Set the `omni` tokens and swatches, and add the two default-only override blocks in `index.css`. Add `--duration-micro: 80ms`, `--duration-quick: 150ms`, `--duration-fast: 250ms`, `--duration-medium: 350ms`, `--ease-smooth-out` to the `@theme` block. Set body text to 14px / 1.5, agent prose (`.chat-markdown`) to 13.5px / 1.65, and keep radii at most 12px except pill buttons and the user bubble. Do not touch `--chart-*`, `--brand-accent` or any other palette. Run `node scripts/generate-theme-palettes.mjs`.
- [ ] **Step 4: Run the new test, then the full gate.** Expected: all pass. Existing `index.css.test.ts` and `themePalette.test.ts` stay green, and the palette `--check` passes.
- [ ] **Step 5: Visual check.** Open a room in `pnpm dev` at the six widths, dark and light, with screenshots of the transcript, composer, sidebar and settings palette picker in the PR body. Also select Nord and confirm its colours are unchanged (the tighter line height is expected).
- [ ] **Step 6: Commit** `feat(web): Arcas colours, type and motion on the default palette`, then open PR 1.

### Task 2: Speaker identity (PR 2)

**Files:**
- Modify: `web/src/components/blocks/ReplySpeakerLogo.tsx` (header layout: logo, name, identity rule)
- Modify: `web/src/components/blocks/BlockRenderer.tsx:955-970` (render the header in place of the bare logo when `item.speaker` is set)
- Modify: `web/src/components/chat/chatBubbleParts.tsx` (user bubble around `:1225-1300`: avatar and name above the bubble for others in a shared room)
- Modify: `web/src/index.css` (tokens `--agent-claude`, `--agent-codex` in `:root` and `.dark`)
- Test: `web/src/components/blocks/ReplySpeakerLogo.test.tsx` (new), `web/src/components/chat/chatBubbleParts.test.tsx`

**Interfaces:**
- Consumes: `ReplySpeaker` from `web/src/lib/conversationItems.ts:72`; `userInitials(userId)` and `userColor(userId)` from `web/src/lib/userBadge.ts`; `shouldShowAuthorBadge(author, viewerId, isSessionShared)` from `chatBubbleParts.tsx`.
- Produces: `export function ReplySpeakerHeader({ speaker }: { speaker: ReplySpeaker })` in `ReplySpeakerLogo.tsx`; `export function speakerHue(speaker: ReplySpeaker): string | null` returning `"var(--agent-claude)"` for both Claude speakers, `"var(--agent-codex)"` for Codex, and `null` for Zof.

- [ ] **Step 1: Write failing tests.**
  - `ReplySpeakerHeader shows logo and visible name`: for each of `"Claude Code"`, `"Claude Agent SDK"`, `"Codex"`, `"Zof"`, `getByText(speaker)` is visible and the img has `alt=""`.
  - `speakerHue`: Claude → `var(--agent-claude)` for both, Codex → `var(--agent-codex)`, Zof → `null`.
  - `agent hues pass AA`: `--agent-claude` and `--agent-codex` reach ≥ 4.5:1 on omni background, card and muted surfaces, dark and light. Read the values from `index.css`, as in Task 1.
  - In `chatBubbleParts.test.tsx`, `shows author name above others' bubbles in a shared room`: the name text equals the author id, with initials from `userInitials`. `shows "Someone" for an unknown author in a shared room` covers a bubble without `createdBy` from a non-viewer. `no author header on own messages` stays as is.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `ReplySpeakerHeader` is a row with the 20px logo, the name in 12px `text-muted-foreground`, and a 1px rule in `speakerHue` when it is non-null. `BlockRenderer` renders it above the text and drops the absolute-positioned logo padding. Keep `role="group"` and `aria-label="Reply from …"`. For the user bubble, follow Arcas `user-bubble.tsx`: `max-w-[min(560px,100%)] rounded-2xl border border-border bg-card px-3.5 py-2.5`, right-aligned, with an 11px name above for others. Pick hue values that pass the test (start near Claude `#d97757` and Codex `#7aa2f7` in dark, and darken for light).
- [ ] **Step 4: Run the tests, then the gate.** Expected: pass. Update `chatBubbleParts.test.tsx` or BlockRenderer text assertions only where the visible layout changed on purpose.
- [ ] **Step 5: Visual check** at the six widths, with a shared room holding Codex, Claude and Zof replies and another person's message.
- [ ] **Step 6: Commit** `feat(web): speaker header and author names in rooms`, then open PR 2.

### Task 3: Zof result and evidence cards (PR 3)

**Files:**
- Create: `web/src/components/chat/ZofResultCard.tsx`
- Modify: `web/src/components/chat/ZofCheckAction.tsx` (`ZofResultMessage` at `:190` renders `ZofResultCard`; `CheckReceipt` and `ReceiptDetails` keep their behaviour but use the new card's parts)
- Test: `web/src/components/chat/ZofResultCard.test.tsx` (new), `web/src/components/chat/ZofCheckAction.test.tsx`
- Story: `web/src/components/chat/ZofResultCard.stories.tsx`

**Interfaces:**
- Consumes: `ZofCheck` from `web/src/lib/zofVerification.ts:9`; `checkLabel(check)`, exported from `ZofCheckAction.tsx` for this.
- Produces:
  - `export function ZofResultCard({ check, startedAt }: { check: ZofCheck; startedAt?: number })`
  - `export function resultTone(status: ZofCheck["status"]): "success" | "danger" | "neutral"` (passed → success, failed → danger, inconclusive and running → neutral)
  - `export function evidenceRows(check: ZofCheck): { label: string; value: string }[]`, used by Task 4 for speech.

- [ ] **Step 1: Write failing tests.**
  - `checking row while running`: a running check shows `role="status"` with text `Checking commit abc1234…`, using the first 7 characters of `check.commit`, and an elapsed time when `startedAt` is given.
  - `result word and tone`: passed shows "Passed" with `data-tone="success"`, failed "Failed"/`danger`, inconclusive "Inconclusive"/`neutral`. Exactly one of these words is shown, and never "Hold" or "Block".
  - `label text kept`: the heading still matches `/^Zof · (?:Passed|Failed|Inconclusive)$/`.
  - `evidence table for a payment check`: given two `ledger_entries` of USD 2500 each, the table has two rows `LED-001`/`USD 25.00` and `LED-002`/`USD 25.00`, plus "Duplicate charges: 1" when `duplicate_charges` is 1. Amounts are right-aligned.
  - `no ledger`: an inconclusive check with no `ledger_entries`, `order_id` or charges renders the reason, run ID and receipt link, and no table element.
  - `evidenceRows` gives the same rows in reading order: repo and commit, reason, order, each charge, totals, run.
  - Keep all existing `ZofCheckAction.test.tsx` behaviour assertions green.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement `ZofResultCard`.** Use the Arcas card shape: `rounded-md border border-border bg-card px-3 py-2.5 max-w-[560px]`. The header is "Zof", then the result word coloured by `resultTone` via `text-[var(--success)]` etc., then the reason. The evidence section is a frameless table with mono IDs. The receipt link is at the bottom. While running, show a single process row with the elapsed time in mono 11px, with motion only when reduced motion is off. Remove the hard-coded "Payment retry after a lost response" line from `ZofResultMessage`, since the scenario comes from the data.
- [ ] **Step 4: Run the tests, then the gate.** Expected: pass.
- [ ] **Step 5: Stories and visual check.** Stories cover running, passed, failed with two charges, inconclusive with no ledger, and a long repo name at 390 px. Run the visual check at the six widths in both themes.
- [ ] **Step 6: Commit** `feat(web): Zof result and evidence cards`, then open PR 3.

### Task 4: Read aloud (PR 4)

**Files:**
- Create: `web/src/lib/readAloud.ts`
- Create: `web/src/components/ReadAloudButton.tsx`
- Modify: `web/src/components/chat/ZofResultCard.tsx` (button in the card header)
- Modify: the assistant message action row in `web/src/components/chat/chatBubbleParts.tsx`, next to copy
- Test: `web/src/lib/readAloud.test.ts`, `web/src/components/ReadAloudButton.test.tsx`

**Interfaces:**
- Consumes: `evidenceRows(check)` and `resultTone` from Task 3.
- Produces:
  - `export function zofCheckSpeech(check: ZofCheck): string`
  - `export function useReadAloud(): { supported: boolean; speakingId: string | null; speak(id: string, text: string): void; stop(): void }`. It uses one shared module-level controller, so only one voice plays at a time.
  - `export function ReadAloudButton({ id, text }: { id: string; text: string })`

- [ ] **Step 1: Write failing tests**, with `window.speechSynthesis` and `SpeechSynthesisUtterance` mocked.
  - `zofCheckSpeech` for the failed payment check reads: "Zof result: Failed. {reason}. Charge LED-001, 25 US dollars. Charge LED-002, 25 US dollars. Duplicate charges: 1." For a check with no ledger it reads only the result, the reason and "Run {run_id}", with no "undefined".
  - `button name toggles`: the name is "Read aloud" with `aria-pressed="false"`, and after a click it is "Stop reading" with `aria-pressed="true"`. A second click calls `speechSynthesis.cancel`.
  - `one voice at a time`: starting a second button cancels the first, and the first returns to `aria-pressed="false"`.
  - `cancels on unmount`: unmounting a speaking button calls `cancel`.
  - `never auto-plays`: rendering never calls `speak`.
  - `late voices`: with `getVoices()` empty at mount, the button is hidden. After a `voiceschanged` event with voices, it appears.
  - `no speech support`: with `speechSynthesis` undefined, the button is hidden and nothing throws.
  - `visible on touch`: the button has no hover-only visibility class. Assert that its class list has no `opacity-0` or `group-hover:` pattern.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Follow the signatures above. Speech text comes from `zofCheckSpeech` for Zof cards and from the reply's plain text for agent replies (markdown stripped with the existing copy-text helper). Also stop speech when the route changes.
- [ ] **Step 4: Run the tests, then the gate.** Expected: pass.
- [ ] **Step 5: Manual check** in Chrome and Safari. Read a failed card aloud, stop it, switch to another card mid-sentence, and check at 390 px that the button is visible and reachable by keyboard.
- [ ] **Step 6: Commit** `feat(web): read aloud for Zof cards and agent replies`, then open PR 4.

### Task 5: Mentions for agents and people (PR 5)

**Files:**
- Create: `web/src/lib/roomMentions.ts`
- Modify: `web/src/components/FileMentionMenu.tsx` (new "Agents" and "People" sections above Sessions)
- Modify: the `FileMentionMenu` host in `web/src/pages/ChatPage.tsx:5371` (pass room agents and people; insert text on pick)
- Test: `web/src/lib/roomMentions.test.ts`, `web/src/components/FileMentionMenu.test.tsx`

**Interfaces:**
- Consumes: `MentionState` from `web/src/lib/composerMentions.ts:14`; the session agent the page already loads (`GET /v1/sessions/{id}/agent`, mapped to `ReplySpeaker` with the existing `nativeCodingAgents` mapping); message authors (`createdBy` on bubbles) and the presence list behind `PresenceAvatars`.
- Produces:
  - `export interface RoomMention { kind: "agent" | "person"; label: string; insert: string }`
  - `export function roomMentions(input: { agent: ReplySpeaker | null; authors: string[]; present: string[]; viewerId: string | null; mentionStart: number }): RoomMention[]`
  - New `FileMentionMenu` props: `roomMentions?: RoomMention[]` and `onPickRoomMention?: (m: RoomMention) => void`

- [ ] **Step 1: Write failing tests.**
  - `Zof offered only at message start`: with `mentionStart` 0 (after leading whitespace is trimmed), the list includes `{kind:"agent", label:"Zof", insert:"@Zof "}`. With `mentionStart` 12 it does not include Zof.
  - `room agent listed`: with agent `"Codex"`, Codex is listed with `insert:"@Codex "`, at any position.
  - `people from authors and presence, deduped, without the viewer`: authors `["a@x.io","b@x.io"]`, present `["b@x.io","c@x.io"]` and viewer `"a@x.io"` give people `b@x.io` and `c@x.io` in that order.
  - Menu test: a bare `@` at the start shows "Agents" (Zof first) and "People" sections above "Sessions". Arrow keys and Enter pick an item and call `onPickRoomMention`.
  - Routing test: picking Zof at the start yields composer text beginning `@Zof `, which matches the server's `^\s*@zof(?=[\s,:!?]|$)`. Assert it against that regex in the test.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `roomMentions` and the menu sections in the existing row style (`ROW_CLASS`). People show their `userInitials` avatar. Picking replaces the `@query` token with `insert`. Picking a person does not notify anyone, and the row's hint text says "Mention (no notification)".
- [ ] **Step 4: Run the tests, then the gate.** Expected: pass. Existing file and session mention tests stay green.
- [ ] **Step 5: Manual check.** In a shared room, type `@` at the start, pick Zof, send "@Zof what should this test assert?" and see Zof answer (#45's route). Type `@` mid-sentence and confirm Zof is absent. Check at 390 px.
- [ ] **Step 6: Commit** `feat(web): mention agents and people in rooms`, then open PR 5.
