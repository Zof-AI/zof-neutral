# Zof third eye: invite card and nudge

Owner-approved mockup: `ThirdEye.dc.html` (Lens character, three card variants, one nudge line).

## When the client may intercept an @Zof message

The server answers a leading `@Zof` itself (`zof_speaker.direct_question` → `answer_as_zof`). It
can only reply "Zof isn't set up on this server yet." when `load_settings()` is `None`
(`omnigent/server/zof_speaker.py:299`, `omnigent/zof/copilot_client.py:29`). The client sees that
fact without anything new: `GET /v1/harnesses` drops the `zof` row exactly then
(`omnigent/harness_plugins.py:1296`). `ask_zof_available` is runner-only and not exposed to the web.

| `zof` harness row         | `enabled_connections` has `zof` | `/v1/connections/zof/status`  | Card                                        |
| ------------------------- | ------------------------------- | ----------------------------- | ------------------------------------------- |
| absent                    | no                              | (not asked)                   | Set up Zof (server)                         |
| absent                    | yes                             | `disconnected`                | Connect Zof (admin) / Ask an admin (others) |
| present, loading or error | any                             | any                           | no intercept                                |
| absent                    | yes                             | `connected`, loading or error | no intercept                                |

A connected person can still get a private workspace answer without the copilot
(`zof_workspace_answers.workspace_turn`), so we let that turn through. The boot fallback server
info is treated as unknown. We intercept only when every fact is known; unknown runs today's path.

The match is the server's `ADDRESS` rule, `^\s*@zof(?=[\s,:!?]|$)` case-insensitive
(`zof_workspace_answers.py:50`). A message with attachments or a reply quote is never intercepted:
the server only takes a single text block as a direct question.

## Where

- Send: `ChatPage.onSend` asks `zofThirdEyeSend` first. Intercepted text is never passed to the
  store's `send`/queue. It becomes a local, unsent item in `zofThirdEyeStore` (per session, lost on
  reload by design) that `Transcript` renders after the bubbles: the person's message, then the card.
- Server: PR #66 (rooms routing) rewrites routing; the server should also refuse to forward an
  unanswerable `@Zof` (requested on #66). This client change needs no server change.

## Admin

`useIsAdmin()` (`/v1/me`, `users.is_admin`) decides Connect vs Ask an admin. Note: the Settings Zof
connection is per person today (`routes/connections_zof.py` only needs a browser session), so a
member could connect too; the variant follows the approved design until the Control Plane connect
flow decides who owns a room's connection.

## Changed files

An agent reply changed files when a `tool_group` execution has output and `getFileEditDiff`
(`web/src/lib/toolEditDiff.ts`) returns at least one file (Edit/MultiEdit/Write/apply_patch and the
Codex `fileChange` shape). The nudge shows while the first such reply is in the latest turn and no
turn runs, so once per room. Dismissal: localStorage `zof:third-eye-nudge-dismissed:<sessionId>`
(no per-session preference store exists).
