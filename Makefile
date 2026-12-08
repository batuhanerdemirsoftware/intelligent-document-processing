.PHONY: up down demo test e2e lint audit secrets eval media clean

up:            ## start the review app, worker, mock accounting system and PostgreSQL
	docker compose up -d --build --wait

down:
	docker compose down

demo:          ## upload the 14 synthetic demo documents through the API
	docker compose run --rm cli seed

test:          ## unit + integration tests against a real PostgreSQL (separate *_test databases)
	docker compose --profile test run --rm --build tests pytest --cov

e2e:           ## end-to-end against the running stack, with fault injection and short retries
	ACCOUNTING_FAULT_INJECTION=true RETRY_BASE_SECONDS=2 docker compose up -d --build --wait
	docker compose --profile test run --rm --build e2e

lint:          ## ruff + mypy --strict
	docker compose --profile test build tests
	docker run --rm --entrypoint sh -v "$(PWD):/app" -w /app idp:dev -c \
	  "ruff format --check . && ruff check . && mypy"

eval:          ## regenerate the 58-document corpus and the field-level eval (eval/report.*)
	docker compose --profile test run --rm --no-deps --user "$(shell id -u)" -v "$(PWD)/eval:/app/eval" tests \
	  sh -c "idp generate /tmp/corpus && idp eval /tmp/corpus --out eval --llm mock"

audit:         ## known-vulnerability scan of the locked runtime dependencies
	docker compose --profile test build tests
	docker run --rm --entrypoint sh -v "$(PWD):/app" -w /app idp:dev -c \
	  "uv export --no-dev --no-emit-project --format requirements-txt > /tmp/r.txt && pip-audit --strict --require-hashes --disable-pip -r /tmp/r.txt"

secrets:       ## gitleaks over the whole git history
	docker run --rm -v "$(PWD):/repo" zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f git /repo --redact --verbose

media:         ## re-capture the screenshots, the demo GIF and the cover (fresh demo data)
	./scripts/capture_media.sh

clean:         ## remove containers AND volumes (deletes documents, exports and the ledger)
	docker compose --profile test --profile tools --profile media down -v
