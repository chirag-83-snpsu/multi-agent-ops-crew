import type { Metadata } from "next";
import { Archivo_Black, Inter, Space_Mono } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth-context";
import { FloatingNav } from "@/components/nav/FloatingNav";

const archivoBlack = Archivo_Black({
  weight: "400",
  subsets: ["latin"],
  variable: "--font-archivo-black",
});

const spaceMono = Space_Mono({
  weight: ["400", "700"],
  subsets: ["latin"],
  variable: "--font-space-mono",
});

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
});

export const metadata: Metadata = {
  title: "OPS//CREW — Multi Agent Ops Crew",
  description:
    "Deterministic, observable, and human-supervised multi-agent operational automation platform.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${archivoBlack.variable} ${spaceMono.variable} ${inter.variable}`}
    >
      <body className="font-sans bg-[#FF4D00] text-black antialiased">
        <AuthProvider>
          <FloatingNav />
          {children}
        </AuthProvider>
      </body>
    </html>
  );
}
