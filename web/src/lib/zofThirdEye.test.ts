import { afterEach, describe, expect, it, vi } from "vitest";
import type { AnyBlock, BlockContext } from "./blocks";
import {
  addressesZof,
  adminConnectNote,
  dismissThirdEyeNudge,
  firstFileChangeIsLatestTurn,
  isThirdEyeNudgeDismissed,
  thirdEyeVariant,
  zofThirdEyeSend,
} from "./zofThirdEye";

const ctx = (turn: number): BlockContext => ({
  agent: null,
  depth: 0,
  turn,
  timestamp: turn,
  responseId: `r${turn}`,
  itemId: `i${turn}`,
});

const user = (turn: number, text = "do it"): AnyBlock => ({
  type: "user_message",
  ctx: ctx(turn),
  content: [{ type: "input_text", text }],
});

const edit = (turn: number, output: string | null = "ok"): AnyBlock => ({
  type: "tool_group",
  ctx: ctx(turn),
  iteration: 0,
  executions: [
    {
      name: "Edit",
      arguments: { file_path: "calc.py", old_string: "a", new_string: "b" },
      argsSummary: "calc.py",
      callId: `c${turn}`,
      agentName: "coder",
      executedBy: "server",
      output,
    },
  ],
});

const read = (turn: number): AnyBlock => ({
  type: "tool_group",
  ctx: ctx(turn),
  iteration: 0,
  executions: [
    {
      name: "Read",
      arguments: { file_path: "calc.py" },
      argsSummary: "calc.py",
      callId: `r${turn}`,
      agentName: "coder",
      executedBy: "server",
      output: "text",
    },
  ],
});

describe("addressesZof", () => {
  it.each(["@Zof test this", "  @Zof, check", "@zof", "@ZOF: hi", "@Zof!", "@zof?"])(
    "matches %j",
    (text) => expect(addressesZof(text)).toBe(true),
  );

  it.each(["@zofia hi", "hi @Zof", "email@zof.ai", "@zof.ai", "@Zofbot test", ""])(
    "does not match %j",
    (text) => expect(addressesZof(text)).toBe(false),
  );
});

describe("thirdEyeVariant", () => {
  const unset = { zofListed: false, consoleEnabled: false, personal: null, isAdmin: false };

  it("never intercepts while any needed fact is unknown", () => {
    expect(thirdEyeVariant({ ...unset, zofListed: null })).toBeNull();
    expect(thirdEyeVariant({ ...unset, consoleEnabled: null })).toBeNull();
    expect(thirdEyeVariant({ ...unset, consoleEnabled: true, personal: null })).toBeNull();
  });

  it("lets the turn through when Zof is set up on the server", () => {
    expect(thirdEyeVariant({ ...unset, zofListed: true })).toBeNull();
  });

  it("asks whoever runs the server to set Zof up when nothing is configured", () => {
    expect(thirdEyeVariant(unset)).toBe("server");
    expect(thirdEyeVariant({ ...unset, isAdmin: true })).toBe("server");
  });

  it("offers Connect to an admin and Ask an admin to everyone else", () => {
    const disconnected = { ...unset, consoleEnabled: true, personal: "disconnected" as const };
    expect(thirdEyeVariant({ ...disconnected, isAdmin: true })).toBe("connect");
    expect(thirdEyeVariant(disconnected)).toBe("member");
  });

  it("lets a connected person's turn through, since a workspace answer can still come", () => {
    expect(thirdEyeVariant({ ...unset, consoleEnabled: true, personal: "connected" })).toBeNull();
  });
});

describe("zofThirdEyeSend", () => {
  it("keeps an unanswerable @Zof message from the agent and shows the card", () => {
    const forward = vi.fn();
    const invite = vi.fn();
    const send = zofThirdEyeSend(forward, () => "member", invite);

    send("@Zof test this change");

    expect(forward).not.toHaveBeenCalled();
    expect(invite).toHaveBeenCalledWith("@Zof test this change", "member");
  });

  it("forwards when availability is unknown or Zof can answer", () => {
    const forward = vi.fn();
    const invite = vi.fn();
    zofThirdEyeSend(forward, () => null, invite)("@Zof test", undefined, undefined, undefined);

    expect(forward).toHaveBeenCalledWith("@Zof test", undefined, undefined, undefined);
    expect(invite).not.toHaveBeenCalled();
  });

  it("forwards messages not addressed to Zof, or with files or a reply quote", () => {
    const forward = vi.fn();
    const invite = vi.fn();
    const send = zofThirdEyeSend(forward, () => "server", invite);

    send("hello @Zof");
    send("@Zof look", [new File(["x"], "x.txt")]);
    send("@Zof look", undefined, { text: "quoted" } as never);

    expect(forward).toHaveBeenCalledTimes(3);
    expect(invite).not.toHaveBeenCalled();
  });
});

describe("firstFileChangeIsLatestTurn", () => {
  it("is false until an agent reply changes a file", () => {
    expect(firstFileChangeIsLatestTurn([])).toBe(false);
    expect(firstFileChangeIsLatestTurn([user(1), read(1)])).toBe(false);
  });

  it("is true while the first file change is in the latest turn", () => {
    expect(firstFileChangeIsLatestTurn([user(1), read(1), user(2), edit(2)])).toBe(true);
  });

  it("ignores an edit that has not finished", () => {
    expect(firstFileChangeIsLatestTurn([user(1), edit(1, null)])).toBe(false);
  });

  it("is false once the room has moved past that turn", () => {
    expect(firstFileChangeIsLatestTurn([user(1), edit(1), user(2), edit(2)])).toBe(false);
  });
});

describe("nudge dismissal", () => {
  afterEach(() => window.localStorage.clear());

  it("persists per room", () => {
    expect(isThirdEyeNudgeDismissed("room-a")).toBe(false);
    dismissThirdEyeNudge("room-a");
    expect(isThirdEyeNudgeDismissed("room-a")).toBe(true);
    expect(isThirdEyeNudgeDismissed("room-b")).toBe(false);
  });
});

describe("adminConnectNote", () => {
  it("is a short note carrying the settings link", () => {
    const note = adminConnectNote("https://neutral.example/settings/integrations");
    expect(note).toContain("https://neutral.example/settings/integrations");
    expect(note.length).toBeLessThan(240);
  });
});
