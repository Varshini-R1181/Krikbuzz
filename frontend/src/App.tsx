import { useCallback, useEffect, useRef, useState } from "react";
import AskTab from "./components/AskTab";
import AuthModal from "./components/AuthModal";
import ChatTab from "./components/ChatTab";
import FeedTab from "./components/FeedTab";
import LegalFooter from "./components/LegalFooter";
import LegalPage from "./components/LegalPage";
import PredictTab from "./components/PredictTab";
import Scoreboard from "./components/Scoreboard";
import TableTab from "./components/TableTab";
import BrandMark from "./components/BrandMark";
import OpeningIntro from "./components/OpeningIntro";
import { resolveRoute, routePath, type AppRoute } from "./lib/routes";
import {
  applyTheme,
  getInitialTheme,
  getThemeToggleLabel,
  readThemePreference,
  saveThemePreference,
  type Theme,
} from "./lib/theme";
import {
  fetchAuthConfig,
  fetchBallsWindow,
  fetchChat,
  fetchCommentary,
  fetchLeaderboard,
  fetchMatches,
  fetchMe,
  fetchSummaries,
} from "./lib/api";
import {
  computeCatchUpSummary,
  isReplayedBall,
  type CatchUpSummary,
} from "./lib/catchUp";
import {
  advanceCursorFromBalls,
  buildWsUrl,
  calcBackoffMs,
  mergeBall,
  parseBallMessage,
  pickNewerScorecard,
} from "./lib/live";
import {
  formatOfflineTimestamp,
  loadOfflineSnapshot,
  saveOfflineSnapshot,
} from "./lib/offlineCache";
import type {
  AuthResponse,
  BallMessage,
  ChatMessage,
  CommentaryItem,
  ConnectionStatus,
  InningsSummary,
  LeaderboardEntry,
  MatchScorecard,
  PredictionWindow,
  TabId,
  User,
} from "./lib/types";

const MATCH_ID = "demo";
const TOKEN_KEY = "krikbuzz_token";

const TABS: { id: TabId; label: string }[] = [
  { id: "feed", label: "Feed" },
  { id: "predict", label: "Predict" },
  { id: "chat", label: "Chat" },
  { id: "ask", label: "Ask" },
  { id: "table", label: "Table" },
];

const TAB_ICON_PATHS: Record<TabId, string> = {
  feed: "M4 7h16M4 12h11M4 17h16M18 10l3 2-3 2",
  predict: "M12 3v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6 2.1 2.1m0-12.8-2.1 2.1m-8.6 8.6-2.1 2.1M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  chat: "M20 11.5a7.5 7.5 0 0 1-7.5 7.5 8 8 0 0 1-3.6-.85L4 20l1.25-4.05A7.5 7.5 0 1 1 20 11.5Z",
  ask: "M9.5 9a2.5 2.5 0 1 1 4.1 1.9c-1.05.9-1.6 1.25-1.6 2.6m0 3h.01M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z",
  table: "M4 5h16v14H4zM4 10h16M10 5v14m5-14v14",
};

function TabIcon({ id }: { id: TabId }) {
  return (
    <svg
      className="sidebar-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={TAB_ICON_PATHS[id]} />
    </svg>
  );
}

export default function App() {
  const [route, setRoute] = useState<AppRoute>(() =>
    typeof window !== "undefined" ? resolveRoute(window.location.pathname) : "match"
  );
  const [theme, setTheme] = useState<Theme>(() => getInitialTheme());
  const [hasExplicitTheme, setHasExplicitTheme] = useState(
    () => readThemePreference() !== null
  );

  useEffect(() => {
    const onPopState = () => {
      setRoute(resolveRoute(window.location.pathname));
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    const preference = window.matchMedia("(prefers-color-scheme: dark)");
    const updateFromSystem = (event: MediaQueryListEvent) => {
      if (!hasExplicitTheme) setTheme(event.matches ? "dark" : "light");
    };
    preference.addEventListener("change", updateFromSystem);
    return () => preference.removeEventListener("change", updateFromSystem);
  }, [hasExplicitTheme]);

  useEffect(() => {
    applyTheme(theme);
    const color = getComputedStyle(document.documentElement)
      .getPropertyValue("--browser-theme-color")
      .trim();
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", color);
  }, [theme]);

  const navigate = useCallback((nextRoute: AppRoute) => {
    const targetPath = routePath(nextRoute);
    if (window.location.pathname !== targetPath) {
      window.history.pushState({}, "", targetPath);
    }
    setRoute(nextRoute);
    window.scrollTo(0, 0);
  }, []);

  const toggleTheme = useCallback(() => {
    const nextTheme = theme === "dark" ? "light" : "dark";
    applyTheme(nextTheme);
    setTheme(nextTheme);
    setHasExplicitTheme(true);
    saveThemePreference(nextTheme);
  }, [theme]);

  if (route === "privacy" || route === "terms") {
    return <LegalPage page={route} onNavigate={navigate} />;
  }

  return <MatchApp onNavigate={navigate} theme={theme} onToggleTheme={toggleTheme} />;
}

interface MatchAppProps {
  onNavigate: (route: AppRoute) => void;
  theme: Theme;
  onToggleTheme: () => void;
}

function MatchApp({ onNavigate, theme, onToggleTheme }: MatchAppProps) {
  const [initialSnapshot] = useState(() => loadOfflineSnapshot());
  const [activeTab, setActiveTab] = useState<TabId>("feed");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [compactNavigation, setCompactNavigation] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(max-width: 959px)").matches
  );
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const sidebarRef = useRef<HTMLElement | null>(null);
  const tabScrollPositionsRef = useRef<Record<TabId, number>>({
    feed: 0,
    predict: 0,
    chat: 0,
    ask: 0,
    table: 0,
  });
  const [scorecard, setScorecard] = useState<MatchScorecard | null>(
    () => initialSnapshot?.scorecard ?? null
  );
  const [balls, setBalls] = useState<BallMessage[]>(() => initialSnapshot?.balls ?? []);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(
    () => initialSnapshot?.updatedAt ?? null
  );
  const [leaderboard, setLeaderboard] = useState<LeaderboardEntry[]>([]);
  const [openWindow, setOpenWindow] = useState<PredictionWindow | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [commentaryBySeq, setCommentaryBySeq] = useState<Record<number, CommentaryItem>>({});
  const [summaries, setSummaries] = useState<InningsSummary[]>([]);

  const [matchLoading, setMatchLoading] = useState(() => !initialSnapshot?.scorecard);
  const [matchError, setMatchError] = useState<string | null>(null);
  const [ballsLoading, setBallsLoading] = useState(
    () => (initialSnapshot?.balls.length ?? 0) === 0
  );
  const [ballsError, setBallsError] = useState<string | null>(null);
  const [lbLoading, setLbLoading] = useState(true);
  const [lbError, setLbError] = useState<string | null>(null);
  const [chatLoading, setChatLoading] = useState(true);
  const [chatError, setChatError] = useState<string | null>(null);

  const [connectionStatus, setConnectionStatus] = useState<ConnectionStatus>(
    typeof navigator !== "undefined" && !navigator.onLine ? "offline" : "reconnecting"
  );

  const [token, setToken] = useState<string | null>(() => {
    try {
      return window.localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  });
  const [user, setUser] = useState<User | null>(null);
  const [googleClientId, setGoogleClientId] = useState<string | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [resyncNotice, setResyncNotice] = useState<string | null>(null);
  const [catchUp, setCatchUp] = useState<CatchUpSummary | null>(null);
  const [highlightedBallSeq, setHighlightedBallSeq] = useState<number | null>(null);
  const highlightTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const breakpoint = window.matchMedia("(max-width: 959px)");
    const updateNavigationMode = () => {
      setCompactNavigation(breakpoint.matches);
      if (!breakpoint.matches) setSidebarOpen(false);
    };
    breakpoint.addEventListener("change", updateNavigationMode);
    return () => breakpoint.removeEventListener("change", updateNavigationMode);
  }, []);

  useEffect(() => {
    sidebarRef.current?.toggleAttribute("inert", compactNavigation && !sidebarOpen);
  }, [compactNavigation, sidebarOpen]);

  useEffect(() => {
    if (!sidebarOpen || !compactNavigation) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    sidebarRef.current?.querySelector<HTMLButtonElement>("[data-section-active='true']")?.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setSidebarOpen(false);
        menuButtonRef.current?.focus();
        return;
      }
      if (event.key !== "Tab") return;
      const controls = Array.from(
        sidebarRef.current?.querySelectorAll<HTMLButtonElement>(
          "button:not(:disabled)"
        ) ?? []
      );
      const first = controls[0];
      const last = controls[controls.length - 1];
      if (!first || !last) return;
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [compactNavigation, sidebarOpen]);

  // Never initialize cursor from cached scorecard summary — only from cached balls actually received.
  const lastSeqRef = useRef<number>(
    advanceCursorFromBalls(0, initialSnapshot?.balls ?? [])
  );
  const latestScorecardRef = useRef<MatchScorecard | null>(initialSnapshot?.scorecard ?? null);
  const latestBallsRef = useRef<BallMessage[]>(initialSnapshot?.balls ?? []);
  const lastOverKeyRef = useRef<string>(
    initialSnapshot && initialSnapshot.balls.length > 0
      ? (() => {
          const tail = initialSnapshot.balls[initialSnapshot.balls.length - 1];
          return `${tail.cycle}-${tail.innings}-${tail.over}`;
        })()
      : ""
  );
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const attemptRef = useRef<number>(0);
  const unmountedRef = useRef<boolean>(false);
  const hasConnectedOnceRef = useRef<boolean>(false);
  const catchUpWindowRef = useRef<{
    active: boolean;
    sinceSeq: number;
    balls: BallMessage[];
    settleTimer: number | null;
  }>({ active: false, sinceSeq: 0, balls: [], settleTimer: null });

  const finalizeCatchUp = useCallback(() => {
    const win = catchUpWindowRef.current;
    if (win.settleTimer !== null) {
      window.clearTimeout(win.settleTimer);
      win.settleTimer = null;
    }
    if (!win.active) return;
    win.active = false;
    const summary = computeCatchUpSummary(win.balls);
    win.balls = [];
    if (summary) {
      setCatchUp(summary);
    }
  }, []);

  const persistSnapshot = useCallback(
    (nextScorecard: MatchScorecard | null, nextBalls: BallMessage[]) => {
      const nowIso = new Date().toISOString();
      latestScorecardRef.current = nextScorecard;
      latestBallsRef.current = nextBalls;
      setLastUpdatedAt(nowIso);
      saveOfflineSnapshot(nextScorecard, nextBalls, nowIso);
    },
    []
  );

  const loadMatch = useCallback(async () => {
    try {
      const matches = await fetchMatches();
      const match = matches.find((m) => m.id === MATCH_ID) ?? matches[0];
      if (!match) {
        setMatchError("Demo match is not available yet.");
        return;
      }
      // Never advance lastSeqRef from score summary; only received balls advance the cursor.
      const nextScorecard = pickNewerScorecard(latestScorecardRef.current, match.scorecard);
      setScorecard(nextScorecard);
      persistSnapshot(nextScorecard, latestBallsRef.current);
      setMatchError(null);
    } catch (err) {
      setMatchError(err instanceof Error ? err.message : "Failed to load scoreboard.");
    } finally {
      setMatchLoading(false);
    }
  }, [persistSnapshot]);

  const loadLeaderboard = useCallback(async () => {
    try {
      const data = await fetchLeaderboard(MATCH_ID);
      setLeaderboard(data.leaderboard);
      setOpenWindow(data.openWindow);
      setLbError(null);
    } catch (err) {
      setLbError(err instanceof Error ? err.message : "Failed to load leaderboard.");
    } finally {
      setLbLoading(false);
    }
  }, []);

  const appendChatMessage = useCallback((msg: ChatMessage) => {
    setChatMessages((prev) => {
      if (prev.some((existing) => existing.id === msg.id)) return prev;
      return [...prev, msg].slice(-100);
    });
  }, []);

  const loadChat = useCallback(async () => {
    try {
      const history = await fetchChat(MATCH_ID, 50);
      setChatMessages(history);
      setChatError(null);
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Failed to load chat.");
    } finally {
      setChatLoading(false);
    }
  }, []);

  const upsertSummary = useCallback((summary: InningsSummary) => {
    setSummaries((prev) => {
      if (prev.some((s) => s.cycle === summary.cycle && s.innings === summary.innings)) {
        return prev;
      }
      return [...prev, summary].slice(-24);
    });
  }, []);

  const loadSummaries = useCallback(async () => {
    try {
      const items = await fetchSummaries(MATCH_ID, 24);
      setSummaries(items);
    } catch {
      // Non-critical; live feed still works if summaries fail to load.
    }
  }, []);

  const loadCommentary = useCallback(async () => {
    try {
      const items = await fetchCommentary(MATCH_ID, 180);
      setCommentaryBySeq((prev) => {
        const next = { ...prev };
        for (const item of items) {
          next[item.ballSeq] = item;
        }
        return next;
      });
    } catch {
      // Commentary is non-critical; live feed keeps working if this fails.
    }
  }, []);

  const loadInitialBalls = useCallback(
    async (replaceExisting = false) => {
      if (latestBallsRef.current.length === 0) {
        setBallsLoading(true);
      }
      try {
        const since = replaceExisting ? 0 : lastSeqRef.current;
        const result = await fetchBallsWindow(MATCH_ID, since);
        if (result.truncated) {
          setResyncNotice(
            "You were away longer than the 12-cycle history limit. Reloaded the latest match feed."
          );
          const fresh = await fetchBallsWindow(MATCH_ID, 0);
          const nextBalls = fresh.balls.slice(-180);
          lastSeqRef.current = advanceCursorFromBalls(0, fresh.balls);
          if (nextBalls.length > 0) {
            const tail = nextBalls[nextBalls.length - 1];
            lastOverKeyRef.current = `${tail.cycle}-${tail.innings}-${tail.over}`;
          }
          setBalls(nextBalls);
          persistSnapshot(latestScorecardRef.current, nextBalls);
          setBallsError(null);
          return;
        }
        // Advance cursor synchronously from received balls before WS connects.
        lastSeqRef.current = replaceExisting
          ? advanceCursorFromBalls(0, result.balls)
          : advanceCursorFromBalls(lastSeqRef.current, result.balls);
        if (result.balls.length > 0) {
          const tail = result.balls[result.balls.length - 1];
          lastOverKeyRef.current = `${tail.cycle}-${tail.innings}-${tail.over}`;
        }
        let nextBalls = latestBallsRef.current;
        if (replaceExisting) {
          nextBalls = result.balls.slice(-180);
        } else {
          for (const ball of result.balls) {
            nextBalls = mergeBall(nextBalls, ball).balls;
          }
        }
        setBalls(nextBalls);
        if (replaceExisting || result.balls.length > 0) {
          persistSnapshot(latestScorecardRef.current, nextBalls);
        }
        setBallsError(null);
      } catch (err) {
        setBallsError(err instanceof Error ? err.message : "Failed to load ball feed.");
      } finally {
        setBallsLoading(false);
      }
    },
    [persistSnapshot]
  );

  // Load runtime public auth config (e.g. Google Client ID set on Render).
  useEffect(() => {
    let active = true;
    fetchAuthConfig()
      .then((cfg) => {
        if (active) setGoogleClientId(cfg.googleClientId || null);
      })
      .catch(() => {
        if (active) setGoogleClientId(null);
      });
    return () => {
      active = false;
    };
  }, []);

  // Restore saved Bearer token on mount.
  useEffect(() => {
    if (!token) {
      setUser(null);
      return;
    }
    let active = true;
    fetchMe(token)
      .then((me) => {
        if (active) setUser(me);
      })
      .catch(() => {
        if (!active) return;
        setToken(null);
        setUser(null);
        try {
          window.localStorage.removeItem(TOKEN_KEY);
        } catch {
          // Ignore storage errors in private browsing.
        }
      });
    return () => {
      active = false;
    };
  }, [token]);

  // Initial REST hydration + WebSocket connection with exponential backoff and jitter.
  useEffect(() => {
    unmountedRef.current = false;

    const clearTimer = () => {
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
    };

    const connectWs = () => {
      clearTimer();
      if (unmountedRef.current) return;
      if (!navigator.onLine) {
        setConnectionStatus("offline");
        return;
      }

      const url = buildWsUrl(MATCH_ID, lastSeqRef.current);
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        if (unmountedRef.current) return;
        attemptRef.current = 0;
        setConnectionStatus("live");

        // Show a "Catch me up" card after a real reconnect (not on the initial page open).
        if (hasConnectedOnceRef.current && lastSeqRef.current > 0) {
          const win = catchUpWindowRef.current;
          if (win.settleTimer !== null) {
            window.clearTimeout(win.settleTimer);
          }
          win.active = true;
          win.sinceSeq = lastSeqRef.current;
          win.balls = [];
          win.settleTimer = window.setTimeout(() => {
            finalizeCatchUp();
          }, 1200);
        }
        hasConnectedOnceRef.current = true;
      };

      ws.onmessage = (event) => {
        if (unmountedRef.current) return;
        let parsed: unknown;
        try {
          parsed = JSON.parse(event.data);
        } catch {
          return;
        }
        if (parsed && typeof parsed === "object" && (parsed as { type?: unknown }).type === "resync") {
          setResyncNotice(
            "You were away longer than the 12-cycle history limit. Reloaded the latest match feed."
          );
          void loadMatch();
          void loadLeaderboard();
          void loadCommentary();
          void loadInitialBalls(true);
          return;
        }
        if (parsed && typeof parsed === "object" && (parsed as { type?: unknown }).type === "summary") {
          const item = parsed as InningsSummary;
          if (
            typeof item.cycle === "number" &&
            typeof item.innings === "number" &&
            Array.isArray(item.highlights)
          ) {
            upsertSummary(item);
          }
          return;
        }
        if (parsed && typeof parsed === "object" && (parsed as { type?: unknown }).type === "commentary") {
          const item = parsed as CommentaryItem;
          if (typeof item.ballSeq === "number" && typeof item.text === "string") {
            setCommentaryBySeq((prev) => ({ ...prev, [item.ballSeq]: item }));
          }
          return;
        }
        if (parsed && typeof parsed === "object" && (parsed as { type?: unknown }).type === "chat") {
          const msg = parsed as ChatMessage;
          if (typeof msg.id === "number" && typeof msg.text === "string") {
            appendChatMessage(msg);
          }
          return;
        }
        const ball = parseBallMessage(parsed);
        if (!ball) return;

        // Collect replayed balls during a reconnect window; finalize on the first live ball.
        const win = catchUpWindowRef.current;
        if (win.active) {
          if (isReplayedBall(ball, win.sinceSeq)) {
            win.balls.push(ball);
          } else if (typeof ball.sentAt === "number") {
            finalizeCatchUp();
          }
        }

        // Advance cursor synchronously from received ball (safe under React concurrent mode).
        const wasNewSeq = ball.seq > lastSeqRef.current;
        lastSeqRef.current = advanceCursorFromBalls(lastSeqRef.current, [ball]);

        const merged = mergeBall(latestBallsRef.current, ball);
        if (merged.added) {
          setBalls(merged.balls);
          persistSnapshot(latestScorecardRef.current, merged.balls);
        }

        if (wasNewSeq) {
          setBallsError(null);
          const overKey = `${ball.cycle}-${ball.innings}-${ball.over}`;
          const overChanged = overKey !== lastOverKeyRef.current;
          lastOverKeyRef.current = overKey;
          void loadMatch();
          if (overChanged || ball.wicketType) {
            void loadLeaderboard();
          }
        }
      };

      ws.onerror = () => {
        ws.close();
      };

      ws.onclose = () => {
        if (unmountedRef.current) return;
        if (!navigator.onLine) {
          setConnectionStatus("offline");
          return;
        }
        setConnectionStatus("reconnecting");
        const delay = calcBackoffMs(attemptRef.current++);
        reconnectTimerRef.current = window.setTimeout(connectWs, delay);
      };
    };

    const onOnline = () => {
      attemptRef.current = 0;
      setConnectionStatus("reconnecting");
      void loadMatch();
      void loadLeaderboard();
      connectWs();
    };

    const onOffline = () => {
      clearTimer();
      wsRef.current?.close();
      setConnectionStatus("offline");
    };

    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);

    void Promise.all([
      loadMatch(),
      loadInitialBalls(),
      loadLeaderboard(),
      loadChat(),
      loadCommentary(),
      loadSummaries(),
    ]).then(() => {
      connectWs();
    });

    return () => {
      unmountedRef.current = true;
      clearTimer();
      if (catchUpWindowRef.current.settleTimer !== null) {
        window.clearTimeout(catchUpWindowRef.current.settleTimer);
        catchUpWindowRef.current.settleTimer = null;
      }
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [
    appendChatMessage,
    finalizeCatchUp,
    loadChat,
    loadCommentary,
    loadInitialBalls,
    loadLeaderboard,
    loadMatch,
    loadSummaries,
    upsertSummary,
  ]);

  const handleJumpToBall = useCallback((seq: number): boolean => {
    const existsInFeed = latestBallsRef.current.some((b) => b.seq === seq);
    if (!existsInFeed) {
      return false;
    }
    setActiveTab("feed");
    setHighlightedBallSeq(seq);
    if (highlightTimerRef.current !== null) {
      window.clearTimeout(highlightTimerRef.current);
    }
    highlightTimerRef.current = window.setTimeout(() => {
      setHighlightedBallSeq(null);
      highlightTimerRef.current = null;
    }, 2600);
    return true;
  }, []);

  function selectTab(tab: TabId) {
    tabScrollPositionsRef.current[activeTab] = window.scrollY;
    setActiveTab(tab);
    if (compactNavigation && sidebarOpen) {
      setSidebarOpen(false);
      menuButtonRef.current?.focus();
    }
    window.requestAnimationFrame(() => {
      window.scrollTo({ top: tabScrollPositionsRef.current[tab], behavior: "auto" });
    });
  }

  useEffect(() => {
    return () => {
      if (highlightTimerRef.current !== null) {
        window.clearTimeout(highlightTimerRef.current);
      }
    };
  }, []);

  function handleAuthenticated(auth: AuthResponse) {
    setToken(auth.token);
    setUser(auth.user);
    try {
      window.localStorage.setItem(TOKEN_KEY, auth.token);
    } catch {
      // Ignore storage errors.
    }
  }

  function handleLogout() {
    setToken(null);
    setUser(null);
    try {
      window.localStorage.removeItem(TOKEN_KEY);
    } catch {
      // Ignore storage errors.
    }
  }

  return (
    <div className="app-shell">
      <OpeningIntro />
      <header className="top-bar">
        <a className="skip-link" href="#main-content">
          Skip to match content
        </a>
        <div className="brand">
          <BrandMark />
          <span className="brand-copy">
            <span className="brand-name">Krikbuzz</span>
            <span className="brand-kicker">LIVE MATCH CENTRE</span>
          </span>
        </div>

        <div className="top-bar-actions">
          <button
            type="button"
            className="btn btn-secondary btn-icon theme-toggle"
            aria-label={getThemeToggleLabel(theme)}
            aria-pressed={theme === "dark"}
            onClick={onToggleTheme}
          >
            {theme === "dark" ? (
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v2m0 16v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42" />
              </svg>
            ) : (
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
                <path d="M20.8 14.2A8.5 8.5 0 0 1 9.8 3.2 8.7 8.7 0 1 0 20.8 14.2Z" />
              </svg>
            )}
          </button>
          {user ? (
            <div className="user-controls">
              <span className="user-name">{user.name}</span>
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleLogout}>
                Sign out
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setAuthModalOpen(true)}
            >
              Sign in
            </button>
          )}
        </div>
      </header>

      <div className={`match-workspace${sidebarCollapsed ? " match-workspace-collapsed" : ""}`}>
        <div className="match-rail">
          <div className="sticky-head">
            <div className="match-toolbar">
              <button
                ref={menuButtonRef}
                type="button"
                className="mobile-menu-button"
                aria-label="Open match sections"
                aria-expanded={sidebarOpen}
                aria-controls="match-sidebar"
                onClick={() => setSidebarOpen(true)}
              >
                <svg
                  viewBox="0 0 24 24"
                  width="20"
                  height="20"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path d="M4 6h16M4 12h16M4 18h16" />
                </svg>
                <span>Sections</span>
              </button>
            </div>
            <Scoreboard
              scorecard={scorecard}
              loading={matchLoading}
              error={matchError}
              connectionStatus={connectionStatus}
              onRetry={() => {
                setMatchLoading(true);
                void loadMatch();
              }}
            />
          </div>

          {sidebarOpen && compactNavigation && (
            <button
              type="button"
              className="sidebar-scrim"
              aria-label="Close match sections"
              onClick={() => {
                setSidebarOpen(false);
                menuButtonRef.current?.focus();
              }}
            />
          )}
          <aside
            ref={sidebarRef}
            id="match-sidebar"
            className={`section-sidebar${sidebarOpen && compactNavigation ? " section-sidebar-open" : ""}${sidebarCollapsed && !compactNavigation ? " section-sidebar-collapsed" : ""}`}
            aria-label="Match sections"
            aria-hidden={compactNavigation && !sidebarOpen}
          >
            <div className="sidebar-heading">
              {compactNavigation ? (
                <span className="sidebar-title">MATCH SECTIONS</span>
              ) : !sidebarCollapsed ? (
                <span className="sidebar-title">MATCH CENTRE</span>
              ) : null}
              {compactNavigation ? (
                <button
                  type="button"
                  className="sidebar-close-button"
                  aria-label="Close match sections"
                  onClick={() => {
                    setSidebarOpen(false);
                    menuButtonRef.current?.focus();
                  }}
                >
                  <span aria-hidden="true">×</span>
                </button>
              ) : (
                <button
                  type="button"
                  className="sidebar-collapse-button"
                  aria-label={sidebarCollapsed ? "Expand navigation" : "Collapse navigation"}
                  aria-expanded={!sidebarCollapsed}
                  onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
                >
                  <svg
                    viewBox="0 0 24 24"
                    width="18"
                    height="18"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d={sidebarCollapsed ? "m9 18 6-6-6-6" : "m15 18-6-6 6-6"} />
                  </svg>
                </button>
              )}
            </div>
            <nav className="section-nav" aria-label="Match sections">
              {TABS.map((tab) => {
                const isActive = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    className={`section-nav-button${isActive ? " section-nav-button-active" : ""}`}
                    data-section-active={isActive}
                    aria-current={isActive ? "page" : undefined}
                    aria-controls={`panel-${tab.id}`}
                    aria-label={tab.label}
                    title={sidebarCollapsed && !compactNavigation ? tab.label : undefined}
                    onClick={() => selectTab(tab.id)}
                  >
                    <TabIcon id={tab.id} />
                    <span className="sidebar-label">{tab.label}</span>
                  </button>
                );
              })}
            </nav>
          </aside>
        </div>

        <main id="main-content" className="main-content" tabIndex={-1}>
        {connectionStatus === "offline" && (
          <div className="offline-banner" role="status" aria-live="polite">
            {lastUpdatedAt
              ? `Offline, last updated ${formatOfflineTimestamp(lastUpdatedAt)}`
              : "Offline — waiting for connection"}
          </div>
        )}
        {resyncNotice && (
          <div className="resync-notice" role="status" aria-live="polite">
            <span>{resyncNotice}</span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setResyncNotice(null)}
            >
              Dismiss
            </button>
          </div>
        )}
        {catchUp && (
          <section className="catchup-card" role="status" aria-live="polite" aria-label="Catch me up">
            <div className="catchup-head">
              <div>
                <strong>Catch me up</strong>
                <span className="catchup-sub">
                  {" "}
                  · {catchUp.ballsCount} ball{catchUp.ballsCount === 1 ? "" : "s"} missed (#
                  {catchUp.fromSeq}
                  {catchUp.toSeq > catchUp.fromSeq ? `–#${catchUp.toSeq}` : ""})
                </span>
              </div>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setCatchUp(null)}
              >
                Dismiss
              </button>
            </div>
            <div className="catchup-stats">
              <div className="catchup-stat">
                <span className="catchup-val">{catchUp.runs}</span>
                <span className="catchup-lbl">Runs</span>
              </div>
              <div className="catchup-stat">
                <span className="catchup-val">{catchUp.wickets}</span>
                <span className="catchup-lbl">Wickets</span>
              </div>
              <div className="catchup-stat">
                <span className="catchup-val">{catchUp.boundaries}</span>
                <span className="catchup-lbl">
                  Boundaries
                  {catchUp.boundaries > 0 ? ` (${catchUp.fours}×4, ${catchUp.sixes}×6)` : ""}
                </span>
              </div>
            </div>
            {catchUp.keyMoments.length > 0 && (
              <ul className="catchup-moments">
                {catchUp.keyMoments.map((moment, idx) => (
                  <li key={idx}>{moment}</li>
                ))}
              </ul>
            )}
          </section>
        )}
        <div id="panel-feed" className="match-panel" hidden={activeTab !== "feed"}>
          <FeedTab
            balls={balls}
            commentaryBySeq={commentaryBySeq}
            summaries={summaries}
            loading={ballsLoading}
            error={ballsError}
            highlightedSeq={highlightedBallSeq}
            onRetry={() => {
              void loadInitialBalls();
              void loadMatch();
              void loadCommentary();
              void loadSummaries();
            }}
          />
        </div>

        <div id="panel-predict" className="match-panel" hidden={activeTab !== "predict"}>
          <PredictTab
            matchId={MATCH_ID}
            user={user}
            token={token}
            openWindow={openWindow}
            loading={lbLoading}
            error={lbError}
            onRetry={() => {
              setLbLoading(true);
              void loadLeaderboard();
            }}
            onRequestAuth={() => setAuthModalOpen(true)}
            onPredicted={() => {
              void loadLeaderboard();
            }}
          />
        </div>

        <div id="panel-chat" className="match-panel" hidden={activeTab !== "chat"}>
          <ChatTab
            matchId={MATCH_ID}
            messages={chatMessages}
            loading={chatLoading}
            error={chatError}
            user={user}
            token={token}
            onRetry={() => {
              setChatLoading(true);
              void loadChat();
            }}
            onRequestAuth={() => setAuthModalOpen(true)}
            onMessageSent={appendChatMessage}
          />
        </div>

        <div id="panel-ask" className="match-panel" hidden={activeTab !== "ask"}>
          <AskTab matchId={MATCH_ID} token={token} onJumpToBall={handleJumpToBall} />
        </div>

        <div id="panel-table" className="match-panel" hidden={activeTab !== "table"}>
          <TableTab
            entries={leaderboard}
            loading={lbLoading}
            error={lbError}
            currentUserId={user?.id ?? null}
            onRetry={() => {
              setLbLoading(true);
              void loadLeaderboard();
            }}
          />
        </div>
        </main>
      </div>

      <LegalFooter activeRoute="match" onNavigate={onNavigate} />

      <AuthModal
        open={authModalOpen}
        googleClientId={googleClientId}
        onClose={() => setAuthModalOpen(false)}
        onAuthenticated={handleAuthenticated}
      />
    </div>
  );
}
