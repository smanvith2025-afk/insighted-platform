import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/components/auth-provider";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "InsightEd — Engineering Student Resource & Shopping Intelligence",
  description:
    "Academic-first, evidence-backed engineering resource finder, price intelligence, review verification, and compatibility platform.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${inter.variable} ${jetbrainsMono.variable}`}>
      <body className="min-h-screen bg-[#0b0e14] font-sans text-[#e6ecf5] antialiased">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:left-4 focus:z-50 focus:rounded-md focus:bg-[#38bdf8] focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-[#0b0e14]"
        >
          Skip to main content
        </a>
        <AuthProvider>
          <AppShell />
          {children}
        </AuthProvider>
      </body>
    </html>
  );
}
