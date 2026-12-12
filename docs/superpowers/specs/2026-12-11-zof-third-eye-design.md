# Zof third eye: invite card and nudge

## When the client may intercept an @Zof message

The server answers a leading `@Zof` itself (`zof_speaker.direct_question` → `answer_as_zof`). It
can only reply "Zof isn't set up on this server yet." when `load_settings()` is `None`
(`zof_neutral/server/zof_speaker.py:299`, `zof_neutral/zof/copilot_client.py:29`). The client sees that
fact without anything new: `GET /v1/harnesses` drops the `zof` row exactly then
(`zof_neutral/harness_plugins.py:1296`). `ask_zof_available` is runner-only and not exposed to the web.

| `zof` harness row         | `enabled_connections` has `zof` | `/v1/connections/zof/status`  | Card                                        |
| ------------------------- | ------------------------------- | ----------------------------- | ------------------------------------------- |
| absent                    | no                              | (not asked)                   | Set up Zof (server)                         |
| absent                    | yes                             | `disconnected`                | Connect Zof (admin) / Ask an admin (others) |
| present, loading or error | any                             | any                           | no intercept                                |
| absent                    | yes                             | `connected`, loading or error | no intercept                                |

A connected person can still get a private workspace answer without the copilot
(`zof_workspace_answers.workspace_turn`), so we let that turn through. The boot fallback and the
failed-probe `FALLBACK_SERVER_INFO`, and a harness answer with no `data` list, are unknown. We
intercept only when every fact is known; unknown runs today's path. Rooms (#66): the room's
`GET /sessions/{id}/members` `zof` (service or verification answers there) must be false; loading or
an error is unknown, a 404 (no rooms) is false. Room member `room_agent_changes` count as file changes.

The match is the server's `ADDRESS` rule, `^\s*@zof(?=[\s,:!?]|$)` case-insensitive
(`zof_workspace_answers.py:50`). A message with attachments or a reply quote is never intercepted:
the server only takes a single text block as a direct question.

## Where

- Send: `ChatPage.onSend` is `useZofThirdEyeSend`. Intercepted text never reaches the store's
  send/queue; it becomes a local invite (per session, lost on reload) anchored to the last block,
  placed there as a `zof_third_eye` block so it keeps time order. "Send to the agent instead" sends it
  through the usual path.
- Server: PR #66 (rooms routing) rewrites routing; the server should also refuse to forward an
  unanswerable `@Zof` (requested on #66). This client change needs no server change.

## Admin

`/v1/me` (`users.is_admin`) decides Connect vs Ask an admin; no actions show until it answers. Note: the Settings Zof
connection is per person today (`routes/connections_zof.py` only needs a browser session), so a
member could connect too; the variant follows the approved design until the Control Plane connect
flow decides who owns a room's connection.

## Changed files

A `tool_group` call changed files when it has output (inline, or a `tool_result` with its callId, as
history loads) and `getFileEditDiff` returns a file (Edit/Write/apply_patch, incl. Codex
`fileChange`), or it is Codex's non-empty `turn_diff`. The nudge shows while the first such reply is in the latest turn and no
turn runs, so once per room. Dismissal: localStorage `zof:third-eye-nudge-dismissed:<sessionId>`.
