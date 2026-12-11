import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { AnyBlock, BlockContext } from "@/lib/blocks";
import { isThirdEyeNudgeDismissed } from "@/lib/zofThirdEye";
import { addThirdEyeInvite, useZofThirdEyeStore } from "@/store/zofThirdEyeStore";
import { ZofThirdEyeRoom } from "./ZofThirdEyeRoom";

const NUDGE = /Want a third eye on this before you ship\?/;

const ctx = (turn: number): BlockContext => ({
  agent: null,
  depth: 0,
  turn,
  timestamp: turn,
  responseId: `r${turn}`,
  itemId: `i${turn}`,
});

const user = (turn: number): AnyBlock => ({
  type: "user_message",
  ctx: ctx(turn),
  content: [{ type: "input_text", text: "add multiply" }],
});

const edit = (turn: number): AnyBlock => ({
  type: "tool_group",
  ctx: ctx(turn),
  iteration: 0,
  executions: [
    {
      name: "Write",
      arguments: { file_path: "calc.py", content: "def multiply(a, b):\n    return a * b\n" },
      argsSummary: "calc.py",
      callId: `c${turn}`,
      agentName: "coder",
      executedBy: "server",
      output: "ok",
    },
  ],
});

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  useZofThirdEyeStore.setState({ invites: {} });
});

describe("ZofThirdEyeRoom invites", () => {
  it("shows the person's unsent message and the card in Zof's place", () => {
    act(() => addThirdEyeInvite("room-a", "@Zof test this change", "member"));
    render(<ZofThirdEyeRoom conversationId="room-a" blocks={[]} showsWorking={false} />);

    expect(screen.getByText("@Zof test this change")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask an admin to connect" })).toBeInTheDocument();
  });

  it("keeps each room's invites to that room", () => {
    act(() => addThirdEyeInvite("room-a", "@Zof hi", "server"));
    render(<ZofThirdEyeRoom conversationId="room-b" blocks={[]} showsWorking={false} />);
    expect(screen.queryByText("@Zof hi")).not.toBeInTheDocument();
  });

  it("collapses the card on Not now", () => {
    act(() => addThirdEyeInvite("room-a", "@Zof hi", "connect"));
    render(<ZofThirdEyeRoom conversationId="room-a" blocks={[]} showsWorking={false} />);

    fireEvent.click(screen.getByRole("button", { name: "Not now" }));

    expect(screen.queryByRole("link", { name: "Connect Zof" })).not.toBeInTheDocument();
    expect(screen.getByText("Zof isn’t connected in this room yet.")).toBeInTheDocument();
  });
});

describe("ZofThirdEyeRoom nudge", () => {
  it("shows once under the first reply that changed files", () => {
    render(
      <ZofThirdEyeRoom conversationId="room-a" blocks={[user(1), edit(1)]} showsWorking={false} />,
    );
    expect(screen.getByText(NUDGE)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dismiss" })).toBeInTheDocument();
  });

  it("is not shown while a turn is running", () => {
    render(<ZofThirdEyeRoom conversationId="room-a" blocks={[user(1), edit(1)]} showsWorking />);
    expect(screen.queryByText(NUDGE)).not.toBeInTheDocument();
  });

  it("is not shown again after the room moves on", () => {
    render(
      <ZofThirdEyeRoom
        conversationId="room-a"
        blocks={[user(1), edit(1), user(2), edit(2)]}
        showsWorking={false}
      />,
    );
    expect(screen.queryByText(NUDGE)).not.toBeInTheDocument();
  });

  it("stays dismissed for the room", () => {
    const blocks = [user(1), edit(1)];
    const { unmount } = render(
      <ZofThirdEyeRoom conversationId="room-a" blocks={blocks} showsWorking={false} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(NUDGE)).not.toBeInTheDocument();
    expect(isThirdEyeNudgeDismissed("room-a")).toBe(true);
    unmount();

    render(<ZofThirdEyeRoom conversationId="room-a" blocks={blocks} showsWorking={false} />);
    expect(screen.queryByText(NUDGE)).not.toBeInTheDocument();

    cleanup();
    render(<ZofThirdEyeRoom conversationId="room-b" blocks={blocks} showsWorking={false} />);
    expect(screen.getByText(NUDGE)).toBeInTheDocument();
  });
});
