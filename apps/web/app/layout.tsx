import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Market Shaker | Price Action AI",
  description: "Multi-timeframe synthetic-index price action research terminal.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
