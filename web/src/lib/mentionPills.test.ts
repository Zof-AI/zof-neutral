import { describe, expect, it } from "vitest";
import { parseMentionPillTitle, roomTagMarkdown } from "./mentionPills";

const titleOf = (markdown: string) => /"([^"]*)"\)/.exec(markdown)?.[1];

describe("room tag pills", () => {
  it("round-trips a Zof chip and an agent chip through the link title", () => {
    const tags = {
      zof: true,
      native: true,
      agents: [
        { key: "codex", name: "Codex", harness: "codex-native", isDefault: true },
        { key: "odd", name: "Odd", harness: "odd!'()*~h" },
      ],
    };
    const zof = roomTagMarkdown("hi @zof", tags);
    expect(zof).toBe('hi [@zof](#mention "omnigent-mention:room:zof")');
    expect(parseMentionPillTitle(titleOf(zof))).toEqual({ kind: "room", zof: true });
    const agent = roomTagMarkdown("@Odd go", tags);
    expect(parseMentionPillTitle(titleOf(agent))).toEqual({
      kind: "room",
      zof: false,
      harness: "odd!'()*~h",
    });
  });
});
