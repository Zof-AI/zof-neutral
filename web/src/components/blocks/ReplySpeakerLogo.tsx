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
export function SpeakerMark({ speaker, className }: { speaker: ReplySpeaker; className?: string }) {
  const theme = useResolvedThemeMode();
  return (
    <img
      src={withBasePath(logos[speaker][theme])}
      alt=""
      title={speaker}
      width={32}
      height={32}
      className={className}
    />
  );
}

export function ReplySpeakerLogo({ speaker }: { speaker: ReplySpeaker }) {
  return (
    <SpeakerMark
      speaker={speaker}
      className="absolute start-0 top-0 size-7 rounded-md object-contain sm:size-8"
    />
  );
}
