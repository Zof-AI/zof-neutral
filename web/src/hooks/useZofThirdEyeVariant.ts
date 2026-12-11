import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useIsAdmin } from "@/hooks/useIsAdmin";
import { useZofHarnessListed } from "@/lib/agentLabels";
import { isBootFallbackInfo } from "@/lib/bootCapabilities";
import { useServerInfo } from "@/lib/CapabilitiesContext";
import { subscribeZofConnectionChanged } from "@/lib/zofConnectionEvents";
import { zofWorkspaceStatus } from "@/lib/zofWorkspaceConnection";
import { thirdEyeVariant, type ThirdEyeVariant } from "@/lib/zofThirdEye";

const STATUS_KEY = ["zof-third-eye", "workspace-status"];

/** The invite card an @Zof message should get instead of a turn, or null to send it as usual. */
export function useZofThirdEyeVariant(): ThirdEyeVariant | null {
  const info = useServerInfo();
  const known = info !== "loading" && !isBootFallbackInfo(info);
  const consoleEnabled = known ? (info.enabled_connections ?? []).includes("zof") : null;
  const zofListed = useZofHarnessListed();
  const isAdmin = useIsAdmin();
  // Only asked when it can change the answer, so ordinary rooms add no request.
  const askStatus = zofListed === false && consoleEnabled === true;
  const queryClient = useQueryClient();
  const { data: status } = useQuery({
    queryKey: STATUS_KEY,
    queryFn: ({ signal }) => zofWorkspaceStatus(signal),
    enabled: askStatus,
    staleTime: 30_000,
    retry: false,
  });
  useEffect(
    () =>
      subscribeZofConnectionChanged(
        () => void queryClient.invalidateQueries({ queryKey: STATUS_KEY }),
      ),
    [queryClient],
  );
  return thirdEyeVariant({
    zofListed,
    consoleEnabled,
    personal: askStatus ? (status?.kind ?? null) : null,
    isAdmin,
  });
}
