import { useEffect, useState, useSyncExternalStore } from "react";
import { evidenceRows, resultWord } from "@/components/chat/ZofResultCard";
import { markdownToHtml } from "./copyMarkdown";
import type { ZofCheck } from "./zofVerification";

const AMOUNT = /^([A-Z]{3}) (\d+)\.(\d{2})$/;

// "USD 25.50" reads better as "25.50 US dollars"; a currency Intl does not know stays as shown.
function spokenValue(value: string): string {
  const match = AMOUNT.exec(value);
  if (!match) return value;
  const [, currency, whole, cents] = match;
  try {
    return new Intl.NumberFormat("en", {
      style: "currency",
      currency,
      currencyDisplay: "name",
      minimumFractionDigits: cents === "00" ? 0 : 2,
      maximumFractionDigits: 2,
    }).format(Number(`${whole}.${cents}`));
  } catch {
    return value;
  }
}

function sentence(text: string): string {
  const trimmed = text.trim();
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`;
}

/** What the Zof card shows, as sentences; the result word comes only from the verifier's status. */
export function zofCheckSpeech(check: ZofCheck): string {
  if (check.status === "running") return "Zof is checking the commit.";
  const charges = new Set((check.ledger_entries ?? []).map((entry) => entry.charge_id));
  const parts = [`Zof result: ${resultWord(check.status)}.`];
  for (const { label, value } of evidenceRows(check)) {
    if (typeof label !== "string" || typeof value !== "string" || !label || !value) continue;
    if (label === "Reason") parts.push(sentence(value));
    else if (charges.has(label)) parts.push(sentence(`Charge ${label}, ${spokenValue(value)}`));
    else parts.push(sentence(`${label}: ${spokenValue(value)}`));
  }
  return parts.join(" ");
}

/** A reply's markdown as the plain words it renders to, so the voice skips the syntax. */
export function markdownSpeechText(markdown: string): string {
  const template = document.createElement("template");
  template.innerHTML = markdownToHtml(markdown);
  // Blocks render on their own lines; a space keeps their words from fusing in textContent.
  for (const block of template.content.querySelectorAll(
    "p, li, h1, h2, h3, h4, h5, h6, tr, td, th, pre, blockquote, br",
  )) {
    block.after(" ");
  }
  return (template.content.textContent ?? "").replace(/\s+/g, " ").trim();
}

/** One voice for read aloud: resolves when it finishes, and stops when `signal` aborts. */
export interface VoiceProvider {
  speak: (text: string, options: { signal: AbortSignal }) => Promise<void>;
}

function getSynth(): SpeechSynthesis | null {
  const synth = globalThis.speechSynthesis as SpeechSynthesis | undefined;
  return synth && typeof globalThis.SpeechSynthesisUtterance === "function" ? synth : null;
}

function hasVoices(): boolean {
  try {
    return (getSynth()?.getVoices().length ?? 0) > 0;
  } catch {
    return false;
  }
}

/** The browser's built-in speechSynthesis: the default voice and the fallback for any other. */
export const browserVoice: VoiceProvider = {
  speak(text, { signal }) {
    return new Promise((resolve, reject) => {
      const synth = getSynth();
      if (!synth || signal.aborted) {
        resolve();
        return;
      }
      synth.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.onend = () => resolve();
      utterance.onerror = (event) => {
        const error = (event as SpeechSynthesisErrorEvent | undefined)?.error;
        if (error === undefined || error === "interrupted" || error === "canceled") resolve();
        else reject(new Error(`Speech failed: ${error}`));
      };
      signal.addEventListener(
        "abort",
        () => {
          synth.cancel();
          resolve();
        },
        { once: true },
      );
      // Called before any await, inside the click, so Safari treats it as user-initiated.
      synth.speak(utterance);
    });
  },
};

let voice: VoiceProvider = browserVoice;

/** Swaps the voice, such as a Zof-synthesized one; `null` goes back to the browser voice. */
export function setVoiceProvider(provider: VoiceProvider | null): void {
  stopReadAloud();
  voice = provider ?? browserVoice;
}

// One controller for the page, so starting any reader silences the one before it.
let speakingId: string | null = null;
let current: AbortController | null = null;
const listeners = new Set<() => void>();

function setSpeakingId(id: string | null): void {
  if (speakingId === id) return;
  speakingId = id;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getSpeakingId(): string | null {
  return speakingId;
}

async function speakWithFallback(provider: VoiceProvider, text: string, signal: AbortSignal) {
  try {
    await provider.speak(text, { signal });
  } catch {
    // A failed custom voice falls back to the browser's; the browser's own failure just ends.
    if (signal.aborted || provider === browserVoice) return;
    await browserVoice.speak(text, { signal }).catch(() => undefined);
  }
}

export function speakAloud(id: string, text: string): void {
  if (!text.trim()) return;
  current?.abort();
  const own = new AbortController();
  current = own;
  setSpeakingId(id);
  void speakWithFallback(voice, text, own.signal).finally(() => {
    // A reader that was replaced may finish later; only the current one resets the state.
    if (current !== own) return;
    current = null;
    setSpeakingId(null);
  });
}

export function stopReadAloud(): void {
  const reader = current;
  current = null;
  setSpeakingId(null);
  reader?.abort();
}

export function useReadAloud(): {
  supported: boolean;
  speakingId: string | null;
  speak: (id: string, text: string) => void;
  stop: () => void;
} {
  const id = useSyncExternalStore(subscribe, getSpeakingId, getSpeakingId);
  const [supported, setSupported] = useState(hasVoices);
  useEffect(() => {
    const synth = getSynth();
    // Chrome and Safari load voices after the page, so support is decided on voiceschanged too.
    const update = () => setSupported(hasVoices());
    update();
    if (typeof synth?.addEventListener !== "function") return;
    synth.addEventListener("voiceschanged", update);
    return () => synth.removeEventListener("voiceschanged", update);
  }, []);
  return { supported, speakingId: id, speak: speakAloud, stop: stopReadAloud };
}
