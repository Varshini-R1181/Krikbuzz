import type { AskResponse } from "./types";

export type AskMascotState =
  | "idle"
  | "listening"
  | "thinking"
  | "answering"
  | "unsure"
  | "refusal";

interface AskMascotStateInput {
  asking: boolean;
  listening: boolean;
  error: string | null;
  response: AskResponse | null;
}

export function getAskMascotState({
  asking,
  listening,
  error,
  response,
}: AskMascotStateInput): AskMascotState {
  if (listening) return "listening";
  if (asking) return "thinking";
  if (error) return "unsure";
  if (!response) return "idle";
  if (response.answer.startsWith("I can only answer questions about the current match data")) {
    return "refusal";
  }
  return response.evidence.length > 0 ? "answering" : "unsure";
}
