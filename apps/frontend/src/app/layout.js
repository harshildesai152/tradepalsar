import localFont from "next/font/local";
import { ThemeProvider } from "@/components/ThemeProvider";
import { AuthInitializer } from "@/components/AuthInitializer";
import "./globals.css";

/* The same four families and weights as before, now served from ./fonts instead of
   next/font/google. Google's loader fetches the files from fonts.gstatic.com on every
   build, and that fetch kept failing on Vercel ("Can't resolve
   @vercel/turbopack-next/internal/font/google/font"), which failed the deploy. The
   files are latin-subset woff2, same as subsets: ["latin"] fetched. See ./fonts/README.md.
   display: "swap" and the CSS variable names match what next/font/google produced.
   Every path is spelled out because next/font reads these options with a static analyser. */

const sora = localFont({
  variable: "--font-sora",
  display: "swap",
  src: [
    { path: "./fonts/sora-latin-500-normal.woff2", weight: "500", style: "normal" },
    { path: "./fonts/sora-latin-600-normal.woff2", weight: "600", style: "normal" },
    { path: "./fonts/sora-latin-700-normal.woff2", weight: "700", style: "normal" },
    { path: "./fonts/sora-latin-800-normal.woff2", weight: "800", style: "normal" },
  ],
});

const dmSans = localFont({
  variable: "--font-dm-sans",
  display: "swap",
  src: [
    { path: "./fonts/dm-sans-latin-400-normal.woff2", weight: "400", style: "normal" },
    { path: "./fonts/dm-sans-latin-500-normal.woff2", weight: "500", style: "normal" },
    { path: "./fonts/dm-sans-latin-600-normal.woff2", weight: "600", style: "normal" },
  ],
});

// OI Analytics page typography (numbers + labels).
const manrope = localFont({
  variable: "--font-manrope",
  display: "swap",
  src: [
    { path: "./fonts/manrope-latin-400-normal.woff2", weight: "400", style: "normal" },
    { path: "./fonts/manrope-latin-500-normal.woff2", weight: "500", style: "normal" },
    { path: "./fonts/manrope-latin-600-normal.woff2", weight: "600", style: "normal" },
    { path: "./fonts/manrope-latin-700-normal.woff2", weight: "700", style: "normal" },
    { path: "./fonts/manrope-latin-800-normal.woff2", weight: "800", style: "normal" },
  ],
});

const jetbrainsMono = localFont({
  variable: "--font-jbmono",
  display: "swap",
  src: [
    { path: "./fonts/jetbrains-mono-latin-500-normal.woff2", weight: "500", style: "normal" },
    { path: "./fonts/jetbrains-mono-latin-600-normal.woff2", weight: "600", style: "normal" },
    { path: "./fonts/jetbrains-mono-latin-700-normal.woff2", weight: "700", style: "normal" },
  ],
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
