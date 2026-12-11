import { type QueryClient, useQuery } from "@tanstack/react-query";
import { authenticatedFetch } from "./identity";
import { apiErrorFromResponse } from "./sessionsApi";
import type { ReplySpeaker } from "./conversationItems";
import { nativeCodingAgentForHarness } from "./nativeCodingAgents";
import { zofRoutesAt, type RoomTags } from "./roomTags";

export type RoomAgentStatus = "working" | "idle" | "offline";

export interface RoomPerson {
  id: string;
  name: string;
  role: string | null;
}

export interface RoomAgent {
  key: string;
  name: string;
  harness: string;
  status: RoomAgentStatus;
  isDefault: boolean;
  addedByName: string | null;
  removable: boolean;
}

export interface RoomAgentChoice {
  harness: string;
  name: string;
}

export interface FreeFlowState {
  state: "running" | "done" | "stopped";
  turn: number;
  max: number;
}

/** Who is in a shared room: people, coding agents, whether Zof answers, and agents one can add. */
export interface RoomMembers {
  people: RoomPerson[];
  agents: RoomAgent[];
  zof: boolean;
  addable: RoomAgentChoice[];
  freeFlow: FreeFlowState | null;
}

const nonEmpty = (value: unknown): value is string => typeof value === "string" && value !== "";

function roomAgentStatus(value: unknown): RoomAgentStatus {
  return value === "working" || value === "idle" ? value : "offline";
}

export function parseRoomAgent(raw: unknown): RoomAgent | null {
  if (raw === null || typeof raw !== "object") return null;
  const agent = raw as Record<string, unknown>;
  if (!nonEmpty(agent.key) || !nonEmpty(agent.name) || !nonEmpty(agent.harness)) return null;
  return {
    key: agent.key,
    name: agent.name,
    harness: agent.harness,
    status: roomAgentStatus(agent.status),
    isDefault: agent.default === true,
    addedByName: nonEmpty(agent.added_by_name) ? agent.added_by_name : null,
    removable: agent.removable === true,
  };
}

function listOf<T>(value: unknown, parse: (raw: unknown) => T | null): T[] {
  return Array.isArray(value) ? value.flatMap((raw) => parse(raw) ?? []) : [];
}

function parseFreeFlow(raw: unknown): FreeFlowState | null {
  if (raw === null || typeof raw !== "object") return null;
  const { state, turn, max } = raw as Record<string, unknown>;
  if (state !== "running" && state !== "done" && state !== "stopped") return null;
  if (typeof turn !== "number" || typeof max !== "number") return null;
  return { state, turn, max };
}

export function parseRoomMembers(raw: unknown): RoomMembers | null {
  if (raw === null || typeof raw !== "object") return null;
  const body = raw as Record<string, unknown>;
  if (!Array.isArray(body.people) || !Array.isArray(body.agents)) return null;
  return {
    people: listOf(body.people, (person) => {
      if (person === null || typeof person !== "object") return null;
      const { id, name, role } = person as Record<string, unknown>;
      return nonEmpty(id) && nonEmpty(name)
        ? { id, name, role: nonEmpty(role) ? role : null }
        : null;
    }),
    agents: listOf(body.agents, parseRoomAgent),
    zof: body.zof === true,
    addable: listOf(body.addable, (choice) => {
      if (choice === null || typeof choice !== "object") return null;
      const { harness, name } = choice as Record<string, unknown>;
      return nonEmpty(harness) && nonEmpty(name) ? { harness, name } : null;
    }),
    freeFlow: parseFreeFlow(body.free_flow),
  };
}

export const roomMembersKey = (sessionId: string) => ["room-members", sessionId] as const;

const membersPath = (sessionId: string) => `/v1/sessions/${encodeURIComponent(sessionId)}`;

/** The room's members, or ``null`` when this server has no shared rooms. */
export async function fetchRoomMembers(
  sessionId: string,
  signal?: AbortSignal,
): Promise<RoomMembers | null> {
  const response = await authenticatedFetch(`${membersPath(sessionId)}/members`, { signal });
  if (response.status === 404) return null;
  if (!response.ok) throw await apiErrorFromResponse(response);
  return parseRoomMembers(await response.json());
}

export async function addRoomAgent(sessionId: string, harness: string): Promise<RoomAgent> {
  const response = await authenticatedFetch(`${membersPath(sessionId)}/agents`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ harness }),
  });
  if (!response.ok) throw await apiErrorFromResponse(response);
  const agent = parseRoomAgent(await response.json());
  if (!agent) throw new Error("The server did not return the added agent.");
  return agent;
}

export async function removeRoomAgent(sessionId: string, key: string): Promise<void> {
  const response = await authenticatedFetch(
    `${membersPath(sessionId)}/agents/${encodeURIComponent(key)}`,
    { method: "DELETE" },
  );
  if (!response.ok) throw await apiErrorFromResponse(response);
}

export async function startFreeFlow(sessionId: string, goal: string): Promise<void> {
  const response = await authenticatedFetch(`${membersPath(sessionId)}/free-flow`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ goal }),
  });
  if (!response.ok) throw await apiErrorFromResponse(response);
}

export async function stopFreeFlow(sessionId: string): Promise<void> {
  const response = await authenticatedFetch(`${membersPath(sessionId)}/free-flow`, {
    method: "DELETE",
  });
  if (!response.ok) throw await apiErrorFromResponse(response);
}

/** Agents counted in the header: Zof counts as one when it answers in the room. */
export function roomAgentCount(members: RoomMembers): number {
  return members.agents.length + (members.zof ? 1 : 0);
}

/** The reply logo an agent's harness shares with its replies, if any. */
export function roomAgentSpeaker(harness: string): ReplySpeaker | undefined {
  if (harness === "claude-native") return "Claude Code";
  if (harness === "codex-native") return "Codex";
  return undefined;
}

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

export function roomMemberSummary(members: RoomMembers): string {
  const agents = roomAgentCount(members);
  return `${plural(members.people.length, "person", "people")} · ${plural(agents, "agent", "agents")}`;
}

/** The room's members, shared by the header, the composer and the typing line. */
export function useRoomMembers(sessionId: string | null | undefined): RoomMembers | null {
  const { data } = useQuery({
    queryKey: roomMembersKey(sessionId ?? ""),
    queryFn: ({ signal }) => fetchRoomMembers(sessionId!, signal),
    enabled: !!sessionId,
    staleTime: 30_000,
    retry: 1,
  });
  return data ?? null;
}

/** Apply a live status to the cached members; an agent the cache doesn't know means re-read them. */
export function applyRoomAgentStatus(
  client: QueryClient,
  sessionId: string,
  agentKey: string,
  status: RoomAgentStatus,
): void {
  const key = roomMembersKey(sessionId);
  const members = client.getQueryData<RoomMembers | null>(key);
  if (!members) return;
  if (!members.agents.some((agent) => agent.key === agentKey)) {
    void client.invalidateQueries({ queryKey: key });
    return;
  }
  const next: RoomMembers = {
    ...members,
    agents: members.agents.map((agent) => (agent.key === agentKey ? { ...agent, status } : agent)),
  };
  client.setQueryData(key, next);
}

/** "Codex is typing…" for the room's working agents, or ``null`` when none is. */
export function roomTypingText(members: RoomMembers | null): string | null {
  const names = members?.agents.filter((agent) => agent.status === "working").map((a) => a.name);
  if (!names?.length) return null;
  const who =
    names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  return `${who} ${names.length === 1 ? "is" : "are"} typing…`;
}

/** Someone in the room the composer's "@" menu can name: Zof, an agent or a person. */
export interface RoomMention {
  id: string;
  name: string;
  kind: "zof" | "agent" | "person";
  /** The agent's harness, for its logo. */
  harness?: string;
  /** The person's id, for their initials color. */
  personId?: string;
  /** A short line after the name, e.g. what Zof does. */
  hint?: string;
  /** Offered only where a tag put in place of the typed ``@query`` would route. */
  routesAt?: (text: string, start: number, end: number) => boolean;
}

/** Zof's row in the composer's "@" menu. */
export const ZOF_MENTION: RoomMention = {
  id: "zof",
  name: "Zof",
  kind: "zof",
  hint: "Check this change",
};

const NO_ROOM_MENTIONS: readonly RoomMention[] = [];

/** "@" menu rows for the room, or none when there is only one agent and one person to talk to. */
export function roomMentionTargets(members: RoomMembers | null): readonly RoomMention[] {
  if (!members) return NO_ROOM_MENTIONS;
  if (members.agents.length <= 1 && !members.zof && members.people.length <= 1)
    return NO_ROOM_MENTIONS;
  return [
    ...(members.zof ? [{ id: "zof", name: "Zof", kind: "zof" as const }] : []),
    ...members.agents.map((agent) => ({
      id: `agent:${agent.key}`,
      name: agent.name,
      kind: "agent" as const,
      harness: agent.harness,
    })),
    ...members.people.map((person) => ({
      id: `person:${person.id}`,
      name: person.name,
      kind: "person" as const,
      personId: person.id,
    })),
  ];
}

/**
 * Every "@" menu row the composer offers: Zof where an @Zof would reach it, the
 * room's agents or else the session's own agent, then the room's people when there are others.
 */
export function composerMentionTargets(
  members: RoomMembers | null,
  sessionHarness: string | null | undefined,
): readonly RoomMention[] {
  const tags = roomTagsOf(members, sessionHarness);
  // Zof is offered only where the server would route an @Zof to it.
  const zof: RoomMention[] =
    tags.zof && tags.native
      ? [{ ...ZOF_MENTION, routesAt: (text, start, end) => zofRoutesAt(text, start, end, tags) }]
      : [];
  const native = nativeCodingAgentForHarness(sessionHarness);
  const agents: RoomMention[] = members?.agents.length
    ? members.agents.map((agent) => ({
        id: `agent:${agent.key}`,
        name: agent.name,
        kind: "agent",
        harness: agent.harness,
      }))
    : native && sessionHarness
      ? [
          {
            id: `agent:${sessionHarness}`,
            name: native.displayName,
            kind: "agent",
            harness: sessionHarness,
          },
        ]
      : [];
  // A lone person is the viewer, with nobody else to name.
  const people =
    members && members.people.length > 1
      ? roomMentionTargets(members).filter((member) => member.kind === "person")
      : [];
  return [...zof, ...agents, ...people];
}

/** What the server routes a session's tags by; see `routedTagSpans`. */
export function roomTagsOf(
  members: RoomMembers | null,
  sessionHarness: string | null | undefined,
): RoomTags {
  return {
    zof: members?.zof !== false && sessionHarness !== "zof",
    native: nativeCodingAgentForHarness(sessionHarness) !== undefined,
    agents: (members?.agents ?? []).map(({ key, name, harness, isDefault }) => ({
      key,
      name,
      harness,
      isDefault,
    })),
  };
}
