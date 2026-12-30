import type { Metadata, Viewport } from "next";
import "@fontsource-variable/funnel-display/wght.css";
import "@fontsource-variable/funnel-sans/wght.css";
import "@fontsource-variable/commit-mono/wght.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "Dwarpal: every tool call, checked before it runs",
  description: "Dwarpal checks every tool call an AI agent makes, and lets it through, holds it for a person or blocks it.",
};
export const viewport: Viewport = { themeColor: "#0e1113" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
