import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Code2Icon,
  FlaskConicalIcon,
  GlobeIcon,
  type LucideIcon,
  MonitorIcon,
  ShieldCheckIcon,
  SmartphoneIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useThirdEyeAdmin } from "@/hooks/useZofThirdEyeVariant";
import { useServerInfo } from "@/lib/CapabilitiesContext";
import { cn } from "@/lib/utils";
import { thirdEyeVariant } from "@/lib/zofThirdEye";
import {
  fetchZofStatus,
  setZofTestsHidden,
  useZofTestsHidden,
  ZOF_STATUS_QUERY_KEY,
  ZOF_TESTS,
  type ZofConnected,
  type ZofTest,
  type ZofTestKind,
  zofTestUrl,
} from "@/lib/zofTests";
import { ThirdEyeInviteCard } from "./ThirdEyeInviteCard";

const ICONS: Record<ZofTestKind, LucideIcon> = {
  website: GlobeIcon,
  mobile: SmartphoneIcon,
  desktop: MonitorIcon,
  security: ShieldCheckIcon,
  agent: FlaskConicalIcon,
  code: Code2Icon,
};

const CARD =
  "flex min-h-11 flex-col items-start gap-2 rounded-xl border border-border bg-card p-[18px] text-left text-card-foreground transition-colors hover:border-foreground/25 hover:bg-accent/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

function CardBody({ test, openInZof }: { test: ZofTest; openInZof: boolean }) {
  const Icon = ICONS[test.kind];
  return (
    <>
      <Icon className="size-5 text-foreground" aria-hidden="true" />
      <span className="font-semibold text-foreground">{test.title}</span>
      <span className="text-[13px] leading-normal text-muted-foreground">{test.description}</span>
      {openInZof && <span className="mt-auto pt-1 text-[13px] font-medium">Open in Zof ↗</span>}
    </>
  );
}

/** The @-menu's own "Zof · Not connected" card; mounted only once asked for. */
function ZofExplainer({ onClose }: { onClose: () => void }) {
  const info = useServerInfo();
  const isAdmin = useThirdEyeAdmin();
  const consoleEnabled = info !== "loading" && (info.enabled_connections ?? []).includes("zof");
  const variant = thirdEyeVariant(consoleEnabled ? "connection" : "server", isAdmin);
  return <ThirdEyeInviteCard variant={variant} onNotNow={onClose} context="workspace" />;
}

/** "Tests · run by Zof": on the home screen under the composer, and as the /tests page. */
export function ZofTestsSection({ placement }: { placement: "home" | "page" }) {
  const hidden = useZofTestsHidden();
  const [explainerOpen, setExplainerOpen] = useState(false);
  const { data: status } = useQuery({
    queryKey: ZOF_STATUS_QUERY_KEY,
    queryFn: ({ signal }) => fetchZofStatus(signal),
    staleTime: 30_000,
    retry: false,
  });
  if (placement === "home" && hidden) return null;
  const connected: ZofConnected | null = status?.connected === true ? status : null;
  const HeadingTag = placement === "page" ? "h1" : "h2";

  return (
    <section
      aria-labelledby="zof-tests-heading"
      className="flex w-full flex-col gap-3.5 text-left"
      data-testid={`zof-tests-${placement}`}
    >
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <HeadingTag id="zof-tests-heading" className="text-lg font-semibold text-foreground">
            Tests <span className="text-sm font-normal text-muted-foreground">· run by Zof</span>
          </HeadingTag>
          <p className="text-[13px] leading-normal text-muted-foreground">
            {connected
              ? `Connected to ${connected.companyName ?? "your Zof company"} · usage comes from your Zof credits.`
              : "Zof runs your app the way a customer would and shows the evidence. Connect your company’s Zof account to start."}
          </p>
        </div>
        {placement === "home" ? (
          <Button
            variant="ghost"
            className="min-h-11 shrink-0 text-[13px] font-normal text-muted-foreground"
            onClick={() => setZofTestsHidden(true)}
          >
            Hide
          </Button>
        ) : (
          hidden && (
            <Button
              variant="ghost"
              className="min-h-11 shrink-0 text-[13px] font-normal text-muted-foreground"
              onClick={() => setZofTestsHidden(false)}
            >
              Show on home
            </Button>
          )
        )}
      </div>
      <ul className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
        {ZOF_TESTS.map((test) => {
          const href = connected ? zofTestUrl(test, connected.consoleOrigin) : null;
          return (
            <li key={test.kind} className="flex">
              {href ? (
                <a
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={cn(CARD, "w-full")}
                >
                  <CardBody test={test} openInZof />
                </a>
              ) : connected ? (
                <div className={cn(CARD, "w-full hover:border-border hover:bg-card")}>
                  <CardBody test={test} openInZof={false} />
                </div>
              ) : (
                <button
                  type="button"
                  className={cn(CARD, "w-full")}
                  onClick={() => setExplainerOpen(true)}
                >
                  <CardBody test={test} openInZof={false} />
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {!connected && (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-card/60 px-[18px] py-3.5">
          <p className="text-[13px] text-muted-foreground">
            Free to try. Bring your own model if you like. Neutral keeps working without Zof.
          </p>
          <Button
            className="min-h-11 rounded-full px-[18px] font-semibold"
            onClick={() => setExplainerOpen(true)}
          >
            Connect to Zof
          </Button>
        </div>
      )}
      {!connected && explainerOpen && <ZofExplainer onClose={() => setExplainerOpen(false)} />}
    </section>
  );
}
