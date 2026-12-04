import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Mock Interview | Machine Learning Engineer",
  description: "Voice-based AI mock interview platform for ML Engineer campus placements.",
};

// Explicit instead of relying on Next.js's implicit default -- pages
// (the report page included) were rendering at desktop width on phones
// with no way to fit the screen, which is what read as "not visible on
// mobile": the content was there, just laid out off-screen to the right.
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 5,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning on <html>/<body> specifically: Chrome
    // extensions (Grammarly, LastPass, dark-mode extensions, ad blockers,
    // etc.) commonly inject their own attributes into <html> or <body>
    // before React ever gets to hydrate the page. React then sees the
    // server-rendered markup not matching what it expected, throws a
    // hydration-mismatch error, and -- critically -- can abandon hydrating
    // that part of the tree, which leaves the buttons underneath it looking
    // normal but with NO click handlers actually attached. That matches
    // both symptoms reported together: Next's dev-mode error badge showing
    // "1" error at the bottom of the screen, AND "Enable sound & start"
    // doing nothing when clicked -- both in Chrome (where the extension
    // runs) and not in Safari (where it doesn't). This tells React to
    // ignore a mismatch on exactly these two tags without silencing real
    // hydration errors anywhere else in the app.
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen antialiased" suppressHydrationWarning>{children}</body>
    </html>
  );
}
