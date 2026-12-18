# Self-hosted web fonts

These are the same four families the app has always used — Sora, DM Sans,
Manrope and JetBrains Mono — in the same weights, now kept in the repo and
loaded with `next/font/local` from `../layout.js`.

They used to come from `next/font/google`, which downloads them from
fonts.gstatic.com **during every build**. That download failed intermittently
on Vercel and broke the deploy with:

    Module not found: Can't resolve '@vercel/turbopack-next/internal/font/google/font'

Half the deploys on 17–18 Dec 2026 failed that way. Serving the files from here
removes the network from the build entirely.

Only the `latin` subset is included, which is what `subsets: ["latin"]` fetched
before. Files came from the `@fontsource/*` npm packages (the same upstream
Google Fonts releases); the packages themselves are not a dependency.

Weights, matching what `layout.js` asked Google for:

| Family         | Weights             |
|----------------|---------------------|
| Sora           | 500, 600, 700, 800  |
| DM Sans        | 400, 500, 600       |
| Manrope        | 400, 500, 600, 700, 800 |
| JetBrains Mono | 500, 600, 700       |

All four are licensed under the SIL Open Font License 1.1.

To change a weight: add the matching `*-latin-<weight>-normal.woff2` here and
list it in the family's `src` array in `layout.js`.
