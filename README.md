# GENERA

**Open the app:** [GENERA live preview](https://insider-million-pierre-guild.trycloudflare.com)  
This is a temporary preview link. It works only while the app and tunnel are running, and may change.

One small act of kindness can make a big difference in someone's life.

GENERA connects community members who need help with essential bills to donors who can sponsor them. The current payment flow is explicitly a sandbox; it does not collect or move real money.

## Requirements

- Python 3.11 or newer
- Node.js 20 or newer with npm
- PostgreSQL for shared or production deployments (SQLite is used locally by default)

## Setup

1. Copy `.env.example` to `.env` and set a unique `SECRET_KEY`. For PostgreSQL, set `DATABASE_URL` to a SQLAlchemy URL such as `postgresql+pg8000://user:password@localhost:5432/genera`.
2. Create and activate a Python virtual environment, then install API dependencies:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. Build the React frontend and start FastAPI:

   ```powershell
   npm install
   npm run build
   .\.venv\Scripts\Activate.ps1
   uvicorn app:app --reload
   ```

   Open `http://127.0.0.1:8000`. The frontend and API now run from the same server.
   FastAPI's interactive API documentation is at `http://127.0.0.1:8000/docs`.

The frontend uses the Vite `/api` proxy by default. Set `VITE_API_URL` to the API origin when hosting frontend and backend separately, and list that frontend origin in `FRONTEND_ORIGINS` (comma-separated). `API_PROXY_TARGET` changes the development proxy destination.

## Project structure

- `frontend/` contains the React application and Vite entry point.
- `backend/` contains FastAPI routes and application configuration.
- `database/` contains SQLAlchemy models, engine/session setup, and the existing SQLite compatibility migration.
- `app.py` is the root Uvicorn entry point and forwards to `backend.app`.
- `genera.db` remains in the project root; run the backend from the project root to preserve its relative SQLite path.

## Push to GitHub

The root `.gitignore` excludes local secrets (`.env`), virtual environments, installed packages, generated frontend output, the local database, and uploaded bill files. After creating an empty repository on GitHub, run these commands from the project root, replacing the URL with your repository URL:

```powershell
git init
git add .
git commit -m "Organize GENERA application layers"
git branch -M main
git remote add origin https://github.com/<username>/<repository>.git
git push -u origin main
```

If this folder is already connected to a GitHub repository, keep its existing Git history and remote instead of running `git init`.

## Optional services

- Set `GROQ_API_KEY` to enable AI review of text-based PDFs and supported bill images (up to 4 MB for image review). Without it, basic bill-text checks run locally and image submissions are flagged for human review. AI scoring is advisory; every bill remains pending until an administrator approves it.
- Set `HINDSIGHT_BASE_URL` and, when required by your server, `HINDSIGHT_API_KEY` to enable Hindsight retain/recall calls. GENERA creates its preference bank on first use. Donor category preferences are also persisted in the application database so recommendations still work without Hindsight.
- `MAX_UPLOAD_MB` limits upload size; the default is 10 MB.

## Authentication, Razorpay and MongoDB configuration

Configure secure secrets in `.env`; never commit real credentials.

- `SECRET_KEY`: generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and keep it at least 32 characters.
- `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`: use keys from the Razorpay test dashboard only. Keep `RAZORPAY_TEST_MODE=true`.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`: required to deliver email verification and password-reset OTP codes.
- Configure `RAZORPAY_WEBHOOK_SECRET` and point the Razorpay test dashboard webhook to `https://your-host/api/payments/webhook`.
- `MONGODB_URI` and `MONGODB_DATABASE` enable an optional MongoDB connectivity check at `/api/health`. This release preserves the existing SQLAlchemy application database; migrating users, bills and payments to MongoDB requires a separate migration.

## Roles and operational notes

- Public registration supports donor and uploader accounts. Create an administrator by setting a registered user's `role` to `admin` in the database (for PostgreSQL: `UPDATE users SET role = 'admin' WHERE email = 'admin@example.com';`); public registration cannot grant admin access.
- Sandbox sponsorship creates an internal payment record and notification only. Connect a PCI-compliant payment provider before handling real payments.
- Uploads are stored in the local `uploads/` folder. Use private object storage and database migrations for a production deployment. `create_all` is intended for this starter app, not ongoing schema migrations.
- Passwords use scrypt and API sessions use signed, 12-hour bearer tokens. Use HTTPS, rotate `SECRET_KEY`, add rate limiting and account recovery, and review privacy/retention requirements before public launch.

## VS Code extensions

Workspace recommendations are in `.vscode/extensions.json`: Python, Pylance, ES7+ React/Redux/React-Native snippets, Tailwind CSS IntelliSense, and Prettier.
