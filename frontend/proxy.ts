import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  const dev = process.env.NODE_ENV === "development";
  // localhost and 127.0.0.1 are different browser origins and cookie stores.
  // Use the backend's configured address before the page sends any API requests.
  if (
    dev &&
    process.env.APP_ORIGIN &&
    (request.method === "GET" || request.method === "HEAD")
  ) {
    const canonical = new URL(process.env.APP_ORIGIN);
    if (
      ["localhost", "127.0.0.1"].includes(canonical.hostname) &&
      request.headers.get("host") !== canonical.host
    ) {
      canonical.pathname = request.nextUrl.pathname;
      canonical.search = request.nextUrl.search;
      const response = NextResponse.redirect(canonical);
      response.headers.set("Cache-Control", "no-store");
      return response;
    }
  }
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const policy = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    `style-src 'self' 'nonce-${nonce}'`,
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  response.headers.set("Cache-Control", "no-store");
  return response;
}
export const config = {
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico).*)"],
};
