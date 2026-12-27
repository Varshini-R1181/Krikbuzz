export type Role = "fan" | "admin";

export interface User {
  id: number;
  email: string;
  name: string;
  role: Role;
}

export interface AuthResponse {
  token: string;
  user: User;
}

export interface AuthConfig {
  googleClientId: string | null;
}

export type Bucket = "0-5" | "6-10" | "11+";

export interface BallMessage {
  type: "ball";
  seq: number;
  matchId: string;
  cycle: number;
  innings: number;
  over: number;
  ballInOver: number;
  striker: string;
  nonStriker: string;
  bowler: string;
  runsBat: number;
  extraType: "wide" | "noball" | "bye" | "legbye" | null;
  extraRuns: number;
  wicketType: string | null;
  playerOut: string | null;
  legal: boolean;
  label: string;
  createdAt: string | null;
  sentAt?: number;
}

export interface InningsScorecard {
  innings: number;
  battingTeam: string;
  battingCode: string;
  bowlingTeam: string;
  bowlingCode: string;
  runs: number;
  wickets: number;
  legalBalls: number;
  overs: string;
  runRate: number;
  extras: number;
  target: number | null;
  complete: boolean;
  lastSixBalls: string[];
}

export interface MatchScorecard {
  matchId: string;
  cycle: number;
  status: "live" | "innings_break" | "complete";
  result: string | null;
  innings: number;
  over: number;
  ballInOver: number;
  runs: number;
  wickets: number;
  legalBalls: number;
  overs: string;
  runRate: number;
  target: number | null;
  lastSixBalls: string[];
  striker: string;
  nonStriker: string;
  bowler: string;
  battingTeam: string;
  battingCode: string;
  bowlingTeam: string;
  bowlingCode: string;
  lastSeq: number;
  inningsList: InningsScorecard[];
}

export interface MatchSummary {
  id: string;
  title: string;
  teams: { code: string; name: string }[];
  format: string;
  status: "live" | "innings_break" | "complete";
  cycle: number;
  lastSeq: number;
  scorecard: MatchScorecard;
}

export interface PredictionWindow {
  cycle: number;
  innings: number;
  over: number;
}

export interface LeaderboardEntry {
  rank: number;
  userId: number;
  name: string;
  points: number;
  predictions: number;
  scored: number;
}

export interface LeaderboardResponse {
  leaderboard: LeaderboardEntry[];
  openWindow: PredictionWindow;
}

export interface PredictionResponse {
  id: number;
  matchId: string;
  cycle: number;
  innings: number;
  over: number;
  bucket: Bucket;
  points: number | null;
}

export interface ChatMessage {
  type?: "chat";
  id: number;
  matchId: string;
  userId: number;
  userName: string;
  text: string;
  createdAt: string | null;
}

export interface CommentaryItem {
  type?: "commentary";
  ballSeq: number;
  text: string;
  source: "llm" | "template";
}

export interface InningsSummary {
  type?: "summary";
  matchId: string;
  cycle: number;
  innings: number;
  afterSeq: number;
  headline: string;
  highlights: string[];
  source: "llm" | "template";
}

export interface ProofBall {
  seq: number;
  innings: number;
  over: number;
  ball_in_over: number;
  batter: string;
  bowler: string;
  label: string;
}

export interface AskProof {
  summary: string;
  total: number;
  balls: ProofBall[];
}

export interface AskResponse {
  answer: string;
  evidence: number[];
  proof?: AskProof;
}

export type ConnectionStatus = "live" | "reconnecting" | "offline";

export type TabId = "feed" | "predict" | "chat" | "ask" | "table";
