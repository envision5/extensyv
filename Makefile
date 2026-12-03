# macOS / Linux / WSL. On Windows use scripts/*.ps1 instead.
PY := backend/.venv/bin/python
SWARM_DATA := $(CURDIR)/.data/swarmchat

.PHONY: setup dev demo test test-pg e2e seed stop prod-up

setup:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" && cp -n .env.example .env || true
	cd frontend && npm install
	cd frontend && npx playwright install chromium

# Starts SwarmChat, the backend and the frontend; Ctrl-C stops all three.
dev:
	mkdir -p $(SWARM_DATA)
	trap 'kill 0' INT TERM EXIT; \
	(cd swarmchat && PYTHONPATH=. ../$(PY) -m swarmchat serve --data $(SWARM_DATA) --port 8484) & \
	(cd backend && .venv/bin/python -m app.cli seed-demo --people-only && DEV_LOGIN_ENABLED=true SWARMCHAT_DATA_DIR=$(SWARM_DATA) .venv/bin/python -m uvicorn app.main:app --reload --port 8000) & \
	(cd frontend && npm run dev) & \
	wait

# Fresh database, everything started, demo seeded.
demo:
	rm -f backend/extensyv.db* && rm -rf $(SWARM_DATA)
	mkdir -p $(SWARM_DATA)
	trap 'kill 0' INT TERM EXIT; \
	(cd swarmchat && PYTHONPATH=. ../$(PY) -m swarmchat serve --data $(SWARM_DATA) --port 8484) & \
	(cd backend && .venv/bin/python -m app.cli seed-demo && DEV_LOGIN_ENABLED=true SWARMCHAT_DATA_DIR=$(SWARM_DATA) .venv/bin/python -m uvicorn app.main:app --port 8000) & \
	(cd frontend && npm run dev) & \
	sleep 6 && (xdg-open http://localhost:5173/login || open http://localhost:5173/login || true) ; \
	wait

seed:
	cd backend && .venv/bin/python -m app.cli seed-demo

test:
	cd backend && .venv/bin/python -m pytest
	cd frontend && npm run typecheck && npm test

e2e:
	cd frontend && npx playwright test
# Backend tests against throwaway PostgreSQL and Redis containers.
test-pg:
	docker run -d --rm --name extensyv-test-pg -e POSTGRES_PASSWORD=test -e POSTGRES_DB=extensyv -p 55432:5432 postgres:17-alpine
	docker run -d --rm --name extensyv-test-redis -p 56379:6379 redis:7-alpine
	sleep 4; cd backend && EXTENSYV_TEST_DB_URL=postgresql://postgres:test@localhost:55432/extensyv EXTENSYV_TEST_REDIS_URL=redis://localhost:56379/0 .venv/bin/python -m pytest; status=$$?; docker rm -f extensyv-test-pg extensyv-test-redis; exit $$status
prod-up:
	docker compose -f docker-compose.prod.yml --env-file deploy/.env up -d --build
