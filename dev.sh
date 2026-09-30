#!/usr/bin/env bash
# Sobe backend (Postgres/Redis + Django + Celery) e frontend (Next.js). Ctrl+C derruba tudo.
set -euo pipefail
cd "$(dirname "$0")"

[ -f backend/.env ] || { echo "Falta backend/.env (cp backend/.env.example backend/.env)"; exit 1; }
[ -f frontend/.env.local ] || { echo "Falta frontend/.env.local (cp frontend/.env.example frontend/.env.local)"; exit 1; }
[ -d backend/.venv ] || { echo "Falta backend/.venv (veja README.md)"; exit 1; }
[ -d frontend/node_modules ] || (cd frontend && npm install)

trap 'kill 0' EXIT

(cd backend && docker compose up -d --wait && .venv/bin/python manage.py migrate)
(cd backend && exec .venv/bin/python manage.py runserver) &
(cd backend && exec .venv/bin/celery -A config worker -l info) &
(cd frontend && exec npm run dev) &

wait
