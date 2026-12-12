import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithQueryClient } from "@/test/renderWithQueryClient";
import { ZOF_TESTS, ZOF_TESTS_HIDDEN_STORAGE_KEY } from "@/lib/zofTests";
import { ZofTestsSection } from "./ZofTestsSection";

const { fetchMock } = vi.hoisted(() => ({ fetchMock: vi.fn() }));
vi.mock("@/lib/identity", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  authenticatedFetch: fetchMock,
}));

function answer(status: number, body: unknown) {
  fetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status }));
}

beforeEach(() => {
  window.localStorage.clear();
  fetchMock.mockReset();
});
afterEach(cleanup);

const CONNECTED = {
  connected: true,
  company_name: "Example Co",
  console_origin: "https://console.example.test",
  reason: null,
};

const ROUTES: Record<string, string> = {
  "Test my checkout flow": "https://console.example.test/routines/new",
  "Test my Android app": "https://console.example.test/mobile-tests",
  "Try my app on a clean machine": "https://console.example.test/routines/new?target=desktop",
  "Find my security holes": "https://console.example.test/security/assessments/new",
  "Red-team my AI agent": "https://console.example.test/agent-testing/red-team/new",
  "Check this pull request": "https://console.example.test/run/new",
};

describe("ZofTestsSection", () => {
  it("shows six tests and the connect bar when not connected", async () => {
    answer(200, { connected: false, reason: "workspace_not_bound" });
    renderWithQueryClient(<ZofTestsSection placement="home" />);
    expect(screen.getByRole("heading", { name: "See what Zof can test" })).toBeTruthy();
    for (const title of Object.keys(ROUTES)) {
      expect(screen.getByRole("button", { name: new RegExp(title) }).textContent).toContain("Try");
    }
    expect(
      await screen.findByText(
        "Free to try. Bring your own model if you like. Neutral keeps working without Zof.",
      ),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Connect to Zof" })).toBeTruthy();
    expect(screen.queryByText(/Open in Zof/)).toBeNull();
    expect(screen.queryByText("Open ↗")).toBeNull();
  });

  it("keeps each card's full description in its accessible name", async () => {
    answer(200, { connected: false });
    renderWithQueryClient(<ZofTestsSection placement="home" />);
    await screen.findByRole("button", { name: new RegExp(ZOF_TESTS[0]!.title) });
    for (const test of ZOF_TESTS) {
      const card = screen.getByRole("button", { name: new RegExp(test.title) });
      expect(card.textContent).toContain(test.description);
      expect(screen.getByText(test.description).getAttribute("title")).toBe(test.description);
    }
  });

  it("treats a failed status read as not connected, never an error", async () => {
    fetchMock.mockRejectedValue(new Error("offline"));
    renderWithQueryClient(<ZofTestsSection placement="home" />);
    expect(await screen.findByRole("button", { name: "Connect to Zof" })).toBeTruthy();
  });

  it("opens the Zof explainer from the connect button and from a card", async () => {
    answer(200, { connected: false });
    renderWithQueryClient(<ZofTestsSection placement="home" />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect to Zof" }));
    expect(screen.getByText("Add a third eye before you ship")).toBeTruthy();
    expect(screen.getByText(/Zof isn’t connected to this workspace yet\./)).toBeTruthy();
    expect(screen.queryByText(/in this room/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Not now" }));
    expect(screen.queryByText("Add a third eye before you ship")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Test my Android app/ }));
    expect(screen.getByText("Add a third eye before you ship")).toBeTruthy();
  });

  it("links each card to its Zof Console page when connected", async () => {
    answer(200, CONNECTED);
    renderWithQueryClient(<ZofTestsSection placement="home" />);
    expect(
      await screen.findByText("Connected to Example Co · usage comes from your Zof credits."),
    ).toBeTruthy();
    for (const [title, href] of Object.entries(ROUTES)) {
      const link = screen.getByRole("link", { name: new RegExp(title) });
      expect(link.getAttribute("href")).toBe(href);
      expect(link.getAttribute("target")).toBe("_blank");
      expect(link.getAttribute("rel")).toContain("noopener");
    }
    expect(screen.getAllByText("Open ↗")).toHaveLength(6);
    expect(screen.queryByText("Try")).toBeNull();
    expect(screen.queryByText(/Open in Zof/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Connect to Zof" })).toBeNull();
  });

  it("shows no links when connected without a console origin", async () => {
    answer(200, { ...CONNECTED, console_origin: null });
    renderWithQueryClient(<ZofTestsSection placement="home" />);
    await screen.findByText(/Connected to Example Co/);
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(screen.queryAllByRole("button", { name: /Test my checkout flow/ })).toHaveLength(0);
    expect(screen.queryByText("Open ↗")).toBeNull();
  });

  it("remembers Hide on the home screen", async () => {
    answer(200, { connected: false });
    const { unmount } = renderWithQueryClient(<ZofTestsSection placement="home" />);
    fireEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(screen.queryByText("Test my checkout flow")).toBeNull();
    expect(window.localStorage.getItem(ZOF_TESTS_HIDDEN_STORAGE_KEY)).toBe("true");
    unmount();
    renderWithQueryClient(<ZofTestsSection placement="home" />);
    expect(screen.queryByText("Test my checkout flow")).toBeNull();
  });

  it("always shows on the Tests page and can bring it back to the home screen", async () => {
    window.localStorage.setItem(ZOF_TESTS_HIDDEN_STORAGE_KEY, "true");
    answer(200, { connected: false });
    renderWithQueryClient(<ZofTestsSection placement="page" />);
    expect(screen.getByText("Test my checkout flow")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Hide" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show on home" }));
    await waitFor(() =>
      expect(window.localStorage.getItem(ZOF_TESTS_HIDDEN_STORAGE_KEY)).toBeNull(),
    );
  });
});
