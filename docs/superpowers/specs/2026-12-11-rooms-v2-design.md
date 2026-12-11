# Rooms v2: private rooms, many agents, asking each other's agents, handoffs

Builds on the rooms design as built (`docs/agents-in-rooms/DESIGN.md`, #66). Issue #49.

## Why

A person invited into a workspace should be able to open their own room, bring as many coding agents as they like, give each one a task, and let Zof sit in the middle and check what they made. When they want, they share the room with one or two teammates. Those teammates can then ask the agents what has been done so far, without interrupting the person.

Two real pains drive this:

- **Collaborating around agents is awkward.** You ask a person what their agent did, they ask the agent, and they paste the answer back. Asking the agent directly is faster and more complete, because the agent remembers every step.
- **Moving work from one agent to another loses context.** When Claude Code finishes or gets stuck, starting Codex means re-explaining the goal and the decisions, and uncommitted files get left behind.

## What exists today (as built in #66)

- A room is an ordinary session. It is private to its creator until they share it with a person (read, edit or manage) or publicly (read only by default).
- Anyone with edit access can add an agent. The agent runs on the adder's own machine with the adder's sign-in, in its own git worktree on branch `neutral/<room>/<key>`. A second agent of the same kind gets the key `claude-2`.
- Tags route in order under a per-room lock. A message for a busy agent waits in the server's saved-input queue.
- Zof merges every agent's snapshot in a temporary worktree and checks the combined change. That merge runs on the room's machine, so it only sees agents on other machines once they push.
- Only Claude Code and Codex can be added.
- "Fork from here" can continue a conversation in another agent. It copies the conversation but not the files, writes no summary, and the Claude → Codex direction has no end-to-end test.

## Goals

1. **Many agents per room, any kind.** Any agent Neutral can run as a session can be added, as many as the person wants, each with a name they choose.
2. **Ask another person's agent.** In a shared room, anyone with access can ask any agent what it has done, why, and what's left, even while it is working.
3. **Changes need the owner's OK.** An agent changes code only when the person who added it asked, or approved someone else's request.
4. **See who is doing what.** A lanes view shows each agent's task, what it is touching, its status and its spend.
5. **Hand work from one agent to another without losing context.** A written brief plus the same branch, so the next agent has both the story and the files.
6. **Work meets in git, and Zof decides what lands.** Conflicts show up early, and Zof checks the combined change before anything merges.

## Non-goals

- Live co-editing of one file by several agents.
- Workspace-wide visibility of private rooms. Private means private.
- Replacing the room's sharing model. We keep read, edit and manage grants.
- Automatic task splitting by Zof. People assign tasks; Neutral helps them see overlaps.

## Anti-goals (a failure even if it works)

- Sharing a room silently hands someone else control of your laptop, your sign-in or your spend.
- Two agents overwrite each other's files.
- A question to an agent interrupts or derails the turn it is running.
- Anything lands without Zof's combined check passing.
- A handoff that looks complete but drops uncommitted work.

## Constraints

- Multi-tenant. No hard-coded workspace, company or repo names. Everything comes from bindings at runtime.
- Fail closed. An unknown permission, a missing grant or an unreadable state never means "allowed".
- No new per-tenant configuration.
- Agents run on the adder's machine and sign-in. Neutral never borrows another person's credentials.
- Spend belongs to the person whose agent spends it. Neutral's existing policies (spend caps, approve before acting) must apply.
- Amin built and owns the rooms code (#66). This design is coordinated with him on the board before building, and each piece lands as its own PR into `dev`.

## Approaches considered

**A. One shared working copy for the room.** Every agent edits the same folder. Simple to picture, and it fails at once: agents overwrite each other, and you can't tell whose change broke the build. Rejected.

**B. The owner creates a session per teammate by hand.** It isolates work, but it pushes the bookkeeping onto people, and nothing connects the sessions. Rejected.

**C. One branch and worktree per agent, git as the only meeting point, Zof as the merge queue (chosen).** This is the pattern public coding-agent tools and CI use: isolated copies, small commits pushed often, and a check on the combined result before anything merges. #66 already gives each agent its own worktree and branch. This design finishes the loop:

- every agent pushes;
- conflicts are found by trial merges;
- Zof checks the combined change and lands it.

**D. Jujutsu (jj) instead of git.** It handles conflicts well, but every user would need a new tool. Not now.

## Design

### 1. Room membership and agents

- **Any agent kind.** The "Add agent" list offers every harness the person's host can run as a native session, not only Claude Code and Codex. The list comes from the host's installed harnesses, so a new harness appears without a code change.
- **Named agents.** When adding an agent, the person can give it a short name, for example "frontend" or "tests". It shows as "Claude Code · frontend" and is tagged as `@frontend` or `@Claude-frontend`. Without a name, the existing `claude-2` keys stay, shown as "Claude Code 2".
- **No limit.** Agents start on their first tag and stop after 15 quiet minutes, as today.

### 2. Asking an agent versus telling it to act

Every message to an agent is one of two kinds:

- **Ask:** a question about the work, such as "what have you done", "why this approach" or "what's left". It never changes files.
- **Act:** anything else.

The rules:

| Sender | Ask | Act |
| --- | --- | --- |
| The agent's adder | Runs | Runs |
| Anyone else with edit access | Runs, read-only | Waits for the adder's approval |
| Read access only | Runs, read-only | Refused, with a message saying why |

- **The adder opts in.** Each agent has a "Let teammates ask" switch, off by default, set by the person who added it. While it is off, asks from anyone else are refused with "Gideon hasn't opened this agent to questions". Asks spend the adder's sign-in and money, so nobody spends them without the adder's say-so.
- **How an ask runs.** The agent answers from its own transcript, its branch's diff and its task. It runs as a read-only turn: tools that write files, run commands or spend beyond a small cap are refused by policy, not by trusting the model. It never interrupts a running turn. It queues behind the current turn, and the room shows "Queued for Codex · frontend (working)".
- **How an act from someone else runs.** It appears in the room as a request card on the adder's side, showing who asked, what, and which agent. The adder clicks Approve or Decline. Approved requests run as normal turns, attributed to both people. A request nobody answers expires after 24 hours and says so.
- **Deciding between ask and act** is done by the server, not the model. A message is an ask only when the sender picks "Ask" in the composer, or the message starts with a question word and the sender isn't the adder. When in doubt it counts as act, and the approval rule applies (fail closed).
- **An ask runs in a throwaway copy, not in the agent's own session.** The server forks the agent's session at its latest reply (the existing fork path), with the agent's branch checked out read-only. The question and answer live in that copy, so they never enter the agent's own context or steer its next turn. The copy is archived after the answer.
- **When the adder's machine is offline.** An ask waits up to 30 minutes for the host, showing "Waiting for Amin's machine". Then it says the machine is offline and stops. No answer is invented on the server.
- **Agents that can't be held to the rules.** An agent kind whose harness has no policy hook for read-only turns can still be added, but asks to it are turned off ("This agent can't answer questions safely") and only its adder can message it. An agent kind that can't report spend shows "spend not reported" in its lane, and the room cap counts its turns instead of dollars.
- **Asking from outside the room.** A person can ask an agent in another room only if they have at least read access to that room. The answer is visible only to the person who asked, as a private reply with a link back. Other members of the asking room never see the source room's content. There is no cross-room act.

### 3. Lanes: who is doing what

A strip at the top of a room shows one row per agent, in the style of Arcas' delegation rows:

```
Running 3 agents · 1 waiting for approval                         Stop all
 ● Claude Code · frontend  Gideon   editing web/src/checkout/*     4m   $0.42
 ● Codex                   Gideon   running tests                  1m   $0.10
 ◐ Claude Code             Amin     waiting: Gideon asked to act    —   $0.00
```

- **Each row shows:**
  - the agent's name and logo, and the adder;
  - a live status line built from its current tool activity;
  - the areas it is touching, from its branch's changed paths;
  - the elapsed time;
  - its spend.
- **Expanding a row** shows that agent's activity timeline and its diff so far.
- **Stop** is shown only to the adder and the room owner.

### 4. Branches, conflicts and landing

```
room branch ─┬─ neutral/<room>/claude     (Gideon's laptop) ─┐
             ├─ neutral/<room>/codex      (Gideon's laptop) ─┤
             ├─ neutral/<room>/claude-2   (Amin's laptop)   ─┼→ Zof: trial merge → test → Land
             └─ neutral/<room>/cursor     (cloud sandbox)   ─┘
```

- **A room branch.** Each room has a base branch, chosen when the room starts (default: the folder's current branch). Every agent branches from it.
- **Push after every turn.** The runner commits the agent's turn to its branch and pushes it to the room's remote. The remote is the meeting point, so agents on different machines see each other's work. If the folder has no remote, the room says so and the combined check covers only agents on the room's machine. Hosting a mirror on the Neutral server is left for later.
- **Early conflict warnings.** After each push, the server trial-merges all agent branches with `git merge-tree --write-tree`. This happens in memory, with no files touched. Overlaps show in the lanes and as a room notice, for example "Claude Code · frontend and Codex both changed `payments.ts` lines 40–60". Nothing is locked.
- **Overlap warning on assign.** When a tag would send an agent into paths another agent is changing, the composer shows a warning before sending.
- **Land.**
  - Only the room owner and people with manage access see "Land".
  - "Land" builds the combined change in a temporary worktree and runs Zof's check.
  - Only a pass enables "Merge into room branch", or "Open PR" when the room branch is protected.
  - Land always needs Zof's check. In a room without Zof, the button shows the third-eye invite instead, so nothing lands unchecked.
  - After landing, each agent's branch is rebased onto the new room branch at the start of its next turn.
  - A rebase conflict stops that agent and posts a notice. It is never resolved silently.

### 5. Handing work to another agent

"Hand off" on an agent opens a dialog: pick the next agent (any kind, any of your hosts), then confirm.

- **The brief.** Neutral writes it from data, not from the model's memory:
  - the task and goal, from the turns that assigned it;
  - the decisions, quoted from the agent's own replies;
  - the files changed and the diff, from git;
  - what's left, from the agent's last reply;
  - the last check result and failures, from Zof.

  The brief is shown for editing before it is sent.
- **Same files.** The new agent starts on the same branch. Uncommitted work is committed to the branch first, as a commit marked "handoff checkpoint". If that commit fails, the handoff stops and says why; it never continues without the files.
- **Across machines.** If the new agent runs on another host, the branch is pushed first. With no remote, cross-machine handoff is refused with a clear reason.
- **The old agent** is set idle, not removed, so people can still ask it questions.
- "Fork from here" stays as it is. Hand off is the agent-to-agent path. The Claude → Codex fork direction gets the end-to-end test it lacks.

### 6. Cost guards

- Each lane shows spend. The room shows a total.
- The room owner can set a room spend cap, using Neutral's existing cost policy at session scope, applied to every member session. Hitting the cap pauses all agents and asks the owner.
- An ask turn has a small fixed cap, so questions can't run up a bill.

## Delivery, in this order

Each step is its own PR into `dev`, with tests and a live local test with real Claude Code and Codex.

1. Any agent kind and named agents.
2. Ask versus act: read-only ask turns, queued; the approval card for acts by others.
3. Lanes view with status, paths and spend; room spend cap.
4. Push after every turn, trial-merge conflict warnings, overlap warning on assign.
5. Land: Zof's combined check as the gate, merge or PR, rebase on next turn.
6. Hand off with the brief and the checkpoint commit; the Claude → Codex fork test.
7. Asking an agent from another room.

## Left to the builder

- Exact component structure and file names, following the existing rooms code.
- How the read-only turn is enforced per harness: policy names, and which tools count as writing.
- The status line wording for each tool kind.
- The schema of the trial-merge result and its event.

## Owner decisions

- Teammates can ask an agent only after its adder turns on "Let teammates ask" (off by default).
- Land always needs Zof's combined check; without Zof the room shows the third-eye invite.

## Calls I made (for the owner to check)

- An ask from anyone but the adder is read-only, and an act needs the adder's approval. The owner did not choose between read-only and approve-to-act. This is the safer of the two, and it still lets teammates get work done.
- Unanswered act requests expire after 24 hours.
- Rooms without a remote keep working, but the combined check covers only agents on the room's machine.
- No cross-room acts, only asks.
- Asks run in a throwaway fork of the agent's session, so teammates' questions never enter the agent's own context.
- An ask waits up to 30 minutes for an offline machine, then says so.
- Agent kinds without a read-only policy hook can be added, but can't be asked. Agent kinds that don't report spend are capped by turns.
- A cross-room answer is visible only to the person who asked.
- Only the room owner and people with manage access can Land.
- The room spend cap can pause every agent, including other people's. Pausing never spends anything; only the agent's adder can resume it past the cap.
