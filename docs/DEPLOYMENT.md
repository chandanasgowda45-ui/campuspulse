# CampusPulse Deployment

## Release status

- Local health, login, smoke flow and browser console checks pass.
- Docker Compose configuration passes.
- Docker image build was not executed because the Docker Desktop Linux engine was unavailable.
- PostgreSQL runtime test is skipped unless `TEST_DATABASE_URL` is set.

## Production requirements

- Python 3.13 or Docker
- PostgreSQL
- `SESSION_SECRET`, `ADMIN_USERNAME`, and `ADMIN_PASSWORD`
- `FLASK_ENV=production`
- `ENABLE_WEBCAM=false` for container deployments

Production startup refuses missing or default admin/session secrets.
`FLASK_ENV=production` also enables secure session cookies.

## Gunicorn and Socket.IO

Run exactly one Gunicorn worker:

```sh
gunicorn --worker-class geventwebsocket.gunicorn.workers.GeventWebSocketWorker --workers 1 --bind 0.0.0.0:5000 app:app
```

The simulator has an in-process background thread and in-memory state. Multiple
Gunicorn workers would create unsynchronized simulator state and Socket.IO
clients. Use one worker until the simulator is externalized to a shared queue
or service.

## Build locally with Docker Compose

Create `.env` with strong values:

```text
SESSION_SECRET=replace-with-random-secret
ADMIN_USERNAME=campuspulse-admin
ADMIN_PASSWORD=replace-with-strong-password
AI_PROVIDER=openai
AI_API_KEY=
AI_MODEL=
ENABLE_WEBCAM=false
```

Start:

```bat
docker compose up --build
```

Open `http://127.0.0.1:5000/api/health`.

## Migrations

The Docker app startup initializes the versioned SQLAlchemy schema. For an
explicit PostgreSQL migration:

```bat
.venv\Scripts\python.exe -c "from sqlalchemy import create_engine; from database.models import metadata; metadata.create_all(create_engine('YOUR_DATABASE_URL'))"
```

## Render

1. Create a PostgreSQL database in Render.
2. Add the repository as a Docker Web Service.
3. Set `DATABASE_URL` from the managed database connection string.
4. Set `SESSION_SECRET`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and optional AI/Telegram values.
5. Set `FLASK_ENV=production`, `FLASK_DEBUG=false`, and `ENABLE_WEBCAM=false`.
6. Deploy and verify `/api/health`.

`render.yaml` includes the web service and PostgreSQL database declarations.

## Railway

1. Provision PostgreSQL.
2. Deploy the Dockerfile.
3. Set the variables listed above.
4. Set `DATABASE_URL=${{Postgres.DATABASE_URL}}` if supported by the Railway variable syntax.
5. Use one replica and verify `/api/health`.

## Health verification

```text
GET /api/health
```

A healthy response is HTTP 200 with database status `ok`.
