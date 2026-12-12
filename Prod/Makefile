# The application runs one way: Docker (docker-compose.yml). The same commands
# on this computer and on the server; only .env and config/config.toml differ.
#
# make up         start it: http://localhost here (SITE_ADDRESS=:80), https://<SITE_ADDRESS> on the server
# make down       stop it (the data stay)
# make logs       follow its log
# make check      check config/config.toml and all content (the assistant's prompts and filters too)
# make redteam    the assistant's red-team set through the real model (costs cents; docs/ASSISTANT.md)
# make password   print a password hash for config/config.toml
# make runs       write every file in RUNS/ again from the journal (running)
# make backup     one backup now into backups/ (running)
# make test       the unit and API tests, inside the application's image
# make e2e        a real browser through a whole block (a throw-away stack on :18080; node + playwright)
# make load       100 pupils at once (a throw-away stack on :18080)

PY ?= python3

.PHONY: up down logs check redteam password runs backup test e2e load

up:
	mkdir -p RUNS backups
	docker compose up -d --build --wait --force-recreate
	@echo "beží: http://localhost (na serveri https://<SITE_ADDRESS>); dáta po žiakoch: $(CURDIR)/RUNS"

down:
	docker compose down

logs:
	docker compose logs -f app

check:
	docker compose run --rm --no-deps --build app python -m app check-config

redteam:
	docker compose run --rm --no-deps --build app python -m app assistant-check --live $(ARGS)

password:
	docker compose run --rm --no-deps app python -m app hash-password

runs:
	docker compose exec app python -m app rebuild-runs

backup:
	docker compose exec backup python -m app backup --dest /backups

test:
	docker build --target test -t vyskum-ai:test .

e2e:
	tests/e2e/run.sh

load:
	tests/stack.sh up
	$(PY) tests/load/load.py --base http://127.0.0.1:18080 --pupils 100 || (tests/stack.sh down; exit 1)
	tests/stack.sh down
