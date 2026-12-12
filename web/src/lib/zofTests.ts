import { authenticatedFetch } from "./identity";
import { createStoredChoicePreference } from "./storedChoicePreference";

export type ZofTestKind = "website" | "mobile" | "desktop" | "security" | "agent" | "code";

export interface ZofTest {
  kind: ZofTestKind;
  title: string;
  description: string;
  /** The Zof Console page that starts this test, relative to the console origin. */
  consolePath: string;
}

export const ZOF_TESTS: readonly ZofTest[] = [
  {
    kind: "website",
    title: "Test my checkout flow",
    description: "Zof clicks through it like a real customer and shows what broke.",
    consolePath: "/routines/new",
  },
  {
    kind: "mobile",
    title: "Test my Android app",
    description: "Zof taps through your flows and records every failure.",
    consolePath: "/mobile-tests",
  },
  {
    kind: "desktop",
    title: "Try my app on a clean machine",
    description: "Install it on fresh Windows or Linux and see if it really works.",
    consolePath: "/routines/new?target=desktop",
  },
  {
    kind: "security",
    title: "Find my security holes",
    description: "A safe attack on your own site, with proof for every issue.",
    consolePath: "/security/assessments/new",
  },
  {
    kind: "agent",
    title: "Red-team my AI agent",
    description: "See what it says when someone tries to trick it.",
    consolePath: "/agent-testing/red-team/new",
  },
  {
    kind: "code",
    title: "Check this pull request",
    description: "Smoke, accessibility and load checks before you merge.",
    consolePath: "/run/new",
  },
];

/** The console page for a test, or null when the server has no console origin configured. */
export function zofTestUrl(test: ZofTest, consoleOrigin: string | null | undefined): string | null {
  if (!consoleOrigin) return null;
  try {
    return new URL(test.consolePath, consoleOrigin).href;
  } catch {
    return null;
  }
}

export interface ZofConnected {
  connected: true;
  companyName: string | null;
  consoleOrigin: string | null;
}

export type ZofStatus = ZofConnected | { connected: false };

const NOT_CONNECTED: ZofStatus = { connected: false };

/** `GET /v1/zof/status`; any failure reads as not connected, never as an error. */
export async function fetchZofStatus(signal?: AbortSignal): Promise<ZofStatus> {
  try {
    const response = await authenticatedFetch("/v1/zof/status", { cache: "no-store", signal });
    if (!response.ok) return NOT_CONNECTED;
    const data: unknown = await response.json();
    if (typeof data !== "object" || data === null) return NOT_CONNECTED;
    const record = data as Record<string, unknown>;
    if (record.connected !== true) return NOT_CONNECTED;
    const text = (value: unknown) => (typeof value === "string" && value ? value : null);
    return {
      connected: true,
      companyName: text(record.company_name),
      consoleOrigin: text(record.console_origin),
    };
  } catch {
    return NOT_CONNECTED;
  }
}

export const ZOF_STATUS_QUERY_KEY = ["zof", "status"] as const;

export const ZOF_TESTS_HIDDEN_STORAGE_KEY = "zof-neutral:home-tests-hidden";

const hiddenPreference = createStoredChoicePreference(
  ZOF_TESTS_HIDDEN_STORAGE_KEY,
  ["false", "true"],
  "false",
);

export function useZofTestsHidden(): boolean {
  return hiddenPreference.use() === "true";
}

export function setZofTestsHidden(hidden: boolean): void {
  hiddenPreference.write(hidden ? "true" : "false");
}
