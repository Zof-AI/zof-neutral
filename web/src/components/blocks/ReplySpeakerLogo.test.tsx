/// <reference types="node" />
import { readFileSync } from "node:fs";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { contrastRatio, parseColor } from "@/lib/colorContrast";
import type { ReplySpeaker } from "@/lib/conversationItems";
import { PALETTES } from "@/lib/themePalette";
import { ReplySpeakerHeader, speakerHue } from "./ReplySpeakerLogo";

afterEach(cleanup);

// Relative to the vitest root (web/), as in zofNeutralTheme.test.ts.
const indexCssSource = readFileSync("src/index.css", "utf8");

function declarations(selector: string): Record<string, string> {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const body = new RegExp(`(?:^|\\n)${escaped} \\{([^}]*)\\}`).exec(indexCssSource)?.[1];
  expect(body, selector).toBeDefined();
  return Object.fromEntries(
    [...body!.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map(([, name, value]) => [name, value.trim()]),
  );
}

describe("ReplySpeakerHeader", () => {
  it.each(["Claude Code", "Claude Agent SDK", "Codex"] as const)(
    "shows %s's logo and visible name",
    (speaker) => {
      const { container } = render(<ReplySpeakerHeader speaker={speaker} />);
      expect(screen.getByText(speaker)).toBeVisible();
      const logo = container.querySelector("img");
      expect(logo).toHaveAttribute("alt", "");
      expect(logo).toHaveAttribute("width", "20");
    },
  );

  it.each([
    ["Claude Code", "var(--agent-claude)"],
    ["Codex", "var(--agent-codex)"],
  ] as const)("draws %s's identity rule in its hue", (speaker, hue) => {
    render(<ReplySpeakerHeader speaker={speaker} />);
    expect(screen.getByTestId("speaker-rule")).toHaveStyle({ backgroundColor: hue });
  });

  it("shows Zof as the scanner mark with no hue rule", () => {
    const { container } = render(<ReplySpeakerHeader speaker="Zof" />);
    expect(screen.getByText("Zof")).toBeVisible();
    const mark = container.querySelector('svg[data-mascot="zof-scanner"]');
    expect(mark).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector("img")).toBeNull();
    expect(screen.queryByTestId("speaker-rule")).toBeNull();
  });

  it("scans only while Zof is working", () => {
    const { container, rerender } = render(<ReplySpeakerHeader speaker="Zof" working />);
    const mark = () => container.querySelector('svg[data-mascot="zof-scanner"]');
    expect(mark()).toHaveAttribute("data-scanning", "true");
    rerender(<ReplySpeakerHeader speaker="Zof" />);
    expect(mark()).not.toHaveAttribute("data-scanning");
  });
});

describe("speakerHue", () => {
  it.each([
    ["Claude Code", "var(--agent-claude)"],
    ["Claude Agent SDK", "var(--agent-claude)"],
    ["Codex", "var(--agent-codex)"],
    ["Zof", null],
  ] as const)("%s → %s", (speaker: ReplySpeaker, hue) => {
    expect(speakerHue(speaker)).toBe(hue);
  });
});

describe("speakerHue for other agents", () => {
  it("gives each other agent a stable hue of its own, never Claude's or Codex's", () => {
    const kimi = speakerHue("Kimi");
    const opencode = speakerHue("OpenCode");
    expect(kimi).toMatch(/^var\(--agent-hue-[1-4]\)$/);
    expect(opencode).toMatch(/^var\(--agent-hue-[1-4]\)$/);
    expect(kimi).not.toBe(opencode);
    expect(speakerHue("Kimi")).toBe(kimi);
    for (const name of ["Kimi", "OpenCode", "Cursor", "Goose", "My custom agent"]) {
      expect(speakerHue(name)).not.toBe("var(--agent-claude)");
      expect(speakerHue(name)).not.toBe("var(--agent-codex)");
    }
  });
});

describe("agent hues", () => {
  const zofNeutral = PALETTES.find((palette) => palette.id === "zof-neutral")!;
  it.each([
    ["light", ":root"],
    ["dark", ".dark"],
  ] as const)("pass AA on every %s surface", (mode, selector) => {
    const tokens = zofNeutral.tokens[mode];
    const css = declarations(selector);
    for (const token of [
      "--agent-claude",
      "--agent-codex",
      "--agent-hue-1",
      "--agent-hue-2",
      "--agent-hue-3",
      "--agent-hue-4",
    ]) {
      expect(css[token], `${mode} ${token}`).toBeDefined();
      for (const [surface, color] of Object.entries({
        background: tokens.background,
        card: tokens.card,
        muted: tokens.muted,
      })) {
        expect(
          contrastRatio(parseColor(css[token]!).rgb, parseColor(color).rgb),
          `${mode} ${token} on ${surface}`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});
