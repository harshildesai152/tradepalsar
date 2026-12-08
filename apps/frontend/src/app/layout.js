import { Sora, DM_Sans, Manrope, JetBrains_Mono } from "next/font/google";
import { ThemeProvider } from "@/components/ThemeProvider";
import { AuthInitializer } from "@/components/AuthInitializer";
import "./globals.css";

const sora = Sora({
  variable: "--font-sora",
  subsets: ["latin"],
  weight: ["500", "600", "700", "800"],
});

const dmSans = DM_Sans({
  variable: "--font-dm-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

// OI Analytics page typography (numbers + labels).
const manrope = Manrope({
  variable: "--font-manrope",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700", "800"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jbmono",
  subsets: ["latin"],
  weight: ["500", "600", "700"],
});

export const metadata = {
  title: "Orbit — Market Dashboard",
  description: "Market Dashboard indices, open interest analytics, strike distribution, and intraday build-up statistics.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" className={`${sora.variable} ${dmSans.variable} ${manrope.variable} ${jetbrainsMono.variable}`} style={{ height: "100%" }} suppressHydrationWarning>
      <head>
        <link rel="stylesheet" href="/style.css" />
        {/* Apply the stored theme class before first paint to prevent a
            light->dark flash for dark-mode users. Runs synchronously. */}
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem("theme");if(t==="dark"){document.documentElement.classList.add("dark")}}catch(e){}})();`,
          }}
        />
      </head>
      <body style={{ minHeight: "100%", display: "flex", flexDirection: "column" }} suppressHydrationWarning>
        <ThemeProvider>
          <AuthInitializer>
            {children}
          </AuthInitializer>
        </ThemeProvider>
      </body>
    </html>
  );
}
