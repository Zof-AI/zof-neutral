import { useState } from "react";
import { Message, MessageContent } from "@/components/ai-elements/message";
import type { AnyBlock } from "@/lib/blocks";
import {
  dismissThirdEyeNudge,
  firstFileChangeIsLatestTurn,
  isThirdEyeNudgeDismissed,
} from "@/lib/zofThirdEye";
import {
  collapseThirdEyeInvite,
  type ThirdEyeInvite,
  useZofThirdEyeStore,
} from "@/store/zofThirdEyeStore";
import { ThirdEyeInviteCard } from "./ThirdEyeInviteCard";
import { ThirdEyeNudge } from "./ThirdEyeNudge";

const NO_INVITES: ThirdEyeInvite[] = [];

/** Whether the room holds a local third-eye invite, so the transcript isn't treated as empty. */
export function useHasThirdEyeInvites(conversationId: string | null): boolean {
  return useZofThirdEyeStore(
    (s) => !!conversationId && (s.invites[conversationId]?.length ?? 0) > 0,
  );
}

/** The room's local Zof items: unsent @Zof messages with their cards, then the nudge. */
export function ZofThirdEyeRoom({
  conversationId,
  blocks,
  showsWorking,
}: {
  conversationId: string | null;
  blocks: readonly AnyBlock[];
  showsWorking: boolean;
}) {
  const invites = useZofThirdEyeStore((s) =>
    conversationId ? (s.invites[conversationId] ?? NO_INVITES) : NO_INVITES,
  );
  const [dismissedRoom, setDismissedRoom] = useState<string | null>(null);
  const showNudge =
    !!conversationId &&
    !showsWorking &&
    dismissedRoom !== conversationId &&
    firstFileChangeIsLatestTurn(blocks) &&
    !isThirdEyeNudgeDismissed(conversationId);

  return (
    <>
      {showNudge && (
        <ThirdEyeNudge
          onDismiss={() => {
            dismissThirdEyeNudge(conversationId);
            setDismissedRoom(conversationId);
          }}
        />
      )}
      {conversationId &&
        invites.map((invite) => (
          <div key={invite.id} className="flex flex-col gap-4" data-third-eye-invite={invite.id}>
            <Message from="user">
              <MessageContent className="whitespace-pre-wrap">{invite.text}</MessageContent>
            </Message>
            <ThirdEyeInviteCard
              variant={invite.variant}
              collapsed={invite.collapsed}
              onNotNow={() => collapseThirdEyeInvite(conversationId, invite.id)}
            />
          </div>
        ))}
    </>
  );
}
