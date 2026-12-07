import type { Metadata } from "next";
import { Theme } from "@astryxdesign/core/theme";
import "@astryxdesign/core/reset.css";
import "@astryxdesign/core/astryx.css";
import { defaultThemeSlug, themes } from "../astryx-themes";
import "./globals.css";

export const metadata: Metadata = {
  title: "ClauseLens",
  description: "Ask questions about your documents, trace answers to their sources, and fill templates.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Theme theme={themes[defaultThemeSlug]} mode="light">
          {children}
        </Theme>
      </body>
    </html>
  );
}
