# Marketplace OpenAPI + CRUD (Python)

## Quick start
1. Start PostgreSQL + run Flyway migrations:

```bash
docker-compose up -d db
docker-compose run --rm flyway
```

2. Create venv + install deps:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

3. Generate OpenAPI code:

```bash
python3 tools/generate.py
```

OpenAPI spec: `openapi/openapi.yaml`

4. Run API:

```bash
uvicorn app.main:app --reload --port 8080
```

Swagger UI uses the contract from `openapi/openapi.yaml`.

## Environment variables
- `DATABASE_URL` (default `postgresql+psycopg2://marketplace:marketplace@localhost:5432/marketplace`)
- `JWT_SECRET` (default `change-me-very-secret-key`)
- `ACCESS_TOKEN_TTL_MINUTES` (default `20`)
- `REFRESH_TOKEN_TTL_DAYS` (default `14`)
- `ORDER_RATE_LIMIT_MINUTES` (default `5`)

## Seeded admin
- `email`: `admin@local`
- `password`: `admin123`

## Useful DB commands
```bash
docker exec -it marketplace_db psql -U marketplace -d marketplace
# then in psql:
# \dt
# SELECT * FROM products;
```
