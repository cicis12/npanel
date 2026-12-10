import type { Metadata } from "next";
import { headers } from "next/headers";
import "./globals.css";
export const metadata: Metadata = {
  title: "NPanel · Konto",
  description: "Panel finansowy fundacji",
};
export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  await headers(); // Dynamic rendering keeps CSP nonces unique to each response.
  return (
    <html lang="pl" className="light" suppressHydrationWarning>
      <body>{children}</body>
    </html>
  );
}
