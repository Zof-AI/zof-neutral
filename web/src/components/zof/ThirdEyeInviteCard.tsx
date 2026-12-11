import { useState } from "react";
import { Button } from "@/components/ui/button";
import { withBasePath } from "@/lib/basePath";
import { copyText } from "@/lib/clipboard";
import {
  adminConnectNote,
  type ThirdEyeVariant,
  ZOF_SETTINGS_PATH,
  ZOF_SETUP_GUIDE_URL,
} from "@/lib/zofThirdEye";
import { ZofLens } from "./ZofLens";

const NOT_CONNECTED = "Zof isn’t connected in this room yet.";

const FOOT: Record<ThirdEyeVariant, string> = {
  server: "For self-hosted Neutral: a two-step guide for whoever runs this server.",
  connect: "Takes a minute: you approve it in your Zof Console.",
  member: "Copies a short note with a link your admin can open.",
};

const PILL = "h-8 rounded-full px-3.5 text-sm font-medium";

function AskAnAdmin() {
  const [copied, setCopied] = useState(false);
  const ask = async () => {
    const url = new URL(withBasePath(ZOF_SETTINGS_PATH), window.location.origin).href;
    try {
      await copyText(adminConnectNote(url));
      setCopied(true);
    } catch {
      // Clipboard refused (permissions, insecure origin): leave the button as it was.
    }
  };
  return (
    <Button className={PILL} onClick={() => void ask()}>
      {copied ? "Copied" : "Ask an admin to connect"}
    </Button>
  );
}

function PrimaryAction({ variant }: { variant: ThirdEyeVariant }) {
  if (variant === "member") return <AskAnAdmin />;
  const external = variant === "server";
  return (
    <Button className={PILL} asChild>
      <a
        href={external ? ZOF_SETUP_GUIDE_URL : withBasePath(ZOF_SETTINGS_PATH)}
        {...(external && { target: "_blank", rel: "noopener noreferrer" })}
      >
        {external ? "Set up Zof" : "Connect Zof"}
      </a>
    </Button>
  );
}

/** Neutral's answer in Zof's place when an @Zof message can't reach Zof yet. */
export function ThirdEyeInviteCard({
  variant,
  collapsed = false,
  onNotNow,
}: {
  variant: ThirdEyeVariant;
  collapsed?: boolean;
  onNotNow: () => void;
}) {
  if (collapsed) {
    return <p className="text-sm text-muted-foreground">{NOT_CONNECTED}</p>;
  }
  return (
    <section
      aria-label="Zof"
      className="flex max-w-md flex-col gap-3 rounded-[12px] border border-border bg-card p-[18px] text-card-foreground"
    >
      <div className="flex items-center gap-3">
        <ZofLens />
        <h3 className="text-[15px] font-semibold">Add a third eye before you ship</h3>
      </div>
      <p className="text-sm leading-normal text-muted-foreground">
        Your agents built it. Zof runs the change and checks it really works, with the evidence to
        show for it. {NOT_CONNECTED}
      </p>
      <div className="flex flex-wrap gap-2">
        <PrimaryAction variant={variant} />
        <Button variant="outline" className={PILL} onClick={onNotNow}>
          Not now
        </Button>
      </div>
      <p className="text-xs leading-normal text-muted-foreground">{FOOT[variant]}</p>
    </section>
  );
}
