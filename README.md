# LiteLLM Key Manager

A small FastAPI service that creates and governs LiteLLM virtual keys under a
fixed metadata convention. Keys are independent of LiteLLM users; ownership and
classification live in the key's `metadata` blob.

## Convention

`metadata` is the single source of truth and holds eight fields: `description`,
`owner_email`, `owner_name`, `team`, `usage_type`, `priority`, `project`,
`environment`. The three low-cardinality dimensions (`usage_type`, `team`,
`environment`) are additionally mirrored into `tags` as `usage_type:<v>`,
`team:<v>`, `env:<v>` so they flow into LiteLLM's enterprise spend tracking and
tag routing. LiteLLM stores those tags inside `metadata["tags"]`.

LiteLLM's `/key/list` has no server-side filter for metadata or tags, so the
`GET /keys` filters here page through every key and match in process. That is
fine for thousands of keys; beyond that, the right fix is a JSON-path filter on
`/key/list` in LiteLLM itself, not a change to this convention.

## Setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt   # runtime deps are in requirements.txt
cp .env.example .env                  # set LITELLM_MASTER_KEY and LITELLM_BASE_URL
```

`LITELLM_MASTER_KEY` needs key-management rights. Set `LITELLM_TAGS_ENABLED=false`
if your LiteLLM is not licensed for Enterprise tags; tags are then folded
directly into `metadata["tags"]`, bypassing the premium-gated `tags` field.

## Run

```bash
uvicorn app.main:app --reload --port 8080
```

## Endpoints

`POST /keys` create a key.

```bash
curl -X POST localhost:8080/keys -H 'content-type: application/json' -d '{
  "description": "Nightly summarizer", "owner_email": "jane@acme.com",
  "owner_name": "Jane Doe", "team": "backend", "usage_type": "agent",
  "priority": "high", "project": "etl", "environment": "prod"
}'
```

`GET /keys` list with optional filters (`usage_type`, `team`, `environment`,
`owner_email`, `priority`, `project`); filters combine as AND.

```bash
curl 'localhost:8080/keys?usage_type=agent&environment=prod'
```

`PATCH /keys/{key}` update one or more metadata fields on an existing key
(identified by its hash/token). Existing metadata is read, merged, and tags are
recomputed.

```bash
curl -X PATCH localhost:8080/keys/<token> -H 'content-type: application/json' \
  -d '{"environment": "staging", "priority": "low"}'
```

`POST /keys/migrate?dry_run=true` scan every key and normalize to the
convention. Defaults to a dry run that only reports. It detects and fixes an
email sitting in `tags` (bare `jane@acme.com` or `owner_email:jane@acme.com`),
an email under the wrong metadata field (`email`, `contact`, `user_email`, ...),
a dimension encoded only as a tag (backfilled into metadata), and the legacy
`environment:` tag prefix (normalized to `env:`). Set `dry_run=false` to write.

`GET /keys/validate` list keys missing any required field.

`GET /health` liveness/readiness probe, returns `{"status": "ok"}`.

## Docker

```bash
docker build -t litellm-key-manager:0.1.0 .
docker run -p 8080:8080 \
  -e LITELLM_MASTER_KEY=sk-1234 \
  -e LITELLM_BASE_URL=http://host.docker.internal:4000 \
  litellm-key-manager:0.1.0
```

The image runs as a non-root user and serves on port 8080.

## Helm

Chart lives in `chart/`. Provide the LiteLLM master key either as an existing
secret or inline (inline is for dev only).

```bash
helm install key-manager ./chart \
  --set image.repository=<registry>/litellm-key-manager \
  --set image.tag=0.1.0 \
  --set config.litellmBaseUrl=http://litellm:4000 \
  --set masterKey.existingSecret=litellm-secrets \
  --set masterKey.existingSecretKey=LITELLM_MASTER_KEY
```

Key values: `config.litellmBaseUrl`, `config.tagsEnabled`, `masterKey.*`,
`ingress.enabled`, `resources`, `replicaCount`. The Deployment wires probes to
`/health` and injects the master key via `secretKeyRef`.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

`tests/test_convention.py` covers the pure normalization logic;
`tests/test_api.py` exercises the endpoints against an in-memory fake of the
LiteLLM API.
