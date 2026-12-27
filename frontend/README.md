# Regulatory Intelligence frontend

The frontend is a React, TypeScript, and Vite application. The Exception
Management page is connected to the existing FastAPI exception-list endpoint;
Overview and Knowledge Base remain placeholders. Investigation details are
retrieved by ID; there is no investigation-list endpoint.

## Run locally

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

The Vite server uses `http://localhost:5173` to match the checked-in backend
development origin in the repository's root `.env.example`. The backend must
allow that exact origin through `CORS_ALLOWED_ORIGINS`. Set
`VITE_API_BASE_URL` in `frontend/.env.local` to the backend origin; it defaults
to `http://localhost:8000`. Vite exposes `VITE_` variables to browser code, so
do not put secrets in this file.

## Build and lint

```bash
npm run build
npm run lint
npm test
```

## Structure

```text
src/
  app/                 Router and TanStack Query client
  components/
    layout/            Responsive application shell and navigation
    ui/                shadcn/ui primitives
  features/
    exceptions/        Exception API types, request, and query hook
    investigations/    Investigation API types, requests, and query hooks
  lib/                 Shared API client and utilities
  pages/               Route-level pages
  App.tsx              Router entry component
  index.css            Tailwind and design tokens
  main.tsx             React and query-provider entry point
```
