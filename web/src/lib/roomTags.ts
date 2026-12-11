import { NATIVE_CODING_AGENTS, nativeCodingAgentForHarness } from "./nativeCodingAgents";

/** The server's `ADDRESS` (omnigent/server/zof_workspace_answers.py): Zof hears a leading @zof. */
export const ZOF_ADDRESS = /^\s*@zof(?=[\s,:!?]|$)/i;

/** Whether an "@" at `at` starts the message, so a tag there routes. */
export function atMessageStart(text: string, at: number): boolean {
  return text.slice(0, at).trim() === "";
}

/** Where a leading @Zof sits in `text`, or null when Zof isn't addressed. */
export function leadingZofAddress(text: string): { start: number; end: number } | null {
  const match = ZOF_ADDRESS.exec(text);
  if (!match) return null;
  const end = match[0].length;
  return { start: end - "@zof".length, end };
}

export interface RoomTagAgent {
  key: string;
  name: string;
  harness: string;
}

/** What a session routes tags to: Zof (when the server says it answers) and the room's agents. */
export interface RoomTags {
  zof: boolean;
  agents: readonly RoomTagAgent[];
}

export interface RoomTagSpan {
  start: number;
  end: number;
  kind: "zof" | "agent";
  harness?: string;
}

interface Alias {
  name: string;
  kind: "zof" | "agent" | "absent";
  harness?: string;
}

function nativeNames(harness: string): string[] {
  const native = nativeCodingAgentForHarness(harness);
  if (!native) return [];
  const first = native.displayName.split(" ")[0]!;
  return [native.key, first, `${native.key}-code`, `${native.key}code`];
}

// Mirrors `_aliases` in omnigent/server/neutral_rooms.py: every tag the room understands, longest first.
function aliasesOf(tags: RoomTags): Alias[] {
  const aliases: Alias[] = [{ name: "Zof", kind: "zof" }];
  const present = new Set(tags.agents.map((agent) => agent.harness));
  for (const agent of tags.agents) {
    const names = new Set([agent.name, agent.key]);
    if (!/^\d+$/.test(agent.key.split("-").at(-1)!)) {
      for (const name of nativeNames(agent.harness)) names.add(name);
    }
    for (const name of names) aliases.push({ name, kind: "agent", harness: agent.harness });
  }
  for (const native of NATIVE_CODING_AGENTS) {
    if (present.has(native.harness)) continue;
    for (const name of new Set([native.displayName, ...nativeNames(native.harness)])) {
      aliases.push({ name, kind: "absent" });
    }
  }
  return aliases.sort((a, b) => b.name.length - a.name.length);
}

const TAG_END = " \t\n,:;!?.";

function tagAt(text: string, at: number, aliases: Alias[]): { alias: Alias; end: number } | null {
  if (text[at] !== "@") return null;
  for (const alias of aliases) {
    const end = at + 1 + alias.name.length;
    if (text.slice(at + 1, end).toLowerCase() !== alias.name.toLowerCase()) continue;
    if (end === text.length || TAG_END.includes(text[end]!)) return { alias, end };
  }
  return null;
}

/** Offsets inside fenced code blocks, where a chip can't render. */
function fencedRanges(text: string): [number, number][] {
  const ranges: [number, number][] = [];
  let open: number | null = null;
  let at = 0;
  for (const line of text.split("\n")) {
    if (line.trimStart().startsWith("```")) {
      if (open === null) open = at;
      else {
        ranges.push([open, at + line.length]);
        open = null;
      }
    }
    at += line.length + 1;
  }
  if (open !== null) ranges.push([open, text.length]);
  return ranges;
}

/**
 * The tags the server routes in `text`, mirroring `split_turns` in neutral_rooms.py: a tag that
 * starts the message, then one that starts a sentence. Outside a room only a leading @Zof counts.
 */
export function roomTagSpans(text: string, tags: RoomTags): RoomTagSpan[] {
  const chip = (alias: Alias, start: number, end: number): RoomTagSpan[] => {
    if (alias.kind === "agent") return [{ start, end, kind: "agent", harness: alias.harness }];
    return alias.kind === "zof" && tags.zof ? [{ start, end, kind: "zof" }] : [];
  };
  if (tags.agents.length === 0) {
    const address = leadingZofAddress(text);
    return address && tags.zof ? [{ ...address, kind: "zof" }] : [];
  }
  const aliases = aliasesOf(tags);
  const start = text.length - text.trimStart().length;
  const first = tagAt(text, start, aliases);
  if (!first) return [];
  const fenced = fencedRanges(text);
  const spans = chip(first.alias, start, first.end);
  for (let at = text.indexOf("@", start + 1); at >= 0; at = text.indexOf("@", at + 1)) {
    const before = text.slice(0, at).replace(/[ \t]+$/, "");
    if (!before || !".!?\n".includes(before.at(-1)!)) continue;
    if (fenced.some(([from, to]) => at >= from && at < to)) continue;
    const tag = tagAt(text, at, aliases);
    if (tag) spans.push(...chip(tag.alias, at, tag.end));
  }
  return spans;
}
