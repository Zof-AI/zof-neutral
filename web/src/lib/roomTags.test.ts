import { describe, expect, it } from "vitest";
import {
  atMessageStart,
  leadingZofAddress,
  roomTagSpans,
  ZOF_ADDRESS,
  type RoomTags,
} from "./roomTags";

const solo: RoomTags = { zof: true, agents: [] };
const room: RoomTags = {
  zof: true,
  agents: [
    { key: "claude-code", name: "Claude Code", harness: "claude-native" },
    { key: "codex", name: "Codex", harness: "codex-native" },
  ],
};

const tagged = (text: string, tags: RoomTags) =>
  roomTagSpans(text, tags).map((span) => `${span.kind}:${text.slice(span.start, span.end)}`);

describe("ZOF_ADDRESS", () => {
  it("matches only a leading @zof, as the server does", () => {
    expect(ZOF_ADDRESS.test("@Zof check this")).toBe(true);
    expect(ZOF_ADDRESS.test("  @zof, why?")).toBe(true);
    expect(ZOF_ADDRESS.test("@Zof")).toBe(true);
    expect(ZOF_ADDRESS.test("hi @Zof")).toBe(false);
    expect(ZOF_ADDRESS.test("@Zoffy")).toBe(false);
  });
});

describe("atMessageStart", () => {
  it("is true only when nothing but whitespace comes before", () => {
    expect(atMessageStart("@", 0)).toBe(true);
    expect(atMessageStart("  \n@", 3)).toBe(true);
    expect(atMessageStart("hi @", 3)).toBe(false);
  });
});

describe("leadingZofAddress", () => {
  it("finds the leading tag as typed", () => {
    expect(leadingZofAddress("  @zof: hi")).toEqual({ start: 2, end: 6 });
    expect(leadingZofAddress("say @Zof")).toBeNull();
  });
});

describe("roomTagSpans", () => {
  it("tags only a leading @Zof outside a room", () => {
    expect(tagged("@Zof check this", solo)).toEqual(["zof:@Zof"]);
    expect(tagged("hi @Zof", solo)).toEqual([]);
    expect(tagged("@Codex hi", solo)).toEqual([]);
  });

  it("tags nothing for Zof when the server says Zof doesn't answer", () => {
    expect(tagged("@Zof check this", { zof: false, agents: [] })).toEqual([]);
  });

  it("tags the room's agents at the start and after a sentence, as the room routes", () => {
    expect(tagged("@Codex fix it. @Zof check this", room)).toEqual(["agent:@Codex", "zof:@Zof"]);
    expect(tagged("@claude-code look.\n@codex too", room)).toEqual([
      "agent:@claude-code",
      "agent:@codex",
    ]);
  });

  it("leaves a mid-sentence tag as text", () => {
    expect(tagged("@Codex ask @Zof about it", room)).toEqual(["agent:@Codex"]);
  });

  it("tags nothing when the message doesn't start with a known tag", () => {
    expect(tagged("Hello. @Codex hi", room)).toEqual([]);
    expect(tagged("@Codexy hi", room)).toEqual([]);
  });

  it("routes through an absent agent's tag but never shows it as a chip", () => {
    const codexOnly: RoomTags = { zof: true, agents: [room.agents[1]!] };
    expect(tagged("@Claude hi. @Codex go", codexOnly)).toEqual(["agent:@Codex"]);
  });

  it("skips tags inside a fenced code block", () => {
    expect(tagged("@Codex run:\n```\ndone.\n@Zof\n```", room)).toEqual(["agent:@Codex"]);
  });
});
