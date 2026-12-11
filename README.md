<div align="center">

<img src="docs/images/zof-mark.svg" alt="Zof" width="96" />

# Zof Neutral

### Bring every coding agent into one room. Zof is the third eye that checks the work before you ship.

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
![Status: early](https://img.shields.io/badge/status-early-orange.svg)

</div>

Zof Neutral is an open-source group chat for people and AI agents. Bring Claude Code, Codex, Cursor and your own agents into one room, and ask Zof to verify a change with a test and evidence.

It is for teams that write code with AI coding agents and want one shared place to work, where any check on a change leaves a receipt that everyone in the room can read.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/neutral-home-dark.png" />
    <img src="docs/images/neutral-home-light.png" alt="Zof Neutral: sessions in the sidebar and the new-session screen, with the Zof mark watching the message box" width="900" />
  </picture>
</p>

<p align="center">
  <img src="docs/images/neutral-room.png" alt="A room: Codex added a function, then asking @Zof shows the invite to add Zof as a third eye" width="880" />
  <br />
  <sub>An agent made the change. Asking <code>@Zof</code> in a room without Zof brings in Lens with an invite to add a third eye.</sub>
</p>

<img src="docs/images/zof-lens.svg" alt="Lens, Zof's character, waving" width="120" align="right" />

## Why Zof Neutral

- **A third eye on your agents' work.** Agents say a change works; Zof runs it and shows the evidence. A result is Passed, Failed or Inconclusive, never a guess, and every result has a receipt the whole room can read.
- **Every agent in one room.** Claude Code, Codex, Cursor, OpenCode, Goose, Antigravity, GitHub Copilot, Devin, Kiro, Qwen Code, Kimi Code, Grok Build, Jcode, Hermes, Pi, OpenAI Agents and your own agents defined in YAML. Ask one to review another's work.
- **Any model.** An API key, a Claude or ChatGPT subscription, or any OpenAI- or Anthropic-compatible gateway (OpenRouter, LiteLLM, Ollama, vLLM, Azure).
- **Work together.** Share a room so teammates chat with the agents and watch them work live, co-drive on your machine, or fork the conversation.
- **From any device.** Start in your terminal, continue in the browser, pick it up on your phone. Messages, terminals and files stay in sync.
- **Run anywhere.** On your own machine, on a server with one `docker compose up`, or in cloud sandboxes (Modal, Daytona, E2B, Kubernetes and more).
- **Govern your agents.** Policies pause for your approval before risky actions, cap spend, or limit which tools an agent reaches.

The full list of agents, models, sandboxes and deploy options is in the [Omnigent upstream guide](docs/omnigent-upstream.md).

Zof Neutral is built on [Omnigent](https://github.com/omnigent-ai/omnigent). See [Credits and licence](#credits-and-licence).

## Quick start

These steps run Zof Neutral from source on your own machine. They were checked on macOS.

### What you need

- macOS or Linux. On Windows, use WSL2.
- [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.4 or newer. The repo refuses older versions. uv installs Python 3.12 for you.
- git.
- Node.js 22 or newer, with pnpm (`corepack enable`). The web app's pnpm version does not run on Node.js 20.
- tmux, for Claude Code and Codex terminals (`brew install tmux` or `apt install tmux`). On Linux, also bubblewrap (`apt install bubblewrap`).
- The coding agent you want to use, installed and signed in on your machine. For example, the `claude` or `codex` CLI.

### 1. Install

```bash
git clone https://github.com/Zof-AI/zof-neutral.git
cd zof-neutral
uv sync --extra all --group dev
pnpm install --frozen-lockfile --filter web
```

### 2. Run it

Use three terminals, all in the `zof-neutral` folder.

```bash
# Terminal 1: the server, with accounts turned on
OMNIGENT_AUTH_ENABLED=1 uv run omnigent server
```

The server prints its URL, usually `http://localhost:6767`. If that port is taken, it picks another; use the printed URL in the commands below.

```bash
# Terminal 2: the web app
cd web && pnpm run dev
```

Open the URL it prints (usually `http://localhost:5173`). From a source checkout, `http://localhost:6767` serves only the API, so use the web app's URL. On first start there is no account yet: the web app shows a "Create admin" form where you choose your admin username and password.

```bash
# Terminal 3: sign in from the CLI, then register this machine as a host
uv run omnigent login http://localhost:6767
uv run omnigent host --server http://localhost:6767
```

A host is a machine where agents run. `omnigent login` also saves this server as your default in `~/.omnigent/config.yaml`.

### 3. Connect a coding agent

In the web app, start a new chat. Pick your host, a folder on it, and an agent such as Claude Code, Codex or Cursor. The agent runs on your machine with its own sign-in. That chat is your room.

A room holds one coding agent today. Tag another agent, like `@claude` in a Codex room, and Zof replies that the agent isn't in the room and how to fork the session to it.

### 4. Invite someone to the room

1. Open **Settings → Members → Invite member**. This makes a single-use link. Send it privately. Your teammate opens it and chooses a username and password. Sign-up is invite-only.
2. In the room, choose **Share** and give them **Can edit**.

A server on `localhost` is only reachable from your machine. To work with people elsewhere, run the server where they can reach it. The [Omnigent upstream guide](docs/omnigent-upstream.md) covers deploy options.

### 5. Ask Zof to check a commit

Zof's answers and checks use Zof's hosted service. It is not open to the public yet. The hosted pilot is next on the [roadmap](#status-and-roadmap). Without it, everything above still works. Zof is left out of the agent picker, and `@Zof` replies that Zof isn't set up on this server yet.

With access, an operator sets these on the server:

- **Zof answers:** the Zof service URL, token and tenant ID. The setting names are in [deploy/azure/README.md](deploy/azure/README.md). To show Zof in the agent picker, also set `OMNIGENT_BUILTIN_AGENT_DIRS` to the full path of `deploy/azure/agents/zof`.
- **Personal Zof workspaces:** `ZOF_CONSOLE_ORIGIN`, and `OMNIGENT_CREDENTIAL_CIPHER` set to `vault`, `kms` or `azure` to encrypt each sign-in.
- **Commit checks:** `ZOF_VERIFICATION_URL`, `ZOF_VERIFICATION_TOKEN`, and `ZOF_VERIFICATION_REPO` (the one GitHub repository this server checks, as `owner/repo`).

Then, in a room:

1. Post the full commit link, like `https://github.com/owner/repo/commit/<40-character SHA>`, from the configured repository. Use one commit link per message. A person or an agent can post it.
2. Choose **Reply** on that message and send `@Zof, check this`. You can also use the `@Zof, check this` action on the message. You need edit access to the room.
3. Zof shows "Checking…", then posts the result and its receipt in the room.

## How Zof works in a room

Zof does two different things, and the room always shows which one you got.

**Advice.** Tag `@Zof` anywhere in a message, like `@Zof, how should I test this?` or `thanks @Zof`, to ask a question in a room. The reply always shows Zof's mark. Zof reads the recent messages you can see as background and answers the latest one. Zof's service is told that a commit ID typed in the room is a commit, not a run, and not to name a run or give a Console link that it hasn't looked up. Every answer ends with "This is advice from Zof, not a recorded test result." Advice is never a verdict.

If you type a check request with a commit ID, like `@Zof verify this 1a2b3c4`, Zof does not guess. It tells you to post the full commit link and reply `@Zof, check this`, or that checks aren't set up on this server.

**Recorded verification.** `@Zof, check this` on a posted commit runs a test against that exact commit. Today there is one test: a payment retry after a lost response, which checks that a retried checkout does not charge twice. The result is **Passed**, **Failed** or **Inconclusive**.

**Receipts.** Each result has a receipt in the room. It shows:

- the repository and commit
- the order and each charge in the ledger, with the number of charges and duplicate charges
- the run ID and the SHA-256 of the evidence bundle

Before Zof calls a result Passed or Failed, it downloads the log of the service it tested. It checks that the run and the evidence bundle belong to the posted repository and commit. It checks the log's length and SHA-256, that the service ran the posted commit, and that the log shows the checkout and ledger requests. If the evidence is missing or doesn't match, the result is Inconclusive, or the check does not finish.

**Privacy.** When Zof answers a later question, it sees a receipt only as the room shows it. Private ledger details stay out of the question.

**Your own Zof workspace.** When the server is set up for it, each person can connect their own Zof Console account in **Settings → Integrations → Zof**. Answers from your workspace go only to you, not to the whole room. The server stores each sign-in encrypted, with HashiCorp Vault, AWS KMS or Azure Key Vault.

Replies from Claude Code, the Claude Agent SDK and Codex show their official logo. Zof's replies show Zof's mark.

## Status and roadmap

Zof Neutral is early. New work lands on the `dev` branch first.

**On `dev` today:**

- Shared rooms for people and coding agents, with invites and edit access.
- `@Zof` anywhere in a message gets a direct answer in the room, marked as advice.
- `@Zof, check this` on a posted commit, with the result and a receipt in the room.
- Receipt privacy in Zof's view of room history.
- Personal Zof workspace sign-ins, stored encrypted, including with Azure Key Vault.
- Official logos beside Claude and Codex replies.
- A plain reply when you tag an agent that isn't in the room.
- A plain reply that explains how to check a commit when you type its ID.
- Several coding agents and people in one room: add Claude Code or Codex from the agent list, tag them in order in one message, and ask `@Zof` to test their combined change. See [docs/agents-in-rooms/DESIGN.md](docs/agents-in-rooms/DESIGN.md).

**Next** (tracked in [issue #49](https://github.com/Zof-AI/zof-neutral/issues/49)):

- The room's verdict comes from the company's policy in the Zof Control Plane, with the receipt as evidence.
- A repository per room or company, instead of one per server.
- Read the receipt aloud.
- The hosted pilot.

## Contributing

- Open pull requests against `dev`, not `main`.
- The team coordinates on the team board (private).
- [CONTRIBUTING.md](CONTRIBUTING.md) explains setup, tests and checks. It comes from upstream Omnigent, so read its repository links as this repository.

## Credits and licence

Zof Neutral is built on [Omnigent](https://github.com/omnigent-ai/omnigent), the open-source meta-harness for AI agents. It is a modified version of Omnigent, imported at commit `e4e73c9`. Zof Neutral is not affiliated with or endorsed by the Omnigent project.

The [Omnigent upstream guide](docs/omnigent-upstream.md) keeps Omnigent's README: install options, every supported agent, models, deploys, policies and writing your own agent.

Zof Neutral is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for copyright and third-party notices.
