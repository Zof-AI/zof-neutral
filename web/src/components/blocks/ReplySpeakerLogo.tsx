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

const OTHER_AGENT_HUES = [
  "var(--agent-hue-1)",
  "var(--agent-hue-2)",
  "var(--agent-hue-3)",
  "var(--agent-hue-4)",
] as const;

/** FNV-1a, so the same agent name always lands on the same hue. */
function nameHash(name: string): number {
  let hash = 0x811c9dc5;
  for (let i = 0; i < name.length; i += 1) {
    hash ^= name.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return hash >>> 0;
}

/** The agent's identity hue; Zof has none so green stays reserved for Passed, and other agents get a stable one of their own. */
export function speakerHue(speaker: ReplySpeaker | (string & {})): string | null {
  if (speaker === "Zof") return null;
  if (speaker === "Codex") return "var(--agent-codex)";
  if (speaker === "Claude Code" || speaker === "Claude Agent SDK") return "var(--agent-claude)";
  return OTHER_AGENT_HUES[nameHash(speaker) % OTHER_AGENT_HUES.length]!;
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
