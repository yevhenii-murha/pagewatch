# Pagewatch

[![CI](https://github.com/yevhenii-murha/pagewatch/actions/workflows/ci.yml/badge.svg)](https://github.com/yevhenii-murha/pagewatch/actions/workflows/ci.yml)

Pagewatch monitors web pages for changes. You give it a URL and, if you want, a CSS
selector for the part of the page you care about. A background worker fetches the page on
a schedule, compares its text with the previous version, stores the difference with a
short summary, and can send you a Telegram message. It is meant for pages that offer no
feed or notifications of their own, such as a price, a schedule or a document. There is a
web interface and a JSON API.

> **Status:** the project is not ready for public deployment yet. Run it on your own
> machine only. See [Security and limitations](#security-and-limitations).

## Screenshots

The list of monitors, with their status, last check and interval:

![List of monitors](docs/screenshots/monitors.png)

The change history of one monitor:

![Change history of a monitor](docs/screenshots/history.png)

What changed between two versions of the page:

![Removed and added lines of a change](docs/screenshots/diff.png)

## Features

- **Monitors:** up to 20 per user, each checked every 5 minutes to 7 days. A monitor can be
  edited, paused, resumed and deleted.
- **CSS selector:** watch one part of a page instead of all its text. A "check selector"
  button shows what the selector finds before you save the monitor.
- **Ignore patterns:** regular expressions for lines that should not count as a change,
  such as a clock or a view counter.
- **Change history:** every change is stored with a line-by-line diff.
- **Summaries:** a one-line description of each change, including the percentage when a
  single number changed. They are produced by simple rules, not by a language model.
- **Telegram notifications:** link a chat with a one-time code. Failed deliveries are
  retried with increasing pauses.
- **Failure reasons:** a failed check records why it failed (for example `dns_failed`,
  `access_denied` or `selector_not_found`). After 5 failures in a row the monitor stops
  until you resume it.
- **Two languages:** web pages, summaries and Telegram messages in English and Ukrainian.
- **JSON API:** JWT authentication, machine-readable error codes, and interactive
  documentation at `/docs`.

## Architecture

Three long-running processes share one PostgreSQL database and do not call each other:

| Process | Command | What it does |
| --- | --- | --- |
| api | `uvicorn app.main:app` | Web pages and the JSON API |
| worker | `python -m app.worker` | Checks pages, stores changes, sends notifications |
| bot | `python -m app.bot` | Receives `/start <code>` and links a Telegram chat to a user |

The bot is needed only to link chats. The worker sends the notifications itself.

```mermaid
flowchart LR
    user([User])
    sites[Monitored sites]
    tg[Telegram Bot API]
    db[(PostgreSQL)]

    user -->|web pages, JSON API| api
    api <--> db
    worker <--> db
    bot <--> db
    api -->|selector check| sites
    worker -->|scheduled checks| sites
    worker -->|notifications| tg
    bot -->|long polling, replies| tg
```

The code is split into layers, and requests go through them from top to bottom:

```
app/api/v1, app/web    JSON API routers and HTML pages (Jinja2, HTMX)
app/services           business rules: checks, diffs, summaries, notifications
app/repositories       database queries, including ownership checks
app/models             SQLAlchemy models
```

`app/worker` and `app/bot` are the entry points of the other two processes and use the
same services. `app/core` holds configuration, security, URL validation, rate limiting,
logging and translations. Some services, such as notifications and Telegram linking, query
the database directly instead of through a repository.

A check goes through these steps:

1. The worker claims a monitor that is due.
2. It fetches the page and extracts the text.
3. The first text is stored as the baseline. Later texts are compared with the last
   stored one.
4. If something changed, the new text and the diff are saved in one transaction.
5. The summary and the notification follow, so a failure there does not lose the change.

## Quick start with Docker Compose

You need Docker with Compose. The commands are for PowerShell.

1. Get the code and create the configuration file:

   ```powershell
   git clone https://github.com/yevhenii-murha/pagewatch.git
   cd pagewatch
   Copy-Item .env.example .env
   ```

2. Generate a secret key:

   ```powershell
   docker run --rm python:3.11-slim python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Edit `.env`:
   - `SECRET_KEY`: the value you just generated;
   - `POSTGRES_PASSWORD`: a password for the new database, letters and digits only.

   Leave the example `DATABASE_URL` as it is: Compose builds its own.

4. Start the database, the migrations, the API and the worker:

   ```powershell
   docker compose up -d --build
   ```

5. Open <http://localhost:8000> and register. The port is reachable only from your own
   machine; set `API_PORT` to change it.

Useful commands:

```powershell
docker compose ps
docker compose logs -f worker
docker compose --profile bot down      # stop; the data stays in the db-data volume
```

### Telegram (optional)

1. Create a bot with [@BotFather](https://t.me/BotFather).
2. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_BOT_USERNAME` (without `@`) in `.env`.
3. Start everything including the bot:

   ```powershell
   docker compose --profile bot up -d --build
   ```

4. In the web interface, open Settings, get a code and send it to the bot.

Only one bot process may use a token at a time, so do not run the bot locally and in a
container together. So far the bot has been tried with real Telegram only outside Docker.

## Running without Docker

You need Python 3.11 and PostgreSQL. CI uses PostgreSQL 18. The commands are for Windows
PowerShell, run from the repository root.

1. Create a virtual environment and install the dependencies:

   ```powershell
   py -3.11 -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Create a PostgreSQL database for the app and a separate one for the tests.

3. Create `.env`, then set `DATABASE_URL`, `TEST_DATABASE_URL` and `SECRET_KEY` in it. The
   URLs must start with `postgresql+asyncpg://`.

   ```powershell
   Copy-Item .env.example .env
   python -c "import secrets; print(secrets.token_hex(32))"    # a value for SECRET_KEY
   ```

4. Create the tables:

   ```powershell
   alembic upgrade head
   ```

5. Start each process in its own terminal, with the virtual environment activated:

   ```powershell
   uvicorn app.main:app --reload
   python -m app.worker
   python -m app.bot               # optional, needs TELEGRAM_BOT_TOKEN
   ```

### Migrations

```powershell
alembic upgrade head                                      # apply all
alembic downgrade -1                                      # revert the last one
alembic revision --autogenerate -m "describe change"      # create a new one
alembic check                                             # do models and migrations match?
```

### Tests

> **Warning:** the tests drop and recreate all tables in the database that
> `TEST_DATABASE_URL` points to. Use a separate database, never the one from
> `DATABASE_URL`.

```powershell
pytest
ruff check .
ruff format --check .
```

Every test needs the database, unit tests included. The tests create their tables from the
models rather than with Alembic, so CI checks the migrations in a separate step: it applies
them all, reverts them all, applies them again and runs `alembic check`. CI also builds the
Docker image, but does not run or publish it.

## Configuration

Settings come from environment variables or `.env`. They are declared in
[`app/core/config.py`](app/core/config.py). An unknown name in `.env` stops the app at
startup, so a typo does not go unnoticed.

With Docker Compose, only the variables marked **C** reach the containers. To use another
one there, add it to `compose.yaml`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | required | Database URL, `postgresql+asyncpg://...`. Compose sets its own |
| `SECRET_KEY` **C** | required | Signs the JWTs. Use a long random value |
| `TEST_DATABASE_URL` | none | Database for the tests, which delete its tables |
| `POSTGRES_PASSWORD` **C** | none | Compose only, required there: password of the database container |
| `API_PORT` **C** | `8000` | Compose only: port on `127.0.0.1` |
| `APP_NAME` | `Pagewatch` | Title of the API documentation |
| `COOKIE_SECURE` **C** | `false` | Set to `true` when the site is served over HTTPS |
| `LOG_LEVEL` **C** | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `LOG_FORMAT` **C** | `text` | `text` or `json` |
| **Tokens** | | |
| `JWT_ALGORITHM` | `HS256` | Signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Lifetime of an access token and of a web session |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Lifetime of a refresh token (API only) |
| **Fetching** | | |
| `FETCH_TIMEOUT_SECONDS` | `15` | Timeout of each network operation, not of the whole request |
| `FETCH_MAX_BYTES` | `2000000` | Largest response body |
| `FETCH_MAX_REDIRECTS` | `5` | Redirects to follow |
| `FETCH_USER_AGENT` **C** | `Pagewatch/<version> (+<repository URL>)` | User-Agent sent to the sites |
| `EXTRACT_MAX_CHARS` **C** | `500000` | Largest text extracted from a page |
| **Worker** | | |
| `WORKER_POLL_SECONDS` | `30` | Pause when no monitor is due |
| `WORKER_LEASE_MINUTES` | `5` | When a check that crashed is tried again |
| `MAX_CONSECUTIVE_FAILURES` | `5` | Failures in a row that stop a monitor |
| **Summaries** | | |
| `SUMMARY_PROVIDER` | `rules` | The only provider so far |
| `SUMMARY_MAX_DIFF_CHARS` | `8000` | How much of a diff is summarized |
| **Telegram and notifications** | | |
| `TELEGRAM_BOT_TOKEN` **C** | none | Without it no notifications are sent and the bot does not start |
| `TELEGRAM_BOT_USERNAME` **C** | none | Used to build the `t.me` link |
| `TELEGRAM_API_BASE` | `https://api.telegram.org` | Address of the Bot API |
| `TELEGRAM_LINK_CODE_TTL_SECONDS` | `600` | Lifetime of a link code |
| `NOTIFICATION_MAX_ATTEMPTS` | `5` | Attempts before giving up |
| `NOTIFICATION_LEASE_SECONDS` | `120` | When a delivery that crashed is tried again |
| `NOTIFICATION_RETRY_BASE_SECONDS` | `30` | First pause between attempts; it doubles each time |
| `NOTIFICATION_RETRY_MAX_SECONDS` | `3600` | Longest pause between attempts |

Rate limits are pairs of variables, `RATE_LIMIT_<NAME>_ATTEMPTS` and
`RATE_LIMIT_<NAME>_WINDOW_SECONDS`. `RATE_LIMIT_ENABLED` (default `true`) turns them all on
or off.

| `<NAME>` | Attempts | Window, seconds | Counted per |
| --- | --- | --- | --- |
| `REGISTER` | `5` | `3600` | IP address |
| `LOGIN` | `10` | `300` | IP address |
| `LINK_CODE` | `5` | `600` | user |
| `MONITOR_CREATE` | `20` | `3600` | user |
| `SELECTOR_CHECK` **C** | `10` | `600` | user |

## Technical decisions

- **PostgreSQL as the job queue.** The worker claims a monitor with
  `FOR UPDATE SKIP LOCKED` and moves its next check a few minutes ahead. Several workers
  can run side by side, and a check that crashed is retried later. At this size a separate
  broker would only be one more service to run.
- **The change is committed before the summary and the notification.** Those steps can
  fail, and a failure must not lose a change that was already found.
- **Snapshots only for the baseline and real changes.** Most checks find nothing new, so
  storing every page would fill the database with copies.
- **A new baseline after the URL, selector or ignore patterns change.** Otherwise the next
  check would compare two different things and report a change the page never had.
- **Redirects are followed by our own code.** Each new address has to be validated before
  it is requested, and an HTTP client that follows redirects by itself would skip that.
- **An honest User-Agent.** Site owners can see who is asking and block it. Pagewatch
  reports `access_denied` and does not try to get around the block.
- **Rate limits in memory.** This is enough for one API process and needs no Redis. The
  price is that several API processes would each count separately.
- **Server-rendered pages with HTMX.** The interface is mostly forms and lists, so it needs
  no frontend build. HTMX is stored in the repository, so pages load no scripts from other
  sites.
- **One Docker image for every process.** The API, the worker, the bot and the migrations
  always run the same version of the code.

## Security and limitations

**Pagewatch is not ready for public deployment.** It fetches addresses supplied by users,
and some of the protection this needs is not finished.

### What is protected

- **Outgoing requests (SSRF):** only `http` and `https` URLs that resolve to public
  addresses are allowed. This is checked when a monitor is saved, before each request and
  after each redirect.
- **Resource limits:** response size, number of redirects and length of extracted text.
- **Passwords and codes:** passwords are hashed with bcrypt. Telegram link codes work once,
  expire, and are stored only as hashes.
- **Web pages:** the session is in an HttpOnly cookie, forms have CSRF protection, templates
  escape output, and a Content Security Policy is set.
- **Access:** another user's monitor or change gives a 404, so its existence is not revealed.
- **Rate limits** on registration, login, link codes, new monitors and selector checks.
- **Logs:** the application's own log formatter hides the Telegram bot token.
- **Containers:** the application does not run as root, and Compose publishes the API only
  on `127.0.0.1`.

### To fix before deployment

- The address that was validated is not pinned for the connection, so the SSRF protection
  does not cover DNS rebinding.
- Unusually structured pages and some selectors can take a lot of CPU time or memory in
  spite of the current limits.
- Ignore patterns are regular expressions from users and run without a time limit.
- Saving a monitor resolves its host name in a way that blocks other requests to the same
  API process.
- There is no HTTPS setup: no reverse proxy configuration and no
  `Strict-Transport-Security` header. Behind a proxy, the per-IP limits would see the
  proxy's address until this is configured.
- Uvicorn's own log lines bypass the application's formatter, so they are not JSON and
  secrets are not hidden in them.

### Other limitations

- Pages are not run in a browser, so content created by JavaScript is not seen.
- Some sites refuse automated requests, and those pages cannot be monitored.
- Signing out removes the cookie but does not revoke the token, which stays valid until it
  expires. A web session is not extended: after 30 minutes you sign in again.
- Email addresses are not verified, and there is no password reset.
- A notification can arrive twice if the worker stops right after sending it.
- A change that happens on the page while you are changing the monitor's URL, selector or
  patterns is not reported.
- Existing summaries are not translated when you change the language.
- Old snapshots and changes are deleted only together with their monitor.
