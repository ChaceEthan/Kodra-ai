// Voice input via the browser Web Speech API (SpeechRecognition).
// Audio is handled by the browser's speech service; Kodra never
// records, stores, or uploads audio - only the transcript text the
// user reviews in the composer is sent, when they tap Send.

export interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives?: number;
  onresult: ((event: SpeechResultEventLike) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

export interface SpeechResultEventLike {
  resultIndex: number;
  results: ArrayLike<{
    isFinal: boolean;
    0: { transcript: string };
  }>;
}

type SpeechWindow = {
  SpeechRecognition?: new () => SpeechRecognitionLike;
  webkitSpeechRecognition?: new () => SpeechRecognitionLike;
};

/** The browser's speech-recognition constructor, or null when this
 * browser does not support voice input (honest unsupported state). */
export function speechRecognitionCtor(
  win: SpeechWindow | undefined,
): (new () => SpeechRecognitionLike) | null {
  if (!win) return null;
  return win.SpeechRecognition || win.webkitSpeechRecognition || null;
}

const KINYARWANDA_HINTS = [
  "ndashaka", "ndashaka", "ubaka", "kubaka", "kora", "mbwira",
  "ese", "niba", "kugirango", "website y", "muraho", "amakuru",
  "yego", "oya", "ndashaka ko", "ifoto", "ijwi",
];

/** Recognition language: Kinyarwanda when the composer text looks
 * Kinyarwanda, otherwise the browser language, else English. */
export function voiceLanguage(
  navigatorLanguage: string | undefined,
  composerText = "",
): string {
  const text = ` ${composerText.toLowerCase()} `;
  if (KINYARWANDA_HINTS.some((hint) => text.includes(hint))) {
    return "rw-RW";
  }
  const nav = (navigatorLanguage || "").trim();
  if (nav) return nav;
  return "en-US";
}

/** Append a transcript to existing composer text with one space. */
export function appendTranscript(existing: string, transcript: string): string {
  const spoken = transcript.trim();
  if (!spoken) return existing;
  if (!existing.trim()) return spoken;
  return `${existing.replace(/\s+$/, "")} ${spoken}`;
}

/** Join final + interim recognition results into display text. */
export function transcriptFromResults(event: SpeechResultEventLike): {
  finalText: string;
  interimText: string;
} {
  let finalText = "";
  let interimText = "";
  for (let i = 0; i < event.results.length; i += 1) {
    const result = event.results[i];
    const text = result[0]?.transcript || "";
    if (result.isFinal) finalText += text;
    else interimText += text;
  }
  return { finalText: finalText.trim(), interimText: interimText.trim() };
}

/** Friendly, honest messages - never claim recording worked. */
export function voiceErrorMessage(code: string | undefined): string {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return "Microphone permission was denied. Allow microphone access in your browser settings, then tap the mic again.";
    case "no-speech":
      return "Kodra didn't hear anything. Tap the mic and speak close to your phone.";
    case "audio-capture":
      return "No microphone was found on this device, so voice input can't start.";
    case "network":
      return "Voice input needs an internet connection and it dropped. Check your connection and try again.";
    case "language-not-supported":
      return "Voice input doesn't support that language on this device yet. Try speaking English, or type your message.";
    case "aborted":
      return "Voice input stopped.";
    default:
      return "Voice input couldn't start on this browser. You can still type your message.";
  }
}

export const VOICE_UNSUPPORTED_MESSAGE =
  "Voice input isn't supported in this browser yet. Try Chrome on Android, or type your message.";
