.PHONY: setup web web-test migrate run test lint format verify-bedrock verify-mcp smoke sam-build sam-deploy

setup:
	python -m venv .venv
	. .venv/bin/activate && python -m pip install --upgrade pip && pip install -r requirements-dev.txt

web:
	npm --prefix web ci && npm --prefix web run build

web-test:
	npm --prefix web test

migrate:
	python scripts/migrate.py

run:
	uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

test:
	pytest --cov=app --cov-report=term-missing

lint:
	ruff check .

format:
	ruff format .

verify-bedrock:
	python scripts/verify_bedrock.py

verify-mcp:
	python scripts/verify_mcp.py

smoke:
	python scripts/smoke_test.py

# SAM copies the whole folder, so the downloaded web packages are removed after the page is built.
sam-build: web
	rm -rf web/node_modules
	sam build --use-container

sam-deploy:
	sam deploy --guided
