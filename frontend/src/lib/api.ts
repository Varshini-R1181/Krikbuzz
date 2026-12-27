import type {
  AskResponse,
  AuthConfig,
  AuthResponse,
  BallMessage,
  Bucket,
  ChatMessage,
  CommentaryItem,
  InningsSummary,
  LeaderboardResponse,
  MatchSummary,
  PredictionResponse,
  User,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(path, { ...options, headers });
  let payload: unknown = null;
  try {
    payload = await res.json();
  } catch {
    payload = null;
  }

  if (!res.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload
        ? formatDetail((payload as { detail: unknown }).detail)
        : `Request failed (${res.status})`;
    throw new ApiError(res.status, detail);
  }
  return payload as T;
}

function formatDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0];
    if (first && typeof first === "object" && "msg" in first) {
      return String((first as { msg: unknown }).msg);
    }
  }
  return "Request failed. Please check your input.";
}

export async function signup(email: string, password: string, name: string): Promise<AuthResponse> {
  return requestJson<AuthResponse>("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify({ email, password, name }),
  });
}

export async function login(email: string, password: string): Promise<AuthResponse> {
  return requestJson<AuthResponse>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function requestPasswordReset(email: string): Promise<{ message: string }> {
  return requestJson<{ message: string }>("/api/auth/password-reset/request", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function confirmPasswordReset(
  token: string,
  newPassword: string
): Promise<{ message: string }> {
  return requestJson<{ message: string }>("/api/auth/password-reset/confirm", {
    method: "POST",
    body: JSON.stringify({ token, new_password: newPassword }),
  });
}

export async function fetchAuthConfig(): Promise<AuthConfig> {
  return requestJson<AuthConfig>("/api/auth/config");
}

export async function loginWithGoogle(credential: string): Promise<AuthResponse> {
  return requestJson<AuthResponse>("/api/auth/google", {
    method: "POST",
    body: JSON.stringify({ credential }),
  });
}

export async function fetchMe(token: string): Promise<User> {
  return requestJson<User>("/api/auth/me", {}, token);
}

export async function fetchMatches(): Promise<MatchSummary[]> {
  const data = await requestJson<{ matches: MatchSummary[] }>("/api/matches");
  return data.matches;
}

export interface BallsWindowResponse {
  balls: BallMessage[];
  minRetainedSeq: number | null;
  truncated: boolean;
}

export async function fetchBallsWindow(
  matchId: string,
  since: number
): Promise<BallsWindowResponse> {
  const data = await requestJson<Partial<BallsWindowResponse> & { balls: BallMessage[] }>(
    `/api/matches/${encodeURIComponent(matchId)}/balls?since=${encodeURIComponent(String(since))}`
  );
  return {
    balls: data.balls,
    minRetainedSeq: typeof data.minRetainedSeq === "number" ? data.minRetainedSeq : null,
    truncated: Boolean(data.truncated),
  };
}

export async function fetchBalls(matchId: string, since: number): Promise<BallMessage[]> {
  const data = await fetchBallsWindow(matchId, since);
  return data.balls;
}

export async function fetchLeaderboard(matchId: string): Promise<LeaderboardResponse> {
  return requestJson<LeaderboardResponse>(
    `/api/matches/${encodeURIComponent(matchId)}/leaderboard`
  );
}

export async function submitPrediction(
  matchId: string,
  innings: number,
  over: number,
  bucket: Bucket,
  token: string
): Promise<PredictionResponse> {
  return requestJson<PredictionResponse>(
    `/api/matches/${encodeURIComponent(matchId)}/predictions`,
    {
      method: "POST",
      body: JSON.stringify({ innings, over, bucket }),
    },
    token
  );
}

export async function fetchChat(matchId: string, limit = 50): Promise<ChatMessage[]> {
  const data = await requestJson<{ messages: ChatMessage[] }>(
    `/api/matches/${encodeURIComponent(matchId)}/chat?limit=${limit}`
  );
  return data.messages;
}

export async function postChat(
  matchId: string,
  text: string,
  token: string
): Promise<ChatMessage> {
  return requestJson<ChatMessage>(
    `/api/matches/${encodeURIComponent(matchId)}/chat`,
    {
      method: "POST",
      body: JSON.stringify({ text }),
    },
    token
  );
}

export async function fetchCommentary(
  matchId: string,
  limit = 180
): Promise<CommentaryItem[]> {
  const data = await requestJson<{ commentary: CommentaryItem[] }>(
    `/api/matches/${encodeURIComponent(matchId)}/commentary?limit=${limit}`
  );
  return data.commentary;
}

export async function fetchSummaries(
  matchId: string,
  limit = 24
): Promise<InningsSummary[]> {
  const data = await requestJson<{ summaries: InningsSummary[] }>(
    `/api/matches/${encodeURIComponent(matchId)}/summaries?limit=${limit}`
  );
  return data.summaries;
}

export async function askMatch(
  matchId: string,
  question: string,
  token?: string | null
): Promise<AskResponse> {
  return requestJson<AskResponse>(
    `/api/matches/${encodeURIComponent(matchId)}/ask`,
    {
      method: "POST",
      body: JSON.stringify({ question }),
    },
    token
  );
}
