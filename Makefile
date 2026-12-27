.PHONY: setup migrate run test lint format verify-bedrock verify-mcp smoke package-check sam-build sam-deploy

setup:
	python -m venv .venv
	. .venv/bin/activate && python -m pip install --upgrade pip && pip install -r requirements-dev.txt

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

package-check:
	python scripts/package_check.py

sam-build:
	sam build --use-container

sam-deploy:
	sam deploy --guided
