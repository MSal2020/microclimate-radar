# Azure deployment

This is the **runbook** for deploying Microclimate Radar to Azure
under a student subscription. Total expected monthly cost: **~$25–35**,
all of which fits inside the $100 student credit.

## Resource map

| Component             | Azure service                                | SKU                  | Notes                                  |
| --------------------- | -------------------------------------------- | -------------------- | -------------------------------------- |
| Frontend (Next.js)    | **Azure Static Web Apps**                    | Free                 | Connected to GitHub Actions            |
| API (FastAPI)         | **Azure Container Apps**                     | Consumption          | Scales to zero when idle                |
| Ingestion worker      | **Azure Container Apps** (job + min replicas=1) | Consumption       | Always-on, single replica              |
| Database              | **Azure Database for PostgreSQL Flexible Server** | B1ms (1 vCPU, 2 GB) | PostGIS built-in; install Timescale extension |
| Cache / pubsub        | **Azure Cache for Redis**                    | Basic C0 (250 MB)    | Or self-host alongside the API         |
| Object storage (ML)   | **Azure Blob Storage**                       | LRS, Hot tier        | For training set archives              |
| Container registry    | **Azure Container Registry**                 | Basic                | Hosts the API + ingest images          |
| Monitoring            | **Application Insights** + Log Analytics     | Pay-as-you-go        | Free for low volume                    |

## One-time setup

```bash
# 0. Login & set sub
az login
az account set --subscription "<your-sub-id>"

# 1. Variables
RG=mc-rg
LOC=southeastasia
ACR=mcradaracr$RANDOM           # must be globally unique
DB=mc-pg-$RANDOM
DB_ADMIN=mcadmin
DB_PASS='<strong-password>'

# 2. Resource group
az group create -n $RG -l $LOC

# 3. ACR
az acr create -n $ACR -g $RG --sku Basic --admin-enabled true

# 4. Postgres Flexible Server with PostGIS
az postgres flexible-server create \
  -g $RG -n $DB -l $LOC \
  --admin-user $DB_ADMIN --admin-password $DB_PASS \
  --tier Burstable --sku-name Standard_B1ms --version 16 \
  --storage-size 32 --public-access 0.0.0.0
az postgres flexible-server parameter set \
  -g $RG -s $DB --name azure.extensions --value POSTGIS,POSTGRES_FDW,PG_TRGM,TIMESCALEDB
# Then connect via psql and run:
#   CREATE EXTENSION IF NOT EXISTS postgis;
#   CREATE EXTENSION IF NOT EXISTS pg_trgm;
#   CREATE EXTENSION IF NOT EXISTS timescaledb;

# 5. Redis
az redis create -g $RG -n mc-redis -l $LOC --sku Basic --vm-size c0

# 6. Build & push images
az acr login -n $ACR
docker build -t $ACR.azurecr.io/mc-api:0.1 ../api
docker build -t $ACR.azurecr.io/mc-ingest:0.1 ../ingest
docker push $ACR.azurecr.io/mc-api:0.1
docker push $ACR.azurecr.io/mc-ingest:0.1

# 7. Container Apps environment + apps
az containerapp env create -g $RG -n mc-env -l $LOC
az containerapp create -g $RG -n mc-api \
  --environment mc-env \
  --image $ACR.azurecr.io/mc-api:0.1 \
  --target-port 8000 --ingress external \
  --registry-server $ACR.azurecr.io \
  --secrets db-url='<postgres-url>' redis-url='<redis-url>' \
  --env-vars DATABASE_URL=secretref:db-url REDIS_URL=secretref:redis-url \
  --min-replicas 0 --max-replicas 3
az containerapp create -g $RG -n mc-ingest \
  --environment mc-env \
  --image $ACR.azurecr.io/mc-ingest:0.1 \
  --secrets db-url='<postgres-url>' redis-url='<redis-url>' \
  --env-vars SYNC_DATABASE_URL=secretref:db-url REDIS_URL=secretref:redis-url \
  --min-replicas 1 --max-replicas 1

# 8. Static Web App (run once, then GitHub Actions takes over)
az staticwebapp create -g $RG -n mc-web -l $LOC \
  --source https://github.com/<you>/microclimate-radar \
  --branch main --app-location web --api-location "" --output-location ".next"
```

## CI/CD

A GitHub Actions workflow ships with the repo (`.github/workflows/deploy.yml`,
left for you to add) that:

1. Builds & pushes new API/ingest images to ACR on every push to `main`.
2. Tells Container Apps to roll forward to the new image tag.
3. Lets Static Web Apps' built-in workflow handle the frontend.

## Cost knobs

- **API min replicas = 0** → pay only when traffic; cold-start ~2 s.
- **Postgres** is the floor cost (~$13/mo). If you turn it off
  during inactive periods, you'll save ~$0.4/day.
- Use **dev-only** `--public-access 0.0.0.0` for the DB while
  iterating; lock down to the Container Apps environment IPs once
  things stabilise.
