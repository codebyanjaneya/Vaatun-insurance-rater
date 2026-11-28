# Frontend (Next.js)

Browser frontend of Vaatun Rater: sign-in, policy upload, processing status, analysis workspace,
clarification, retry/reprocess and history. Setup, environment variables and the full stack are described in the
repository [README](../README.md).

```bash
npm ci
cp .env.example .env.local      # browser-safe values only
npm run dev                     # http://localhost:3000
npm test && npx tsc --noEmit && npm run lint && npm run build
```
