import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CareCatalyst",
  description:
    "AI-powered IT Business Operating System — opportunity workspace, Phase 1",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
