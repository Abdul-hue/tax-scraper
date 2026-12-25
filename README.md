# Scraper Tool

FastAPI backend (browser scrapers and provider APIs) with a React frontend. CAT calls the backend through nginx on port 3412 (`/api/scrapers/...`).

- Routes and responses: [API_DOCUMENTATION.md](API_DOCUMENTATION.md)
- Performance, concurrency and hardening work, status and open decisions: `SCRAPER_PERFORMANCE_IMPLEMENTATION_GUIDE.md` (the single source of truth for that work)

## Backend (FastAPI, Python 3.12)

Everything runs from `backend/`:

```bash
cd backend
python -m venv venv
venv/Scripts/python.exe -m pip install -r requirements.txt   # Linux: venv/bin/python
venv/Scripts/python.exe -m playwright install chromium
cp .env.example .env          # then fill in the credentials; .env is git-ignored
venv/Scripts/python.exe main.py
```

`python main.py` starts Uvicorn with reload on `http://127.0.0.1:8000`. Every variable the code reads is listed, with its default, in `backend/.env.example`. Secrets live only in `backend/.env`.

## Frontend (React + Vite)

```bash
cd frontend
npm install
npm run dev
```

The dev server runs on `http://localhost:3412` and proxies `/api` and `/static` to the backend on port 8000.

## Tests

From `backend/` only, with explicit paths:

```bash
venv/Scripts/python.exe -m pip install pytest
venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs scrapers tests
```

Never run bare `pytest` from the repository root, `pytest backend`, or `--collect-only` in those forms. `backend/scratch/` and the `test_*.py` files in the repository root are manual scripts that run live scrapes and external calls when imported. The tests themselves use fakes and make no external call.

## Production

One container (`Dockerfile`, `docker-compose.yml`): nginx on 3412 serves the built frontend and proxies `/api/` to Uvicorn (`uvicorn main:app --port 7887 --workers 2`, under supervisord). The container reads `backend/.env` at runtime. The Land Registry Business Gateway certificates are mounted from outside the repository.

Deployment is manual and done by the maintainer: `git pull`, then `sudo docker compose up -d --build` in the deploy folder on the server. Commit, push and deploy are separate approvals.

`deploy.sh` is **obsolete and unsafe**: do not run, copy or restore it. It used a folder layout the server no longer uses, deleted the server's deploy folder before rebuilding, copied the sudo password to the server's `/tmp`, turned off SSH host-key checking and pruned Docker images. It now stops at its first command with exit code 1 and does nothing; the rest of the file is kept only as a record.

## Tech stack

- **Backend:** FastAPI, Uvicorn, Playwright (Chromium), requests, boto3 (S3 evidence uploads)
- **Frontend:** React, Vite, Lucide icons, Axios
