# Azure deployment (prepared, not deployed)

`infrastructure/main.bicep` defines: Log Analytics + Application Insights, **PostgreSQL Flexible Server 16** (with `azure.extensions=VECTOR`
so pgvector works; migration `0001` runs `CREATE EXTENSION IF NOT EXISTS vector`), **Azure Cache for Redis** (TLS only; Celery broker),
a **Storage account + private blob container**, **Key Vault** (RBAC) holding every secret, a **user-assigned managed identity** with the
*Key Vault Secrets User* role, a **Container Apps environment**, and three apps: `api` (public ingress, `/health` + `/ready` probes,
HTTP autoscale), `worker` (same image, `celery … worker`), and `web` (nginx-served SPA).

> Nothing has been deployed or validated against a live subscription. The Bicep has not been compiled in this environment
> (the Azure CLI is not installed); CI runs `az bicep build` to catch syntax errors. Treat it as a reviewed starting point.

## Steps (when you decide to deploy)

1. Create a resource group and an Azure Container Registry; build and push:
   ```bash
   az acr build -r <acr> -t srs-api:1.0.0 backend
   az acr build -r <acr> -t srs-web:1.0.0 frontend
   ```
   The container apps need pull access to the registry (assign `AcrPull` to the managed identity or add registry credentials — not included in the template).
2. Register an OIDC application with your identity provider (redirect URI `https://<api-fqdn>/api/auth/oidc/callback`).
3. Copy `infrastructure/main.parameters.example.json`, fill in values (never commit the filled file), then:
   ```bash
   az deployment group create -g <rg> -f infrastructure/main.bicep -p @my.parameters.json
   ```
4. Set `frontendOrigin` to the `web` FQDN (CORS + post-login redirect). The `web` nginx proxies `/api/` to `http://api:8000`; on Container Apps
   change `proxy_pass` in `frontend/nginx.conf` to the API app's internal FQDN or serve the API on its own origin and set `CORS_ORIGINS`.
5. For real AI, add `AI_PROVIDER=openai`, `AI_API_KEY` (Key Vault secret), `AI_BASE_URL`, `AI_MODEL`, `EMBEDDING_*` to `appEnv`/secrets. Production defaults to **mock** AI otherwise — the UI banner makes this visible.
6. For GitHub issue creation add `GITHUB_MODE=live` and `GITHUB_TOKEN` (Key Vault secret) with the minimum `issues:write` scope on the target repos.

## Production guards
The API refuses to start with `APP_ENV=production` if `AUTH_MODE=local`, `JWT_SECRET` starts with `dev-only`, or `CORS_ORIGINS` is empty/`*`.
OpenAPI docs (`/docs`) are disabled in production.

## Known deployment gaps
* The API image runs migrations on start; with several replicas starting at once use a one-off migration job instead.
* No private networking (VNet/private endpoints) — the template uses the Azure-services firewall rule for PostgreSQL; harden for regulated data.
* `Basic C0` Redis and `B2s` PostgreSQL are cost-minimal sizes, not production sizing.
