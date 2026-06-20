# Hosting Lumen (GitHub → DigitalOcean App Platform)

Lumen is a **Chainlit** server. It needs a long-lived process with WebSocket
support, so it ships as a **container** — not a serverless function.

DigitalOcean App Platform hooks straight into your GitHub repo, builds the
bundled `Dockerfile` on their side, and **redeploys on every push**. No Docker
Hub, no local image build.

---

## 1. Push to GitHub (safely)

Secrets are covered: `.gitignore` excludes `.env` and every `*.json`
(`google_credentials.json` included), so they won't be uploaded.

These DO belong in the repo (the app needs them): `Dockerfile`,
`.dockerignore`, `.chainlit/config.toml`, `public/theme.css`,
`public/voice_input.js`, `chainlit.md`, everything under `engine/`, `web.py`,
and `requirements.txt`.

```powershell
git add -A
git commit -m "Containerise Lumen for DigitalOcean"
git push origin main
```

> Sanity check before pushing: `git status` should NOT list `.env` or
> `google_credentials.json`.

---

## 2. Environment variables

Nothing is baked into the image — every secret and setting is entered in the
**DigitalOcean dashboard**. The Google service-account JSON goes in as a single
env var (base64), not a file.

| Variable          | Required?            | Example / notes                     |
|-------------------|----------------------|-------------------------------------|
| `LLM_BACKEND`     | yes                  | `groq` or `openai`                  |
| `GROQ_API_KEY`    | if backend = groq    | `gsk_...`                           |
| `GROQ_CHAT_MODEL` | optional             | `llama-3.3-70b-versatile` (default) |
| `OPENAI_API_KEY`  | if backend = openai  | `sk-...`                            |
| `OPENAI_CHAT_MODEL` | if backend = openai | `gpt-4o`                           |
| `WORKBOOK_URL`    | yes                  | full Google Sheet URL               |
| `WORKBOOK_TAB`    | yes                  | `New Vision`                        |
| `GCP_SA_JSON`     | yes                  | base64 of `google_credentials.json` |

> Local dev is unaffected: keep a `.env` with
> `GCP_SA_FILE=google_credentials.json`. The loader only reaches for
> `GCP_SA_JSON` when it's set (i.e. in production).

### Generate `GCP_SA_JSON` (Windows PowerShell)

From the project folder:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("google_credentials.json")) | Set-Clipboard
```

That copies a one-line base64 string to your clipboard. Paste it as the value of
`GCP_SA_JSON` in DigitalOcean and mark it **Encrypted**.

---

## 3. Create the app

1. **Apps → Create App → GitHub.** Authorise access to your repo.
2. Pick the repository and the **`main`** branch.
3. DigitalOcean detects the `Dockerfile` and sets the source type to
   **Dockerfile** automatically.
4. In component settings, set **HTTP Port = `8080`**. App Platform injects
   `$PORT=8080`; the container reads it.
5. Open **Environment Variables** and add every row above. Mark the API keys and
   `GCP_SA_JSON` as **Encrypted**.
6. Start on the smallest plan (Basic, ~$5–12/mo is plenty).
7. **Create Resources / Deploy.**

You'll get an HTTPS `*.ondigitalocean.app` URL in a few minutes. WebSockets and
SSL work out of the box.

---

## 4. Auto-redeploy

Leave **Autodeploy** on. From here, every push to `main` rebuilds and redeploys.

---

## 5. Custom domain

In **Settings → Domains**, add your domain and follow the DNS steps (CNAME for a
subdomain, A record for the apex). SSL is issued automatically. Once DNS
propagates, share the URL.

---

## Notes

- **Open access:** Chainlit has no login by default — anyone with the URL can
  chat. Lock it down later with Chainlit's password / OAuth auth if needed.
- **CORS** is `["*"]` in `.chainlit/config.toml` — fine for a public app.
- **Data is read-only and cached** for 30 minutes; users type `sync` to pull the
  latest. Nothing is ever written back to the sheet.
- **Groq's free tier** has a tokens-per-minute cap — for real traffic, switch
  `LLM_BACKEND=openai` or move to a paid Groq tier.
- You don't need Docker locally for this flow — DigitalOcean builds the image.
