
# PWA checks

The `tsconfig.json` and `tsconfig.sw.json` here make `tsc` check the modules and the service worker of `src/clairechan/hub/static/` under `// @ts-check`, and `sw.d.ts` declares what the hub writes before the worker. Node is for CI only, never for the app.

