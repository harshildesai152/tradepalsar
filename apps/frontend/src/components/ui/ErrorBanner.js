"use client";

// Honest data-loading error banner. Never fabricates numbers on failure —
// callers pass a `hint` explaining that data is hidden rather than stale.
export function ErrorBanner({ message, hint }) {
  if (!message) return null;
  return (
    <p
      role="alert"
      className="rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
    >
      {message} {hint || ""}
    </p>
  );
}
