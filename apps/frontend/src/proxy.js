import { NextResponse } from "next/server";

// Paths that require a logged-in session. Kept in sync with
// AuthInitializer's protected-path list so server-side and client-side
// protection agree on every route.
const PROTECTED_PREFIXES = [
  "/oianalytics",
  "/buildup",
  "/stock-oi",
  "/sectorscope",
  "/signals",
  "/cz",
  "/journal",
  "/watchlist",
  "/dmpe",
  "/stock",
  "/ops",
  "/account",
];

export function proxy(request) {
  const { pathname } = request.nextUrl;

  const isLoggedIn = request.cookies.get("logged_in")?.value === "true";

  // 1. If user is visiting login page and already has a logged_in cookie, redirect to dashboard
  if (pathname.startsWith("/login")) {
    if (isLoggedIn) {
      return NextResponse.redirect(new URL("/oianalytics", request.url));
    }
    return NextResponse.next();
  }

  // 2. If visiting a protected page and is missing the logged_in cookie, redirect to login page
  if (PROTECTED_PREFIXES.some((p) => pathname.startsWith(p))) {
    if (!isLoggedIn) {
      const loginUrl = new URL("/login", request.url);
      loginUrl.searchParams.set("redirect", pathname);

      const response = NextResponse.redirect(loginUrl);
      // Clean up invalid cookies to prevent loops
      response.cookies.delete("accessToken");
      response.cookies.delete("refresh_token");
      response.cookies.delete("refreshToken");
      response.cookies.delete("logged_in");
      return response;
    }
    return NextResponse.next();
  }

  return NextResponse.next();
}

// Configure proxy matcher for auth pages and dashboard pages
export const config = {
  matcher: [
    "/login",
    "/oianalytics/:path*",
    "/buildup/:path*",
    "/stock-oi/:path*",
    "/sectorscope/:path*",
    "/sectorscopestructure/:path*",
    "/signals/:path*",
    "/cz/:path*",
    "/journal/:path*",
    "/watchlist/:path*",
    "/dmpe/:path*",
    "/stock/:path*",
    "/ops/:path*",
    "/account/:path*",
  ],
};
