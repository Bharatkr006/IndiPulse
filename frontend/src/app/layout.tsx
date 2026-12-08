import type { Metadata } from "next";
import { Suspense } from "react";
import { Instrument_Serif, JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { AppShell } from "@/components/AppShell";

const jakarta = Plus_Jakarta_Sans({
  variable: "--font-jakarta",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const instrumentSerif = Instrument_Serif({
  variable: "--font-serif-display",
  subsets: ["latin"],
  weight: ["400"],
  style: ["normal", "italic"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "IndiPulse — Indian IPO Intelligence & Automated Screening",
  description:
    "Institutional-grade Indian IPO discovery, DRHP/RHP research, valuation, scoring framework, and historically validated listing analytics.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${jakarta.variable} ${instrumentSerif.variable} ${jetbrainsMono.variable} font-sans antialiased bg-[#F6F4EF] text-[#0B1523]`}
      >
        <AuthProvider>
          <Suspense
            fallback={
              <div className="min-h-screen bg-[#F6F4EF] p-6 text-xs font-mono text-slate-500">
                Initializing IndiPulse workspace...
              </div>
            }
          >
            <AppShell>{children}</AppShell>
          </Suspense>
        </AuthProvider>
      </body>
    </html>
  );
}
