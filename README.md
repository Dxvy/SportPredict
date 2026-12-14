# SportPredict

AI-powered sports predictions and lottery tool. Next.js 16 frontend + FastAPI backend, authenticated via Supabase, deployed on Vercel + Railway.

---

## Architecture

```
Gambling/
├── sportpredict/
│   ├── frontend/        ← Next.js 16 app (React 19, Tailwind v4, Recharts)
│   ├── backend/         ← FastAPI + XGBoost prediction engine
│   ├── supabase/
│   │   └── migrations/  ← SQL schema (prediction_history, lottery_grids)
│   └── docs/
│       └── BUILD_APK.md ← Android build guide
└── .github/
    └── workflows/
        └── deploy.yml   ← CI/CD (Vercel + Railway on push to main)
```

---

## Prerequisites

- **Node.js** 18+ and npm
- **Python** 3.12+
- **Git**

---

## Local development

### 1 — Clone

```bash
git clone https://github.com/Dxvy/SportPredict.git
cd Gambling
```

### 2 — Backend

```bash
cd sportpredict/backend
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env   # fill in values (see Environment variables below)
uvicorn main:app --reload --port 8000
```

API is now available at `http://localhost:8000`.  
Interactive docs: `http://localhost:8000/docs`

### 3 — Frontend

```bash
cd sportpredict/frontend
npm install
cp .env.example .env.local   # fill in values
npm run dev
```

App is now available at `http://localhost:3000`.

---

## Installation et mode démo/invité

Pour cloner le projet et le lancer en local sans tout configurer :

1. **Backend** — `cp sportpredict/backend/.env.example sportpredict/backend/.env`, puis renseigner au minimum
   `SUPABASE_URL` (+ `SUPABASE_JWT_SECRET` si le projet Supabase signe encore ses tokens en HS256).
   Sans `FOOTBALL_DATA_KEY`, `API_SPORTS_API_KEY` ou `ODDS_API_KEY`, l'API démarre quand même :
   les listes de matchs ou les cotes correspondantes sont simplement vides.
   Lancer `uvicorn main:app --reload --port 8000`, puis `pytest -q` pour les tests (aucun appel réseau).
2. **Frontend** — `cp sportpredict/frontend/.env.example sportpredict/frontend/.env.local`, renseigner l'URL et
   la clé `anon` Supabase, puis `npm install && npm run dev`.
3. **Mode invité** — sur `/auth`, cliquer « Continuer en invité ». Aucune session n'est créée
   (pas de connexion anonyme) : l'invité voit les matchs et les cotes bookmaker de toutes les ligues via
   `GET /api/public/matches` (limité par IP, `GUEST_RATE_LIMIT`), sans probabilités, prédictions,
   value bets, combinés, sauvegarde ni AI Insight (ces boutons sont visibles mais verrouillés).
4. **Utilisateur connecté** — le frontend envoie `Authorization: Bearer <access_token Supabase>` ;
   tous les routers sauf `/api/public`, `/`, `/health` et `/api/sports/health` exigent ce token (401 sinon, 403 pour une session anonyme).

**Quotas des API gratuites** (gardes-fous intégrés, valeurs par défaut) :

| Source | Quota gratuit | Garde-fou | Cache |
|--------|---------------|-----------|-------|
| football-data.org | 10 req/min | limiteur 9 req/min | fixtures toutes les 10 min |
| api-sports (par sport) | 100 req/jour | `API_SPORTS_DAILY_BUDGET=90` | matchs 3 h, classements 12 h |
| The Odds API | 500 crédits/mois | `ODDS_MONTHLY_BUDGET=450` | 24 h par compétition |

Une fois un budget atteint, l'API sert le dernier cache disponible au lieu d'appeler la source.

**Sports hors football** : NBA, NHL, MLB et NFL viennent de l'API publique ESPN (gratuite, sans clé,
saison en cours), actives par défaut (`ESPN_ENABLED=true`). La saison est lue jour par jour (ESPN refuse
les plages de dates) ; les jours terminés restent en mémoire, donc après le premier remplissage un
rafraîchissement ne relit qu'une vingtaine de jours par ligue. Les autres ligues (Euroleague, LNB, rugby,
volley, handball) dépendent d'api-sports et restent désactivées tant que `MULTISPORT_ENABLED=false`
(valeur par défaut), car le plan gratuit api-sports refuse la saison en cours.
Le frontend lit `GET /api/public/sports` (un sport est disponible dès qu'une de ses ligues est servie) :
changer ces variables sur Railway suffit, sans redéployer le frontend. `python -m scripts.check_api_sports_seasons` (dans `sportpredict/backend`) vérifie
l'accès à la saison en cours, ligue par ligue (1 requête par ligue).
`GET /api/multisport/status` (connecté) affiche la fraîcheur des caches et la consommation.

---

## Environment variables

All variables, with comments, are listed in `sportpredict/backend/.env.example` and
`sportpredict/frontend/.env.example`.

### Frontend (`sportpredict/frontend/.env.local`)

```env
NEXT_PUBLIC_SUPABASE_URL=https://<project-id>.supabase.co
NEXT_PUBLIC_SUPABASE_ANON_KEY=<anon-key>
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
NEXT_PUBLIC_VAPID_PUBLIC_KEY=<vapid-public-key>
```

### Backend (`sportpredict/backend/.env`)

```env
SUPABASE_URL=https://<project-id>.supabase.co
SUPABASE_SERVICE_KEY=<service-role-key>
ANTHROPIC_API_KEY=<anthropic-api-key>
VAPID_PRIVATE_KEY=<vapid-private-key>
VAPID_CLAIMS_EMAIL=mailto:you@example.com
```

`VAPID_PUBLIC_KEY`/`VAPID_PRIVATE_KEY` are a matching key pair used for Web Push
(generate with `npx web-push generate-vapid-keys`). `ANTHROPIC_API_KEY` powers
the AI insight endpoints (`/api/sports/insight`, `/api/lottery/insight`).

---

## Database (Supabase)

1. Create a free project at [supabase.com](https://supabase.com).
2. In the SQL editor, run the migrations in order:

```bash
# Paste contents of sportpredict/supabase/migrations/001_initial_schema.sql
# then sportpredict/supabase/migrations/002_push_subscriptions.sql
```

`001` creates the `prediction_history` and `lottery_grids` tables, and `002` creates the
`push_subscriptions` table — all with Row Level Security enabled.

3. Enable Google OAuth in **Authentication → Providers → Google** (requires a Google Cloud OAuth client ID/secret).

4. Set the redirect URL in **Authentication → URL Configuration**:
   - Local: `http://localhost:3000/auth/callback`
   - Production: `https://<your-app>.vercel.app/auth/callback`

---

## Deployment

### Frontend → Vercel

1. Import the repository in [vercel.com/new](https://vercel.com/new).
2. Set **Root Directory** to `sportpredict/frontend`.
3. Add environment variables:
   - `NEXT_PUBLIC_SUPABASE_URL`
   - `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - `NEXT_PUBLIC_API_BASE_URL` (your Railway backend URL)
   - `NEXT_PUBLIC_VAPID_PUBLIC_KEY`
4. Deploy.

### Backend → Railway

1. Create a new project in [railway.app](https://railway.app).
2. Add a service, connect this GitHub repository, and set **Root Directory** to `sportpredict/backend`.
3. Railway auto-detects `railway.json` and uses Nixpacks to build.
4. Add environment variables:
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_KEY`
   - `ANTHROPIC_API_KEY`
   - `VAPID_PRIVATE_KEY`
   - `VAPID_CLAIMS_EMAIL`
5. Update `sportpredict/backend/main.py` CORS `allow_origins` with your Vercel URL.

### CI/CD (GitHub Actions)

The workflow in `.github/workflows/deploy.yml` deploys automatically on every push to `main`.

Add the following secrets to your GitHub repository (**Settings → Secrets and variables → Actions**):

| Secret | Where to get it |
|--------|----------------|
| `VERCEL_TOKEN` | vercel.com → Account Settings → Tokens |
| `VERCEL_ORG_ID` | `vercel.json` output of `vercel link`, or project settings |
| `VERCEL_PROJECT_ID` | `vercel.json` output of `vercel link`, or project settings |
| `RAILWAY_TOKEN` | railway.app → Account Settings → Tokens |

---

## Android

See [`sportpredict/docs/BUILD_APK.md`](sportpredict/docs/BUILD_APK.md) for the full guide.

Quick start:

```bash
cd sportpredict/frontend
npx cap add android        # one-time setup
npm run build:android      # static export + cap sync
npm run open:android       # open Android Studio
```

`npm run build:android` sets `NEXT_STATIC_EXPORT=1` automatically, which switches Next.js to a fully-static `out/` build compatible with Capacitor. Regular `npm run build` (used by Vercel) uses the full Next.js server.

---

## API reference

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Health check |
| GET | `/api/sports/predict` | Match predictions |
| GET | `/api/sports/matches` | Upcoming matches |
| POST | `/api/sports/insight` | AI commentary for a match prediction |
| POST | `/api/lottery/generate` | Generate lottery grid |
| POST | `/api/lottery/insight` | AI commentary for a lottery grid |
| POST | `/api/notifications/resolve-predictions` | Manually trigger result resolution + push notifications |
| GET | `/health` | Model + background job status (public) |
| GET | `/api/public/matches` | Guest view: fixtures + bookmaker odds, no predictions (public, rate-limited) |
| GET | `/api/multisport/{sport}/predictions` | Rule-based predictions for basketball / baseball / hockey / rugby |
| GET | `/api/combos` | AI combos by risk level |

Every route except `/`, `/health`, `/api/sports/health` and `/api/public/*` requires `Authorization: Bearer <Supabase access token>`.

Full docs available at `/docs` when the backend is running.

---

## Tech stack

| Layer | Technology |
|-------|-----------|
| Frontend framework | Next.js 16 (React 19, App Router) |
| Styling | Tailwind CSS v4 |
| Charts | Recharts v3 |
| Auth | Supabase Auth (Google OAuth + email) |
| Database | Supabase (PostgreSQL + Row Level Security) |
| Backend | FastAPI + uvicorn |
| ML model | XGBoost + scikit-learn |
| AI insights | Anthropic Claude (claude-haiku-4-5) |
| Notifications | Web Push (VAPID) + service worker |
| Mobile | Capacitor 8 (Android) |
| Frontend hosting | Vercel |
| Backend hosting | Railway |
