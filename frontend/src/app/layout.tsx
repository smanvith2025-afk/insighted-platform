import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/components/auth-provider";
import { IntroProvider } from "@/components/intro/intro-provider";
import { MotionProvider } from "@/components/motion/motion-primitives";
import { ThemeProvider } from "@/components/theme-provider";
import "./globals.css";

const INTRO_PREPAINT_SCRIPT = `(function(){try{if(window.location.pathname==='/'&&!sessionStorage.getItem('insighted_intro_seen')&&!(window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches)){document.documentElement.dataset.intro='pending';}}catch(e){}})();`;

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
  title: "InsightEd — Find the right tech for everything you're building",
  description:
    "Discover, compare, and choose engineering laptops, tools, and campus resources with evidence-backed recommendations.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      data-theme="dark"
      suppressHydrationWarning
      className={`${inter.variable} ${jetbrainsMono.variable}`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: INTRO_PREPAINT_SCRIPT }} />
      </head>
      <body className="min-h-screen font-sans antialiased">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:left-4 focus:z-50 focus:rounded-md focus:bg-[var(--accent)] focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-[var(--accent-ink)]"
        >
          Skip to main content
        </a>
        <ThemeProvider>
          <MotionProvider>
            <AuthProvider>
              <IntroProvider>
                <AppShell />
                {children}
              </IntroProvider>
            </AuthProvider>
          </MotionProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
