# Regulatory Intelligence frontend

The frontend is a React, TypeScript, and Vite application. Its pages are
placeholders for the initial product areas; API calls are not wired into the
screens yet.

## Run locally

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Set `VITE_API_BASE_URL` in `.env.local` to the backend origin before the API
integration milestone. The default is `http://localhost:8000`. Vite exposes
variables prefixed with `VITE_` to browser code, so do not put secrets in this
file.

## Build and lint

```bash
npm run build
npm run lint
```

## Structure

```text
src/
  app/                 Router and TanStack Query client
  components/
    layout/            Responsive application shell and navigation
    ui/                shadcn/ui primitives
  lib/                 API client and shared utilities
  pages/               Route-level placeholder pages
  App.tsx              Router entry component
  index.css            Tailwind and design tokens
  main.tsx             React and query-provider entry point
```

The API client is available from `src/lib/api-client.ts`; pages intentionally
do not call it yet.
