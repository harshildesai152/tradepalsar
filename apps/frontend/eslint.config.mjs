import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";

const eslintConfig = defineConfig([
  ...nextVitals,
  {
    rules: {
      // Next 16 bundles react-hooks v6, whose set-state-in-effect rule flags
      // synchronous setState in client-only mount effects (reading cookies,
      // localStorage, URL params, or seeding a live clock). Those are intentional
      // and SSR-safe here; lazy-initializing that state would reintroduce hydration
      // mismatches. Keep it a warning so genuinely new cascading-render cases still surface.
      "react-hooks/set-state-in-effect": "warn",
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
