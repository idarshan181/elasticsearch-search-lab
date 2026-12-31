.PHONY: up down test test-int dev logs data scan hooks

N ?= 200000

up:
	docker compose up -d --build --wait

down:
	docker compose down -v

test:
	! grep -n '5432:' compose.yaml  # host port 5432 stays free
	cd server && uv run --extra test pytest -m "not integration"

# Real Elasticsearch through testcontainers (needs Docker and about 1 GB of free memory).
test-int:
	cd server && uv run --extra test pytest -m integration

# Everything runs in Docker; attached logs.
dev:
	docker compose up --build

logs:
	docker compose logs -f app

# Rewrite the dataset in the running app: make data N=1000000
data:
	docker compose exec app python -m app generate $(N)

scan:
	gitleaks detect --no-banner --redact

hooks:
	git config core.hooksPath .githooks
