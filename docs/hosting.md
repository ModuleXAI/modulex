# Host ModuleX on your own account

For an installation on a laptop, start with the [local guide](install.md). For a VM, keep the Docker port on loopback and use the [HTTPS proxy example](deployment.md#vm-with-https). No ModuleX-operated service, model proxy or shared database participates in these deployments.

The following templates describe **billable resources and internet-facing HTTPS endpoints**. They were checked locally with synthetic credentials, schema validators and container replacement tests. They have not been provisioned against live accounts. Review the plan, network boundary, restore procedure, costs and available regions with your provider before applying it.

| Platform | App source | Durable data | Operator setup |
| --- | --- | --- | --- |
| [Railway](#railway) | GitHub Dockerfile | One 5 GiB volume with a daily backup schedule | Generated service variable |
| [Render](#render) | GitHub Dockerfile | One paid instance with a 10 GB disk | Generated service variable |
| [Azure Container Apps](#azure-container-apps) | Prebuilt GHCR image | Private PostgreSQL Flexible Server and separate installation keys | Private local settings |

All three serve the UI and backend from the **same application container** on port 8080. Use exactly one active instance and keep it running for scheduled work. Railway and Render bundle PostgreSQL with pgvector. Azure uses a managed database because the app filesystem can be replaced. Vector search uses the PostgreSQL extension in every mode.

## Before you deploy

- Use a dedicated project or subscription scope. Grant the provider access only to the required repository or image. The current repository and package are private.
- Use a new volume or a dedicated empty database. Do not share an installation between environments or create a template from a configured workspace.
- Ensure the provider supports WebSockets, adequate memory, graceful shutdown and TLS. Restrict dashboard, secret, shell and log access to trusted operators. Disable platform request logging of query strings, cookies, headers and request bodies where available.
- Choose a strong, unique owner password. Claim the workspace from a private terminal and browser. Never print the whole environment. Do not put a setup code in source, a build argument, a URL or a CI log.
- Use a stable HTTPS origin. `PUBLIC_URL` overrides a generated domain. Set it to the verified origin with no path. Host validation rejects unrelated domains. Leave `PROJECTS_*` unset until you need [separate application APIs](projects.md#remote-projects).
- Run a synthetic workflow after first setup. Verify the owner and workflow still exist after a controlled restart and replacement. Test an encrypted restore before using real credentials. Provider snapshots may include encryption keys and must be protected accordingly.

## Railway

The [Railway graph](../.railway/railway.ts) uses [Railway Infrastructure as Code](https://docs.railway.com/infrastructure-as-code) with the repository Dockerfile, one service, one [volume](https://docs.railway.com/volumes/reference) at `/data` and an HTTP [health check](https://docs.railway.com/deployments/healthchecks) at `/readyz`. The service uses `RAILWAY_PUBLIC_DOMAIN`. Requests from Railway's health-check hostname can read the health response without gaining workspace access.

Install the current Railway CLI with `railway config` support, Node.js 22 or newer and Python 3.11 or newer. Connect the Railway GitHub integration to the repository. For your own fork, update the source in the graph first. The default points at the main branch. Review automatic deployment settings before storing data.

From a checkout, test the graph without a login.

```sh
npm ci --prefix .railway --ignore-scripts --no-audit --no-fund
npm test --prefix .railway
```

When ready to provision, sign in and create an **empty** Railway project in the intended workspace. Supply its ID and review the plan in the interactive installer.

```sh
railway login
python3 .railway/install.py YOUR_PROJECT_ID --environment production
```

The [installer](../.railway/install.py) shows the plan, asks you to type the project ID, applies the graph, requests a [service domain](https://docs.railway.com/cli/domain) on port 8080 and redeploys with that domain. It never approves destructive changes or requests decrypted plan output. If a step fails, check the project's existing resources before retrying. The service refuses to initialize without a valid domain and a mounted volume. If the first deployment ran before domain assignment, use the domain command once, then redeploy.

```sh
railway domain --service modulex --port 8080 --project YOUR_PROJECT_ID --environment production
railway redeploy --service modulex --from-source --project YOUR_PROJECT_ID --environment production
```

In the service dashboard, privately reveal **only** `MODULEX_INITIAL_SETUP_CODE`. Open the generated HTTPS address, claim the owner account and restrict administrator access. The value is used on an empty volume. Replacing that variable cannot reset an existing workspace. Check daily backup retention and the plan's disk limit.

The IaC file is usable without a marketplace listing. A hosted Railway button requires a real [template](https://docs.railway.com/templates/create) and its [share URL](https://docs.railway.com/templates/publish-and-share). Keep the template and source private until distribution is authorized. Do not share a live project or its variables.

## Render

[Deploy to Render](https://render.com/deploy?repo=https://github.com/ModuleXAI/modulex) opens the provider's review flow for the [Blueprint](../render.yaml). For a private repository, connect the authorized GitHub account in Render and choose **New → Blueprint** if the link cannot access it. For forks, select your own repository. Review the [Blueprint specification](https://render.com/docs/blueprint-spec), [Deploy to Render behavior](https://render.com/docs/deploy-to-render) and [persistent disk limits](https://render.com/docs/disks).

1. Confirm the single Docker service, the selected paid plan, one disk at `/data`, port 8080 and `/readyz`. Automatic deploys are disabled in the Blueprint.
2. Review charges and approve the deployment in Render only when ready. Keep the generated `RENDER_EXTERNAL_HOSTNAME` enabled for the default HTTPS workspace.
3. Reveal `MODULEX_INITIAL_SETUP_CODE` privately in the service environment and claim the first owner. The Blueprint generates the secret for each service.
4. Keep the disk attached through upgrades. Back up PostgreSQL and the private installation material before changing versions. A single disk implies downtime during replacement. Never deploy the bundled database on an ephemeral filesystem.

## Azure Container Apps

The [azd descriptor](../azure.yaml) and [Bicep template](../infra/main.bicep) provision a dedicated resource group and a [stack](../infra/stack.bicep) with public HTTPS ingress, one application replica, a virtual network, explicit NAT egress, a private DNS zone and a PostgreSQL 15 Flexible Server with 14 days of database backups. The database subnet is separate and public database access is disabled. The template allows `VECTOR` and `PG_TRGM`. Verify [network requirements](https://learn.microsoft.com/en-us/azure/container-apps/custom-virtual-networks) and [PostgreSQL extension availability](https://learn.microsoft.com/en-us/azure/postgresql/extensions/how-to-allow-extensions) for your region.

Install Azure Developer CLI and Python 3.11 or newer on a private macOS or Linux workstation. Sign in to your own subscription. Use a unique environment name with 3 to 32 lowercase letters, digits or internal hyphens. Do not reuse the name across subscriptions or installations.

```sh
azd auth login
python3 infra/azure.py up my-workspace --registry-user YOUR_GITHUB_USERNAME --location eastus
python3 infra/azure.py setup my-workspace
```

The [helper](../infra/azure.py) prompts without echo for the private image pull token. Use a GitHub account with read-only package access. Supply `--subscription` for a specific subscription. Use `--image ghcr.io/modulexai/modulex@sha256:…` with the verified release index digest to pin an immutable version. The default uses the numbered release candidate. Review the selected account, cost and environment name before confirming. The azd workflow runs only the infrastructure provision step. Do not call `azd up` directly from the checkout with ad hoc passwords.

- The operator's installation file is `~/.config/modulex/azure/my-workspace/installation.json` with mode 0600. Keep an encrypted backup separately from PostgreSQL. Existing keys are reused. The helper refuses to regenerate missing keys when local environment state exists. Recover the original file before deployment from another computer.
- The helper creates a temporary parameter file outside the checkout and removes it when the command exits. Keep the private directory out of source control and shared backups. After a forced interruption check for leftover `provision-*` files in that directory. Avoid debug traces, shell recording and diagnostic uploads containing parameters.
- Azure receives [secret mounts](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets). The administrative password is available to the database initialization step only. That short-lived init container uses the same image, verifies the server's TLS certificate, prepares extensions and a restricted application login, then exits. The running container receives only its own settings. Protect Azure management permissions, which can expose secrets.
- Open the deployment's `MODULEX_URL` and use the private setup command's code before inviting others. The code can only claim a new installation. There is no separate local copy of the database.
- Before a revision change, back up the database and keys and deactivate the old revision. Verify that no other active revision or replica retains the database lease. Keep the same environment name, settings and database. Expect downtime. Follow the [managed database guide](container-apps.md) for existing infrastructure, recovery, custom domains and operator controls.

## Local validation

The tests below create no cloud resources. Download the two public JSON schemas to a private temporary directory. Install Python packages `PyYAML` and `jsonschema` in a disposable virtual environment, the Bicep CLI and Azure Developer CLI. Use Docker and an image built from this checkout for the container tests.

```sh
review="$(mktemp -d)"
curl -fsSL https://render.com/schema/render.yaml.json -o "$review/render.json"
curl -fsSL https://raw.githubusercontent.com/Azure/azure-dev/main/schemas/v1.0/azure.yaml.json -o "$review/azd.json"
python3 tests/hosting_config.py --render-schema "$review/render.json" --azd-schema "$review/azd.json"
python3 tests/hosted.py modulex:local
python3 tests/managed_postgres.py modulex:local --bootstrap
```

The first test validates the Render and azd schemas, compiles Bicep, checks secret scope, exercises local azd state and records Railway commands without executing them. The other tests exercise health probes, first-owner claims, HTTPS origins, persistent disks, database initialization, TLS, restart, key mismatch and container replacement. These checks cannot verify a provider's quotas, billing, live routing, registry permissions or actual managed database privileges.
