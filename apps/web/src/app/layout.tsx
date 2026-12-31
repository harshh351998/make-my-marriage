import type { Metadata } from "next";
import { Cormorant_Garamond, Manrope, Source_Code_Pro } from "next/font/google";
import { AuthProvider } from "@/components/auth/AuthProvider";
import { MotionProvider } from "@/components/layout/MotionProvider";
import { ToastProvider } from "@/components/ui";
import "./globals.css";

const cormorantGaramond = Cormorant_Garamond({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  style: ["normal", "italic"],
  variable: "--font-cormorant-garamond",
  display: "swap",
});

const manrope = Manrope({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-manrope",
  display: "swap",
});

const sourceCodePro = Source_Code_Pro({
  subsets: ["latin"],
  weight: ["400", "500"],
  variable: "--font-source-code-pro",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Make My Marriage",
  description: "One journey. Two families. A lifetime of memories.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html
      lang="en"
      className={`${cormorantGaramond.variable} ${manrope.variable} ${sourceCodePro.variable}`}
    >
      <body className="min-h-screen bg-surface text-on-surface font-sans antialiased">
        <MotionProvider>
          <ToastProvider>
            <AuthProvider>{children}</AuthProvider>
          </ToastProvider>
        </MotionProvider>
      </body>
    </html>
  );
}
