# Zof Neutral tools under Claude Code's managed-mcp.json

An organization can pin Claude Code's MCP servers with an enterprise
`managed-mcp.json` (`/Library/Application Support/ClaudeCode/managed-mcp.json` on
macOS, `/etc/claude-code/managed-mcp.json` on Linux). While that file exists, Claude
Code loads only the servers it lists. It ignores user, project and plugin servers, and
it refuses `--mcp-config`, which is how Zof Neutral normally hands each claude-sdk and
claude-native session its own tools (`sys_session_*`, `sys_os_*`, skills and the rest).

To keep those tools, add one static `zof-neutral` entry to the file. Zof Neutral sets the
variables it reads for each session, so the same entry serves every session and
every user on the machine.

## The entry

Merge this into the file's `mcpServers` and keep the organization's other servers:

```json
{
  "mcpServers": {
    "zof-neutral": {
      "command": "${ZOF_NEUTRAL_MCP_RELAY_PYTHON}",
      "args": [
        "-I",
        "-m",
        "zof_neutral.harnesses.claude_native.bridge",
        "serve-mcp",
        "--bridge-dir",
        "${ZOF_NEUTRAL_MCP_RELAY_BRIDGE_DIR}"
      ],
      "env": {
        "PYTHONUNBUFFERED": "1",
        "TMPDIR": "${ZOF_NEUTRAL_MCP_RELAY_TMPDIR}",
        "ZOF_NEUTRAL_HARNESS_TMP_PARENT": "${ZOF_NEUTRAL_MCP_RELAY_SOCKET_DIR:-}"
      }
    }
  }
}
```

- Name the entry `zof-neutral`. Sessions call these tools `mcp__zof-neutral__<tool>`, and
  Zof Neutral looks for this name to decide whether the entry is deployed.
- Keep the `${...}` references as written. Claude Code expands them from its own
  environment when it starts:

| Variable | Set by Zof Neutral to |
| --- | --- |
| `ZOF_NEUTRAL_MCP_RELAY_PYTHON` | The Python interpreter that runs Zof Neutral. |
| `ZOF_NEUTRAL_MCP_RELAY_BRIDGE_DIR` | The session's private relay directory, which also holds the relay's access token. |
| `ZOF_NEUTRAL_MCP_RELAY_TMPDIR` | The temporary directory Zof Neutral's relay directories live under. |
| `ZOF_NEUTRAL_MCP_RELAY_SOCKET_DIR` | Where the relay's control socket goes. claude-sdk sessions get a private directory, so a sandbox can grant it without sharing the socket root. claude-native sessions get the configured harness socket root (`ZOF_NEUTRAL_HARNESS_TMP_PARENT`). Empty means the default root. |

An entry deployed before `ZOF_NEUTRAL_HARNESS_TMP_PARENT` was added still works
for unsandboxed sessions. A claude-sdk session in a macOS Seatbelt sandbox
needs that line: without it, the relay can't create its control socket and
exits.

- If managed settings define `allowedMcpServers`, also list
  `{"serverName": "zof-neutral"}` there. Claude Code applies that allowlist to any
  managed entry that uses `${VAR}`, and drops the entry silently when it isn't listed.
- Don't name `zof-neutral` in `deniedMcpServers`. The denylist wins over the allowlist,
  and Claude Code drops a denied entry just as silently. Zof Neutral reads only
  `managed-mcp.json`, not this policy, so with the entry denied or left off the
  allowlist, sessions start without Zof Neutral's tools and without the missing-entry
  warning. claude-sdk tells the model that a missing `mcp__zof-neutral__` tool means the
  managed server didn't load, so it reports that instead of retrying.

> **Security note.** This entry hands its executable (`${ZOF_NEUTRAL_MCP_RELAY_PYTHON}`)
> and its tool surface (the bridge directory) to whatever environment launches Claude
> Code. A Claude started separately can set these variables and run another program
> under the approved `zof-neutral` name. An organization that needs an
> administrator-fixed tool catalog shouldn't deploy this entry.

## What happens

- **With the entry:** claude-sdk sessions start with Zof Neutral's tools, and
  claude-native sessions get them back.
- **Without it:** sessions still start, but without Zof Neutral's tools. The runner
  logs a warning that points to this page.
- **Outside Zof Neutral:** a plain `claude` started by hand doesn't have these
  variables, so `claude mcp list` reports the `zof-neutral` entry as failed to connect.
  Nothing else is affected.
- **In a Linux bubblewrap sandbox:** each claude-sdk Claude Code process can read the
  managed config directory and use only its own session's relay directory. Other
  sessions' relay directories stay hidden.

`/mcp` in a Zof Neutral session lists only the servers in `managed-mcp.json` while the
file exists, because those are the only ones Claude Code loads. The `zof-neutral` entry
itself is never listed. To report sign-in state for the managed servers, see
[MCP_AUTH_STATUS.md](MCP_AUTH_STATUS.md).

## Tool call time limit

Through this entry, each Zof Neutral tool call runs in the relay with a budget of 300
seconds of active work. Time spent waiting for an approval doesn't count. When a
call runs past it, Zof Neutral asks the tool to stop and returns an error: "Zof Neutral
tool dispatch timed out after 300s of active work (approval waiting excluded).
Cancellation requested; completion is unknown." The work may have finished in
part, so check its effects before retrying. This applies even to a tool given a
longer timeout of its own, such as a `sys_os_shell` command. No setting changes
the budget. Claude Code's own MCP tool timeout (`MCP_TOOL_TIMEOUT`, or a
per-server timeout) also applies, so whichever is shorter ends the call.

Without a managed file, claude-sdk runs Zof Neutral's tools in-process, where this
relay budget doesn't apply.
