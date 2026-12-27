export type AppRoute = "match" | "privacy" | "terms";

export function resolveRoute(pathname: string): AppRoute {
  const withoutTrailing = pathname.replace(/\/+$/, "").toLowerCase();
  if (withoutTrailing === "/privacy") return "privacy";
  if (withoutTrailing === "/terms") return "terms";
  return "match";
}

export function routePath(route: AppRoute): string {
  switch (route) {
    case "privacy":
      return "/privacy";
    case "terms":
      return "/terms";
    default:
      return "/";
  }
}
