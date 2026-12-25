/**
 * Minimal browser Web Speech API helper for Ask the match.
 */

export interface SpeechResultAlternativeLike {
  transcript?: string;
}

export interface SpeechResultLike {
  0?: SpeechResultAlternativeLike;
}

export interface SpeechRecognitionEventLike {
  results?: ArrayLike<SpeechResultLike>;
}

export interface SpeechRecognitionErrorEventLike {
  error?: string;
}

export interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

export type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

interface WindowWithSpeech {
  SpeechRecognition?: SpeechRecognitionCtor;
  webkitSpeechRecognition?: SpeechRecognitionCtor;
}

export const MAX_QUESTION_LENGTH = 300;

export function getSpeechRecognitionCtor(
  win: WindowWithSpeech | undefined = typeof window !== "undefined"
    ? (window as unknown as WindowWithSpeech)
    : undefined
): SpeechRecognitionCtor | null {
  if (!win) return null;
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

export function mapSpeechError(code?: string): string {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return "Microphone permission was denied. Allow mic access in your browser settings or type your question.";
    case "no-speech":
      return "No speech detected. Please try again and speak clearly.";
    case "network":
      return "Network error during voice recognition. Check your connection or type your question.";
    case "audio-capture":
      return "No microphone was found. Check your device or type your question.";
    case "aborted":
      return "";
    default:
      return "Voice input failed. Please try again or type your question.";
  }
}

export function extractTranscript(
  event: SpeechRecognitionEventLike,
  maxLength = MAX_QUESTION_LENGTH
): string {
  const results = event?.results;
  if (!results || typeof results.length !== "number") return "";

  const parts: string[] = [];
  for (let i = 0; i < results.length; i += 1) {
    const text = results[i]?.[0]?.transcript;
    if (typeof text === "string" && text.trim()) {
      parts.push(text.trim());
    }
  }
  return parts.join(" ").trim().slice(0, maxLength);
}
