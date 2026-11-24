# macOS / Linux / WSL. On Windows use scripts/*.ps1 instead.
PY := backend/.venv/bin/python
SWARM_DATA := $(CURDIR)/.data/swarmchat

.PHONY: setup dev demo test e2e seed stop

setup:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" && cp -n .env.example .env || true
	cd frontend && npm install
	cd frontend && npx playwright install chromium

# Starts SwarmChat, the backend and the frontend; Ctrl-C stops all three.
dev:
	mkdir -p $(SWARM_DATA)
	trap 'kill 0' INT TERM EXIT; \
	(cd swarmchat && PYTHONPATH=. ../$(PY) -m swarmchat serve --data $(SWARM_DATA) --port 8484) & \
	(cd backend && SWARMCHAT_DATA_DIR=$(SWARM_DATA) .venv/bin/python -m uvicorn app.main:app --reload --port 8000) & \
	(cd frontend && npm run dev) & \
	wait

# Fresh database, everything started, demo seeded.
demo:
	rm -f backend/meenoe.db* && rm -rf $(SWARM_DATA)
	mkdir -p $(SWARM_DATA)
	trap 'kill 0' INT TERM EXIT; \
	(cd swarmchat && PYTHONPATH=. ../$(PY) -m swarmchat serve --data $(SWARM_DATA) --port 8484) & \
	(cd backend && SWARMCHAT_DATA_DIR=$(SWARM_DATA) .venv/bin/python -m uvicorn app.main:app --port 8000) & \
	(cd frontend && npm run dev) & \
	sleep 6 && $(PY) backend/scripts/seed_demo.py && (xdg-open http://localhost:5173 || open http://localhost:5173 || true) ; \
	wait

seed:
	$(PY) backend/scripts/seed_demo.py

test:
	cd backend && .venv/bin/python -m pytest
	cd frontend && npm run typecheck && npm test

e2e:
	cd frontend && npx playwright test
