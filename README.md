# Scholarship Application Review Assistant

A workflow tool for a foundation to review scholarship applications within a fixed budget.
Flow: submit, validate, mask identity fields, assign independent reviewers, compare scores, committee allocates, publish a minimal result.
Deterministic code makes every decision (eligibility, assignment, allocation); AI output is advisory and never changes state.
The backend (API, workers, database) is hosted separately from the frontend (static files), so either can be moved on its own.

**This is a proposed blueprint implementation, not a validated product.** It makes no claim of accuracy, fairness, production readiness or legal validity of signatures (signatures only show a stored record was not altered). See [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

```mermaid
flowchart LR
  B[Browser] -->|static pages| F[Frontend: any static host, e.g. GitHub Pages]
  B -->|HTTPS, JSON /api/v1| C[Caddy: HTTPS + certificate]
  subgraph Backend host: docker compose
    C --> A[api]
    A --> D[(PostgreSQL)]
    A --> R[(Redis)]
    R --> W1[worker-parse: no internet]
    R --> W2[worker-ai]
    BT[beat: outbox dispatcher] --> R
    W1 --> D
    W2 --> D
    BK[backup: nightly] --> D
  end
  W2 -->|redacted text only| G[Gemini / OpenRouter]
```

## 1. Host the backend

You need: a machine with **Docker** (on Windows, Docker Desktop) and **Git**, 2 vCPU / 4 GB RAM or more, and the ability to open ports **80 and 443** to the internet.

1. **Get a free hostname.** For example on [DuckDNS](https://www.duckdns.org): sign in, create a subdomain (say `myapi`), and set its IP to this machine's **public IPv4 address**. If the machine's IP changes, update it there. Your `API_DOMAIN` is then `myapi.duckdns.org`.
2. **Open ports 80 and 443** in the machine's firewall and in the cloud provider's security group (if any). Port 80 is needed to obtain the certificate.
3. **Get the code:** `git clone https://github.com/brit666/scholarship-review-assistant.git`, then `cd scholarship-review-assistant`.
4. **Create your `.env`.** Copy `.env.example` to `.env` (`cp .env.example .env`, or `copy .env.example .env` on Windows) and fill in the REQUIRED lines. This is the only file you edit. The full file is:

```
# ===== REQUIRED: paste these =====
GEMINI_API_KEY=            # from Google AI Studio (not needed if AI_PROVIDER=openrouter)
API_DOMAIN=                # hostname pointing at this machine, e.g. myapi.duckdns.org (the HTTPS certificate is issued automatically)
FRONTEND_ORIGINS=          # where the frontend is hosted, e.g. https://yourname.github.io (no path, no trailing slash). Comma-separate several
ADMIN_EMAIL=               # creates the first admin account on first start
ADMIN_PASSWORD=            # at least 12 characters; used once to create that admin

# ===== OPTIONAL =====
AI_PROVIDER=gemini         # gemini | openrouter | ollama
GEMINI_MODEL=              # blank = default set in code
OPENROUTER_API_KEY=        # required only if AI_PROVIDER=openrouter
OPENROUTER_MODEL=          # required only if AI_PROVIDER=openrouter

# ===== ADVANCED (leave as is unless you know why) =====
# OCR_ENABLED=true
# AI_CONFIDENCE_THRESHOLD=0.70
# AI_TIMEOUT_SECONDS=30
# AI_MAX_INPUT_CHARS=12000
# AI_MAX_OUTPUT_TOKENS=800
# AI_DAILY_REQUEST_BUDGET=200
# TOKEN_TTL_MINUTES=60
# MAX_UPLOAD_BYTES=5242880
# MAX_PDF_PAGES=20
# MAX_IMAGE_PIXELS=25000000
# ALLOWED_HOSTS=*

# ===== DEVELOPER ONLY (used by docker-compose.dev.yml) =====
# OLLAMA_URL=http://host.docker.internal:11434
# OLLAMA_MODEL=qwen2.5:3b
# HOST_API_PORT=8000
# HOST_FRONTEND_PORT=8080
# HOST_DB_PORT=5432
# HOST_REDIS_PORT=6379
```

5. **Start it:**

```
docker compose up -d --build
```

   Shortcut that also checks Docker, `.env` and ports first, waits until the API is healthy, and prints the exact `API_BASE_URL` line for the frontend: `./start.sh` (Linux/Mac) or `start.bat` (Windows, plain cmd).

6. **Verify:** open `https://<API_DOMAIN>/healthz`. It should show `{"status":"ok"}`. The first start can take a few minutes (image build, certificate).

The first start creates the encryption and signing keys, runs the database migrations, and creates one default organisation and the first admin from `ADMIN_EMAIL`/`ADMIN_PASSWORD`. It creates **no sample data**. Later edits to those two variables do not change an existing admin. Everything survives reboots (`restart: unless-stopped`, named volumes).

## 2. Connect the frontend

The frontend is the static folder `frontend/`. It knows the backend only through one line in `frontend/config.js`:

```js
window.APP_CONFIG = { API_BASE_URL: "https://myapi.duckdns.org" };
```

1. Edit `API_BASE_URL` to `https://<API_DOMAIN>`, commit and push to `main`.
2. In the GitHub repository: Settings, Pages, Source = **GitHub Actions**. The workflow `.github/workflows/pages.yml` publishes `frontend/` (free HTTPS). Any other static host also works: upload the folder.
3. In the backend `.env`, set `FRONTEND_ORIGINS` to the frontend's origin, for example `https://yourname.github.io` (no path, no trailing slash), then run `docker compose up -d` again so the API picks it up.

The backend must be HTTPS when the frontend is HTTPS (browsers block mixed content).

## 3. Moving the backend to a new host

Use this when the backend must be re-hosted by someone else. The frontend stays where it is.

1. Do steps 1 to 3 of "Host the backend" on the new machine (new hostname, ports open, clone).
2. Create `.env` with the **new** `API_DOMAIN` and the **same** `FRONTEND_ORIGINS`, plus your own provider key and admin login.
3. Run `docker compose up -d --build`.
4. Edit `API_BASE_URL` in `frontend/config.js` to the new address and push. The Pages workflow republishes it.

A fresh install starts **empty**. To keep the data, restore a backup (section 6) on the new host before using it; the archive includes the keys the old data needs.

## 4. Configuration

All settings live in `.env`. Required ones are checked at start-up; a missing one stops the start with a message naming it.

| Variable | Required | Example | Where to get it |
|---|---|---|---|
| `GEMINI_API_KEY` | yes (unless `AI_PROVIDER=openrouter`) | `AIza...` | Google AI Studio, "Get API key" |
| `API_DOMAIN` | yes | `myapi.duckdns.org` | Your DNS / DuckDNS subdomain pointing at this machine |
| `FRONTEND_ORIGINS` | yes | `https://yourname.github.io` | Where the frontend is hosted; exact origin, no path; comma-separate several |
| `ADMIN_EMAIL` | first start | `admin@example.org` | You choose; creates the first admin once |
| `ADMIN_PASSWORD` | first start | 12+ characters | You choose; used once |
| `AI_PROVIDER` | no | `gemini` | `gemini` (default), `openrouter`, or `ollama` (local development) |
| `GEMINI_MODEL` | no | blank | Blank uses the default set in code; check Google AI Studio for current models |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | only with `AI_PROVIDER=openrouter` | | openrouter.ai |
| Advanced (commented out) | no | | Defaults live in `app/config.py`; change only if you know why |
| Developer only | no | | Used by `docker-compose.dev.yml` only |

Database passwords, encryption keys and signing keys are not set by you: the keys are generated on first start and kept in a Docker volume (see the security notes about database access).

## 5. Troubleshooting

- **"Docker is not running"**: start Docker (Docker Desktop on Windows/Mac) and retry.
- **Port 80 or 443 in use**: another program (a web server, IIS, another Docker stack) holds it. Stop it, then retry. To see what holds it: `ss -ltnp | grep -E ':80 |:443 '` (Linux) or `netstat -ano | findstr :443` (Windows).
- **Start-up stops with a list of values to fix**: that is the preflight. Fix the named lines in `.env` and run the command again. The same message is in `docker compose logs init`.
- **Certificate not issued / browser warns**: check that the hostname points at this machine's public IP and that ports 80 and 443 are reachable from outside (firewall and cloud security group), then read `docker compose logs caddy`. Let's Encrypt limits repeated failed attempts, so fix DNS and ports before retrying. Certificates are kept in a volume, so restarts do not request new ones.
- **Browser shows a CORS error**: `FRONTEND_ORIGINS` must contain the frontend's exact origin (scheme and host, no path, no trailing slash). Edit `.env`, then `docker compose up -d`.
- **AI key rejected / documents go to manual entry**: check `GEMINI_API_KEY` (or the OpenRouter pair) and the model name (`GEMINI_MODEL`). The application keeps working: a document the AI cannot read falls back to manual entry and the job shows the reason.
- **Read logs:** `docker compose logs -f api` (also `caddy`, `init`, `worker-parse`, `worker-ai`, `beat`, `db`).
- **Restart:** `docker compose restart api`, or `docker compose up -d` to apply `.env` changes.
- **Stop:** `docker compose down` (data stays in volumes). Do **not** add `-v`: that deletes all data and keys.

## 6. Backups and restore

A `backup` service writes an archive every night to the `backups` volume and keeps 7 days. Make one on demand and copy it off the machine:

```
sh deploy/backup.sh          # writes ./var/backups/backup-<time>.tar.gz
```

**The archive contains the encryption and signing keys together with the data. Whoever has it can read everything. Store it securely and privately.** Without the keys the data cannot be read, so keep them with the data.

Restore into a fresh install (the restore replaces whatever the install holds):

```
sh deploy/restore.sh var/backups/backup-<time>.tar.gz
```

It restores the database, uploaded files and keys, starts the stack, and re-runs the integrity checks (row-level security still on, budgets within limits, every stored signature verifies), reporting any that fail. On Windows run these in Git Bash or WSL. Rollback and key-rotation notes: [docs/RUNBOOK.md](docs/RUNBOOK.md).

## 7. Security notes

> **Warning: use a paid API tier for sensitive data.** Free tiers of AI providers may use submitted content for their own purposes. Text sent to the provider is redacted first, but the redaction is pattern-based and best effort.

- Only Caddy is reachable from the internet (ports 80 and 443). The database and Redis are not published.
- The parsing worker has no internet access and a read-only filesystem.
- The database accepts connections from other containers without a password (decision D-026 in [docs/DECISIONS.md](docs/DECISIONS.md)). Do not expose the Docker network and do not run other untrusted containers on the same Docker engine.
- Signatures show that a stored record was not altered. They carry no legal validity.
- Threat model: [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## 8. Limitations

An honest list of what is not validated or finished, including the placeholder committee rules and the absence of any fairness or accuracy evidence: [docs/LIMITATIONS.md](docs/LIMITATIONS.md). Build rules: [CLAUDE.md](CLAUDE.md). Decisions: [docs/DECISIONS.md](docs/DECISIONS.md).

## 9. Sample data (optional)

The app starts empty. To click through the whole workflow right away, load invented sample data. This is optional, never runs automatically, and is safe to run twice (anything that already exists is skipped).

Start the stack first (the workers must be running), then run:

```
docker compose run --rm api python scripts/seed_sample.py --base-url http://api:8000
```

It reads `ADMIN_EMAIL` and `ADMIN_PASSWORD` from `.env`. If you already removed `ADMIN_PASSWORD` from `.env`, add `--admin-password 'your-admin-password'`. On the dev stack you can also run it from your own machine: `python scripts/seed_sample.py --base-url http://localhost:8000 --admin-email you@example.org --admin-password '...'`.

What it creates, all invented:

- 1 committee user, 5 reviewers and 10 applicants.
- 1 scholarship, "Sample Merit Scholarship", with a budget of 100000, sample eligibility rules (GPA at least 3.5, family income at most 600000, transcript required) and a three-criterion scoring rubric. The rule version is `SAMPLE-NOT-APPROVED-v1`.
- 8 applications: 5 eligible and 3 ineligible (low GPA, high income, missing transcript).
- 1 declared reviewer conflict (reviewer1 and applicant03), which the reviewer assignment respects.
- Reviewer assignments and signed scores for the eligible applications, one of them with a wide disagreement on purpose.
- The five eligible applicants request 25000 each, which is more than the budget, so the budget limit is visible when you create an award plan.

Sample logins (every sample user has the same password, `Sample-Passw0rd!`; pass `--password` to choose another):

| Role | Email |
|---|---|
| Committee | `committee@sample.test` |
| Reviewers | `reviewer1@sample.test` to `reviewer5@sample.test` |
| Applicants | `applicant01@sample.test` to `applicant10@sample.test` |

The default password is public in this repository, so use `--password` on any install that is reachable from the internet.

Add `--documents` to also create two more applications (applicant09 and applicant10) with uploaded sample files. They stay in "submitted" so you can watch the AI extraction (needs your provider key), confirm the extracted values, and then run the eligibility check as committee.

The script stops before the award plan so you can do the committee steps yourself: log in as `committee@sample.test`, create a score snapshot, generate an award plan, approve it, and publish the result.

## Developing

```
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build   # hot reload, API :8000, frontend :8080, no HTTPS
docker compose run --rm api pytest -q
docker compose run --rm api sh -c "ruff check . && mypy app/domain"
```

Without Docker: `pip install -e ".[dev]"`, a PostgreSQL 16 reachable as `TEST_OWNER_URL`, then `pytest -q`. The backup/restore tests also need `pg_dump` and `pg_restore` of the same major version as the server, and skip otherwise.
Dependencies are pinned in `requirements.lock`; regenerate it from a known-good image with `docker run --rm --entrypoint pip <image> freeze`.
