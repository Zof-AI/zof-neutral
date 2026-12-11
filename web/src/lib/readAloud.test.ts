import { afterEach, expect, it, vi } from "vitest";
import type { ZofCheck } from "@/lib/zofVerification";
import {
  getSpeakingId,
  markdownSpeechText,
  setVoiceProvider,
  speakAloud,
  stopReadAloud,
  zofCheckSpeech,
  type VoiceProvider,
} from "./readAloud";

const base: ZofCheck = {
  source_item_id: "posted-id",
  repo: "demo/payments",
  commit: "abc1234" + "0".repeat(33),
  run_id: "run-1",
  status: "inconclusive",
};

const payment: ZofCheck = {
  ...base,
  status: "failed",
  reason: "The retry charged the card twice.",
  order_id: "order-1",
  ledger_entries: [
    { charge_id: "LED-001", amount_cents: 2500, currency: "USD" },
    { charge_id: "LED-002", amount_cents: 2550, currency: "USD" },
  ],
  ledger_charges: 2,
  duplicate_charges: 1,
};

afterEach(() => {
  setVoiceProvider(null);
  stopReadAloud();
  vi.unstubAllGlobals();
});

it("reads a failed payment check in the card's words, amounts spoken in full", () => {
  expect(zofCheckSpeech(payment)).toBe(
    "Zof result: Failed. Change: demo/payments at abc1234. The retry charged the card twice. " +
      "Order: order-1. Charge LED-001, 25 US dollars. Charge LED-002, 25.50 US dollars. " +
      "Ledger charges: 2. Duplicate charges: 1. Total charged: 50.50 US dollars. Run: run-1.",
  );
});

it("reads only the result, change and run when there is no ledger or reason", () => {
  const speech = zofCheckSpeech(base);
  expect(speech).toBe("Zof result: Inconclusive. Change: demo/payments at abc1234. Run: run-1.");
});

it.each(["hold", "block", "error", "pass", "", undefined, 7])(
  "reads an off-vocabulary status %j as Inconclusive",
  (status) => {
    const speech = zofCheckSpeech({ ...base, status } as unknown as ZofCheck); // Malformed on purpose.
    expect(speech).toMatch(/^Zof result: Inconclusive\./);
    expect(speech).not.toMatch(/hold|block|undefined|NaN/i);
  },
);

it("never says undefined or NaN for malformed ledger amounts", () => {
  const check = {
    ...payment,
    reason: "Twice",
    ledger_entries: [
      { charge_id: "LED-001", amount_cents: 2500, currency: "USD" },
      { charge_id: "LED-002", currency: "USD" },
      { charge_id: "LED-003", amount_cents: Number.NaN, currency: "USD" },
    ],
  } as unknown as ZofCheck; // Malformed server data on purpose.
  const speech = zofCheckSpeech(check);
  expect(speech).not.toMatch(/undefined|NaN/);
  expect(speech).toContain("abc1234. Twice. Order:");
  expect(speech).toContain("Charge LED-002, Amount unavailable.");
});

it("keeps an amount in an unknown currency as the card shows it", () => {
  const check = {
    ...base,
    ledger_entries: [{ charge_id: "LED-9", amount_cents: 100, currency: "ZZZZ" }],
  } as ZofCheck;
  expect(zofCheckSpeech(check)).toContain("Charge LED-9, ZZZZ 1.00.");
});

it("says Zof is checking while the check runs", () => {
  expect(zofCheckSpeech({ ...base, status: "running" })).toBe("Zof is checking the commit.");
});

it("reads a reply's markdown as plain text without its syntax", () => {
  const text = markdownSpeechText(
    "## Plan\n\n**Fix** the `retry`:\n\n- one\n- [two](https://x.test)",
  );
  expect(text).toBe("Plan Fix the retry: one two");
});

it("does nothing without speech support", () => {
  vi.stubGlobal("speechSynthesis", undefined);
  expect(() => speakAloud("a", "hello")).not.toThrow();
  expect(() => stopReadAloud()).not.toThrow();
});

function installSpeech() {
  const synth = { speak: vi.fn(), cancel: vi.fn(), getVoices: vi.fn(() => [{}]) };
  vi.stubGlobal("speechSynthesis", synth);
  vi.stubGlobal(
    "SpeechSynthesisUtterance",
    class {
      onend: (() => void) | null = null;
      text: string;
      constructor(text: string) {
        this.text = text;
      }
    },
  );
  return synth;
}

it("speaks through an injected voice, which stop aborts", () => {
  const synth = installSpeech();
  let signal: AbortSignal | undefined;
  const voice: VoiceProvider = {
    speak: vi.fn((_text: string, options: { signal: AbortSignal }) => {
      signal = options.signal;
      return new Promise<void>(() => {});
    }),
  };
  setVoiceProvider(voice);
  speakAloud("a", "Hello");
  expect(voice.speak).toHaveBeenCalledWith("Hello", expect.anything());
  expect(synth.speak).not.toHaveBeenCalled();
  expect(getSpeakingId()).toBe("a");
  stopReadAloud();
  expect(signal?.aborted).toBe(true);
  expect(getSpeakingId()).toBeNull();
});

it("falls back to the browser voice when the injected voice fails", async () => {
  const synth = installSpeech();
  setVoiceProvider({ speak: () => Promise.reject(new Error("offline")) });
  speakAloud("a", "Hello");
  await vi.waitFor(() => expect(synth.speak).toHaveBeenCalledTimes(1));
  expect((synth.speak.mock.calls[0]![0] as { text: string }).text).toBe("Hello");
  expect(getSpeakingId()).toBe("a");
});

it("does not fall back after the reader was stopped", async () => {
  const synth = installSpeech();
  let fail: (error: Error) => void = () => undefined;
  setVoiceProvider({
    speak: () =>
      new Promise((_resolve, reject) => {
        fail = reject;
      }),
  });
  speakAloud("a", "Hello");
  stopReadAloud();
  fail(new Error("aborted"));
  await new Promise((resolve) => {
    setTimeout(resolve, 0);
  });
  expect(synth.speak).not.toHaveBeenCalled();
});
