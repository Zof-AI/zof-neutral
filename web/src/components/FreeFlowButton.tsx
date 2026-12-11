import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { SparklesIcon } from "lucide-react";
import { RoomAgentMark, TypingDots } from "@/components/RoomMembers";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";
import { roomMembersKey, startFreeFlow, stopFreeFlow, useRoomMembers } from "@/lib/roomMembers";

/**
 * Starts and stops a Free Flow run: one goal for the room's agents. Shows the
 * turn count while it runs. Renders nothing when the server has no shared rooms.
 */
export function FreeFlowButton({ sessionId }: { sessionId: string }) {
  const members = useRoomMembers(sessionId);
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [goal, setGoal] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!members) return null;

  const flow = members.freeFlow?.state === "running" ? members.freeFlow : null;
  const turn = flow ? Math.min(flow.turn + 1, flow.max) : 0;

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      setOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
      await queryClient.invalidateQueries({ queryKey: roomMembersKey(sessionId) });
    }
  };
  const start = () => {
    const text = goal.trim();
    if (!text || busy) return;
    void run(async () => {
      await startFreeFlow(sessionId, text);
      setGoal("");
    });
  };

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setError(null);
      }}
    >
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          data-testid="free-flow-trigger"
          className="shrink-0 gap-1.5"
        >
          {flow ? (
            <>
              <span
                aria-hidden
                className="size-2 rounded-full bg-emerald-500 animate-free-flow-pulse motion-reduce:animate-none"
              />
              Turn {turn} of {flow.max}
            </>
          ) : (
            <>
              <SparklesIcon className="size-3.5" aria-hidden />
              Free Flow
            </>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        data-testid="free-flow-panel"
        className="menu-surface w-80 max-w-[calc(100vw-2rem)] space-y-2 rounded-[12px] p-3 ring-0"
      >
        {flow ? (
          <>
            <div className="text-ui font-medium text-foreground">Free Flow is running</div>
            <div className="h-1 overflow-hidden rounded-full bg-muted">
              <div
                role="progressbar"
                aria-label="Free Flow progress"
                aria-valuemin={0}
                aria-valuemax={flow.max}
                aria-valuenow={turn}
                style={{ width: `${flow.max > 0 ? (turn / flow.max) * 100 : 0}%` }}
                className="h-full rounded-full bg-emerald-500 transition-[width] duration-300 ease-[cubic-bezier(0.2,0,0,1)] motion-reduce:transition-none"
              />
            </div>
            <ul className="space-y-1">
              {members.agents.map((agent) => (
                <li key={agent.key} className="flex items-center gap-2 text-ui text-foreground">
                  <RoomAgentMark harness={agent.harness} className="size-4" />
                  <span className="min-w-0 flex-1 truncate">{agent.name}</span>
                  {agent.status === "working" && <TypingDots />}
                </li>
              ))}
            </ul>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => void run(() => stopFreeFlow(sessionId))}
            >
              Stop
            </Button>
          </>
        ) : (
          <>
            <div className="text-ui font-medium text-foreground">Free Flow</div>
            <p className="text-sm text-muted-foreground">
              Give the agents one goal. They'll plan, split the work and hand over to each other.
              Zof checks the result.
            </p>
            <Textarea
              aria-label="Free Flow goal"
              placeholder="What should the agents get done?"
              maxLength={2000}
              value={goal}
              onChange={(event) => setGoal(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault();
                  start();
                }
              }}
              className="min-h-16"
            />
            <Button type="button" size="sm" disabled={busy || goal.trim() === ""} onClick={start}>
              Go
            </Button>
          </>
        )}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </PopoverContent>
    </Popover>
  );
}
