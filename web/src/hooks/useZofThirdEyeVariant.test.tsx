import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useZofThirdEyeVariant } from "./useZofThirdEyeVariant";

const mocks = vi.hoisted(() => ({
  info: "loading" as unknown,
  bootFallback: false,
  zofListed: null as boolean | null,
  isAdmin: false,
  status: vi.fn(),
}));

vi.mock("@/lib/CapabilitiesContext", () => ({ useServerInfo: () => mocks.info }));
vi.mock("@/lib/bootCapabilities", () => ({ isBootFallbackInfo: () => mocks.bootFallback }));
vi.mock("@/lib/agentLabels", () => ({ useZofHarnessListed: () => mocks.zofListed }));
vi.mock("@/hooks/useIsAdmin", () => ({ useIsAdmin: () => mocks.isAdmin }));
vi.mock("@/lib/zofWorkspaceConnection", () => ({ zofWorkspaceStatus: mocks.status }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const variant = () => renderHook(useZofThirdEyeVariant, { wrapper }).result;

beforeEach(() => {
  mocks.info = { enabled_connections: [] };
  mocks.bootFallback = false;
  mocks.zofListed = false;
  mocks.isAdmin = false;
  mocks.status.mockReset();
});

describe("useZofThirdEyeVariant", () => {
  it("never intercepts while server info or the harness list is unknown", () => {
    mocks.info = "loading";
    expect(variant().current).toBeNull();
    mocks.info = { enabled_connections: [] };
    mocks.bootFallback = true;
    expect(variant().current).toBeNull();
    mocks.bootFallback = false;
    mocks.zofListed = null;
    expect(variant().current).toBeNull();
  });

  it("shows the server card without asking for the viewer's status", () => {
    expect(variant().current).toBe("server");
    expect(mocks.status).not.toHaveBeenCalled();
  });

  it("asks the viewer's status and offers Connect to a disconnected admin", async () => {
    mocks.info = { enabled_connections: ["zof"] };
    mocks.isAdmin = true;
    mocks.status.mockResolvedValue({ kind: "disconnected" });
    const result = variant();
    expect(result.current).toBeNull();
    await waitFor(() => expect(result.current).toBe("connect"));
  });

  it("does not intercept when the status can't be read", async () => {
    mocks.info = { enabled_connections: ["zof"] };
    mocks.status.mockRejectedValue(new Error("503"));
    const result = variant();
    await waitFor(() => expect(mocks.status).toHaveBeenCalled());
    expect(result.current).toBeNull();
  });
});
