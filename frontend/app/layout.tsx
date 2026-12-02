import type { Metadata } from "next";
import type { ReactNode } from "react";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import AppShell from "@/components/AppShell";
import { themeInitScript } from "@/components/theme";
import { ToastProvider } from "@/components/ui";
import { AuthProvider } from "@/lib/auth";
import "./globals.css";

export const metadata: Metadata = {
  title: "HireMate - AI job application assistant",
  description: "Multi-agent assistant that prepares honest, tailored job applications.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // the theme script sets class="dark" before React hydrates, hence suppressHydrationWarning
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
      </head>
      <body>
        <ToastProvider>
          <AuthProvider>
            <AppShell>{children}</AppShell>
          </AuthProvider>
        </ToastProvider>
      </body>
    </html>
  );
}
