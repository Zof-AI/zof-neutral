import { ZofScannerIcon } from "@/components/icons/ZofScannerIcon";
import { useResolvedThemeMode } from "@/components/theme/useResolvedThemeMode";
import { withBasePath } from "@/lib/basePath";
import type { ReplySpeaker } from "@/lib/conversationItems";

const claudeLogo = { light: "/agent-logos/claude.png", dark: "/agent-logos/claude.png" };
const logos = {
  Codex: { light: "/agent-logos/codex.png", dark: "/agent-logos/codex-dark.png" },
  "Claude Code": claudeLogo,
  "Claude Agent SDK": claudeLogo,
  Zof: { light: "/zof-mark.png", dark: "/zof-mark-dark.png" },
} satisfies Record<ReplySpeaker, { light: string; dark: string }>;

/** The agent's mark as its replies show it, sized by ``className``. */
export function SpeakerMark({
  speaker,
  className,
  size = 32,
}: {
  speaker: ReplySpeaker;
  className?: string;
  size?: number;
}) {
  const theme = useResolvedThemeMode();
  return (
    <img
      src={withBasePath(logos[speaker][theme])}
      alt=""
      title={speaker}
      width={size}
      height={size}
      className={className}
    />
  );
}

/** The agent's identity hue; Zof has none so green stays reserved for Passed. */
export function speakerHue(speaker: ReplySpeaker): string | null {
  if (speaker === "Codex") return "var(--agent-codex)";
  if (speaker === "Zof") return null;
  return "var(--agent-claude)";
}

/** Logo, name and identity rule above a reply; the enclosing group already names the speaker. */
export function ReplySpeakerHeader({
  speaker,
  working = false,
}: {
  speaker: ReplySpeaker;
  working?: boolean;
}) {
  const hue = speakerHue(speaker);
  return (
    <div aria-hidden="true" className="mb-1.5 flex min-w-0 items-center gap-2">
      {speaker === "Zof" ? (
        <ZofScannerIcon scanning={working} className="size-5 shrink-0" />
      ) : (
        <SpeakerMark
          speaker={speaker}
          size={20}
          className="size-5 shrink-0 rounded object-contain"
        />
      )}
      <span className="shrink-0 text-[12px] font-medium leading-4 text-muted-foreground">
        {speaker}
      </span>
      {hue && (
        <span
          data-testid="speaker-rule"
          className="h-px w-8 shrink-0"
          style={{ backgroundColor: hue }}
        />
      )}
    </div>
  );
}
