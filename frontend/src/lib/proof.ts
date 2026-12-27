import type { AskProof, ProofBall } from "./types";

export interface ProofOutcome {
  text: string;
  tone: "wicket" | "boundary" | "extra" | "run" | "dot";
}

export function formatProofOver(ball: ProofBall): string {
  return `Inn ${ball.innings} · ${ball.over}.${ball.ball_in_over}`;
}

export function formatProofButtonLabel(total: number, expanded: boolean): string {
  const unit = total === 1 ? "ball" : "balls";
  return expanded ? `Hide proof (${total} ${unit})` : `Show proof (${total} ${unit})`;
}

export function formatProofCapNotice(proof: AskProof): string | null {
  if (proof.total > proof.balls.length) {
    return `Showing latest ${proof.balls.length} of ${proof.total}`;
  }
  return null;
}

/**
 * Convert a short delivery label (e.g. "W", "4", "Wd+1", "Nb+4", "Lb2") into explicit text
 * so proof rows never rely on color alone.
 */
export function describeProofLabel(label: string): ProofOutcome {
  const raw = label.trim();
  if (raw === "W") {
    return { text: "WICKET", tone: "wicket" };
  }
  if (raw === "4") {
    return { text: "FOUR (4 runs)", tone: "boundary" };
  }
  if (raw === "6") {
    return { text: "SIX (6 runs)", tone: "boundary" };
  }
  if (raw === "0") {
    return { text: "Dot ball (0 runs)", tone: "dot" };
  }
  if (raw === "Wd") {
    return { text: "Wide (1 extra)", tone: "extra" };
  }
  if (raw.startsWith("Wd+")) {
    const extra = raw.slice(3);
    return { text: `Wide + ${extra}`, tone: "extra" };
  }
  if (raw === "Nb") {
    return { text: "No ball (1 extra)", tone: "extra" };
  }
  if (raw.startsWith("Nb+")) {
    const bat = raw.slice(3);
    return { text: `No ball + ${bat}`, tone: "extra" };
  }
  if (raw.startsWith("Lb")) {
    const runs = raw.slice(2);
    return { text: `Leg bye (${runs})`, tone: "extra" };
  }
  if (raw.startsWith("B") && raw.length > 1) {
    const runs = raw.slice(1);
    return { text: `Bye (${runs})`, tone: "extra" };
  }
  if (/^\d+$/.test(raw)) {
    const n = Number(raw);
    return { text: n === 1 ? "1 run" : `${n} runs`, tone: "run" };
  }
  return { text: raw || "Delivery", tone: "run" };
}
