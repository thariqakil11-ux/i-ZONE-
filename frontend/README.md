# DocLens – Frontend

React 19 + TypeScript + Vite document analysis UI.

## Quick Start

```bash
# Install dependencies
npm install

# Set up environment
cp .env.example .env
# Edit VITE_API_BASE_URL if your backend runs on a different port

# Start the dev server
npm run dev
```

App available at: **http://localhost:5173**

## Folder Structure

```
frontend/
├── .env              # Local env vars (NOT committed)
├── .env.example      # Template — copy this to .env
├── index.html        # HTML entry point
├── vite.config.ts    # Vite configuration
├── tsconfig.json     # TypeScript configuration
├── package.json      # Dependencies and scripts
├── public/           # Static assets (favicon, manifest, etc.)
└── src/
    ├── main.tsx          # React entry point
    ├── index.css         # Base/reset styles
    ├── doclens.css       # Full design system (dark/light theme tokens)
    └── DocLensApp.tsx    # Root app — Batch, Compare, History tabs
```

## Scripts

| Command | Description |
|---|---|
| `npm run dev` | Start Vite dev server with HMR |
| `npm run build` | Build production bundle to `dist/` |
| `npm run preview` | Preview production build locally |
| `npm run lint` | TypeScript type-check |

## Tabs

| Tab | Description |
|---|---|
| **Batch Analysis** | Upload a PDF → full pipeline → validated report |
| **Compare PDFs** | Upload two PDFs → view common sections & anomalies |
| **History** | Browse, expand, and delete saved analysis records |
