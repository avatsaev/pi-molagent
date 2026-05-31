# pi-molagent — Website

Static marketing + documentation site for the **pi-molagent** extension.

Visual language matches [molagent.ai](https://molagent.ai): cream paper
background, Inter + JetBrains Mono, orange `#ff4a1c` accent, hairline
borders, subtle noise overlay.

## Stack

- **Tailwind CSS** via CDN (with inline `tailwind.config` for theme tokens)
- **Inter** + **JetBrains Mono** from Google Fonts
- **marked.js** + **DOMPurify** to render the existing `docs/*.md` files on
  the docs page (no build step required)
- A small handwritten `assets/style.css` for things Tailwind can't express
  cleanly (paper noise, prose styles, sidebar)

## Files

```
site/
├── index.html           Landing page
├── docs.html            Documentation page (sidebar + content + on-page TOC)
├── assets/style.css     Shared paper/prose styling
├── docs/                Mirrored INSTALL / CONFIG / STEERING / MIGRATION / QUANTUM markdown
├── sync-docs.sh         Re-sync canonical docs/*.md → site/docs/ (cp + post-process)
├── Dockerfile           nginx-alpine static-serve image
├── nginx.conf           gzip, cache headers, security headers
├── docker-compose.yml   one-command local / prod run
├── .dockerignore
└── README.md
```

## Docker (recommended)

Production-style: nginx-alpine, gzip on, sensible cache headers, healthcheck.

```bash
cd site
docker compose up -d --build
# → open http://localhost:8080

# stop
docker compose down
```

Change the host port via env:

```bash
PORT=9000 docker compose up -d --build
```

Or without compose:

```bash
docker build -t pi-molagent-site .
docker run --rm -p 8080:80 pi-molagent-site
```

The image is fully self-contained (~25 MB) and stateless — deploy to any
container host (Fly.io, Cloud Run, ECS, Kubernetes, plain Docker host).

## Local preview (no Docker)

The docs page fetches `docs/*.md` at runtime, so it must be served over HTTP
(not `file://`):

```bash
python3 -m http.server -d site 8080
# or
npx serve site
```

Then open <http://localhost:8080>.

## Deployment

Fully self-contained. Drop the `site/` directory on any static host: GitHub
Pages, Netlify, Vercel, Cloudflare Pages, S3, nginx. The four canonical
docs (`INSTALL.md`, `CONFIG.md`, `STEERING.md`, `MIGRATION.md`) are mirrored
into `site/docs/`.

### Re-syncing docs

When the upstream markdown changes, run the sync script:

```bash
./site/sync-docs.sh        # from repo root
# or
cd site && ./sync-docs.sh  # from inside site/
```

The script `cp`s the canonical docs (`INSTALL`, `CONFIG`, `STEERING`,
`MIGRATION`, `QUANTUM`) and post-processes `QUANTUM.md` to rewrite
`../steering/...` references to GitHub blob URLs and the `CONFIG.md`
sibling-link to the SPA's `#config` anchor. Idempotent and safe to re-run.
Use it as a pre-deploy step in CI.

## Responsive

- Mobile: single-column landing; docs sidebar collapsed behind a "☰ Menu" button.
- Tablet (≥ 768px): two-column docs (sidebar + content).
- Desktop (≥ 1280px): three-column docs (sidebar + content + on-page TOC).
- All landing-page grids reflow to 1 / 2 / 3 / 4 columns as width allows.
