import type { AnyBlock } from "./blocks";
import type { ComposerSendOptions } from "./messageQueue";
import type { StoredReplyDraft } from "./replyDraft";
import { isSystemUserContent } from "./systemMessage";
import { getFileEditDiff } from "./toolEditDiff";

/** Which invite card Neutral shows in Zof's place. */
export type ThirdEyeVariant = "server" | "connect" | "member";

// The server's ADDRESS rule (omnigent/server/zof_workspace_answers.py), so the client
// never intercepts a message the server would not treat as addressed to Zof.
const ZOF_ADDRESS = /^\s*@zof(?=[\s,:!?]|$)/i;

export function addressesZof(text: string): boolean {
  return ZOF_ADDRESS.test(text);
}

/** What the server has told this viewer; null means not known (yet). */
export interface ThirdEyeFacts {
  /** `/v1/harnesses` lists `zof` only when the server's Zof service is configured. */
  zofListed: boolean | null;
  /** `enabled_connections` includes `zof` (personal Zof Console sign-in is offered). */
  consoleEnabled: boolean | null;
  /** This viewer's `/v1/connections/zof/status`. */
  personal: "connected" | "disconnected" | "disabled" | null;
  isAdmin: boolean;
}

/** The card to show instead of sending, or null to send as usual. Unknown never intercepts. */
export function thirdEyeVariant(facts: ThirdEyeFacts): ThirdEyeVariant | null {
  if (facts.zofListed !== false || facts.consoleEnabled === null) return null;
  if (!facts.consoleEnabled) return "server";
  // A connected person can still get a private workspace answer without the service.
  if (facts.personal !== "disconnected") return null;
  return facts.isAdmin ? "connect" : "member";
}

export type ComposerSend = (
  text: string,
  files?: File[],
  replyDraft?: StoredReplyDraft,
  options?: ComposerSendOptions,
) => void;

/** Wraps a send so an @Zof message Zof can't take becomes a local card, never an agent turn. */
export function zofThirdEyeSend(
  forward: ComposerSend,
  currentVariant: () => ThirdEyeVariant | null,
  invite: (text: string, variant: ThirdEyeVariant) => void,
): ComposerSend {
  return (text, files, replyDraft, options) => {
    // The server only takes a single text block as a direct question.
    const plain = !files?.length && !replyDraft;
    const variant = plain && addressesZof(text) ? currentVariant() : null;
    if (variant) {
      invite(text, variant);
      return;
    }
    forward(text, files, replyDraft, options);
  };
}

function changesFiles(block: AnyBlock): boolean {
  if (block.type !== "tool_group") return false;
  return block.executions.some(
    (execution) =>
      execution.output !== null &&
      (getFileEditDiff(execution.name, execution.arguments, execution.output)?.files.length ?? 0) >
        0,
  );
}

function isPersonTurn(block: AnyBlock): boolean {
  return block.type === "user_message" && !isSystemUserContent(block.content);
}

/** Whether the room's first file-changing agent reply belongs to its latest turn. */
export function firstFileChangeIsLatestTurn(blocks: readonly AnyBlock[]): boolean {
  const first = blocks.findIndex(changesFiles);
  if (first < 0) return false;
  return !blocks.slice(first + 1).some(isPersonTurn);
}

const NUDGE_KEY = "zof:third-eye-nudge-dismissed:";

export function isThirdEyeNudgeDismissed(sessionId: string): boolean {
  try {
    return window.localStorage.getItem(NUDGE_KEY + sessionId) === "1";
  } catch {
    return false;
  }
}

export function dismissThirdEyeNudge(sessionId: string): void {
  try {
    window.localStorage.setItem(NUDGE_KEY + sessionId, "1");
  } catch {
    // Storage can be disabled; the nudge still hides for this view.
  }
}

export const ZOF_SETTINGS_PATH = "/settings/integrations";

// The repo's self-hosting guide; the web app does not serve docs/.
export const ZOF_SETUP_GUIDE_URL =
  "https://github.com/Zof-AI/zof-neutral/blob/main/docs/zof-setup.md";

export function adminConnectNote(settingsUrl: string): string {
  return `Could you connect Zof in Neutral so it can check our changes before we ship? It takes a minute: ${settingsUrl}`;
}
