import { create } from "zustand";
import type { ThirdEyeVariant } from "@/lib/zofThirdEye";

/** An @Zof message kept out of the agent's turn, shown with the card Neutral answered with. */
export interface ThirdEyeInvite {
  id: string;
  text: string;
  variant: ThirdEyeVariant;
  collapsed: boolean;
}

// Local to this tab on purpose: the message was never sent, so the room's history doesn't hold it.
export const useZofThirdEyeStore = create<{ invites: Record<string, ThirdEyeInvite[]> }>(() => ({
  invites: {},
}));

let nextInvite = 0;

export function addThirdEyeInvite(sessionId: string, text: string, variant: ThirdEyeVariant): void {
  const invite = { id: `third-eye-${++nextInvite}`, text, variant, collapsed: false };
  useZofThirdEyeStore.setState(({ invites }) => ({
    invites: { ...invites, [sessionId]: [...(invites[sessionId] ?? []), invite] },
  }));
}

export function collapseThirdEyeInvite(sessionId: string, id: string): void {
  useZofThirdEyeStore.setState(({ invites }) => ({
    invites: {
      ...invites,
      [sessionId]: (invites[sessionId] ?? []).map((invite) =>
        invite.id === id ? { ...invite, collapsed: true } : invite,
      ),
    },
  }));
}
