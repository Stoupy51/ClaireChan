
# PWA checks

The `tsconfig.json` and `tsconfig.sw.json` here make `tsc` check the modules and the service worker of `src/clairechan/hub/static/` under `// @ts-check`, and `sw.d.ts` declares what the hub writes before the worker, `closewatcher.d.ts` what TypeScript does not type yet, and `protocol.d.ts` the messages the page exchanges with the hub, written from their Structs by `tests/test_protocol_schema.py`. Node is for CI only, never for the app.

