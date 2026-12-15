# Host ModuleX on your own account

For an installation on a laptop, start with the [local guide](install.md). For a VM, keep the Docker port on loopback and use the [HTTPS proxy example](deployment.md#vm-with-https). No ModuleX-operated service, model proxy or shared database participates in these deployments.

The following templates describe **billable resources and internet-facing HTTPS endpoints**. They were checked locally with synthetic credentials, schema validators and container replacement tests. On Railway, we also tested private administrator setup on a fresh RC.4 installation and verified that accounts and workspace assignments survived a redeploy after we removed the temporary credentials. Check the actual revision selected by the hosting platform. Review the plan, network boundary, restore procedure, costs and available regions with your provider before applying it.

| Platform | App source | Durable data | Operator setup |
| --- | --- | --- | --- |
| [Railway](#railway) | Railway Dockerfile from GitHub | One 5 GiB volume. Verify daily backups in the dashboard. | Temporary administrator credentials |
| [Render](#render) | GitHub Dockerfile | One paid instance with a 10 GB disk | Temporary administrator credentials |
| [Azure Container Apps](#azure-container-apps) | Prebuilt GHCR image | Private PostgreSQL Flexible Server and separate installation keys | Private local settings |

All three serve the UI and backend from the **same application container** on port 8080. Use exactly one active instance and keep it running for scheduled work. Railway and Render bundle PostgreSQL with pgvector. Azure uses a managed database because the app filesystem can be replaced. Vector search uses the PostgreSQL extension in every mode.

## Before you deploy

- Use a dedicated project or subscription scope. Grant the provider access only to the required repository or image. The source repository is public. Railway builds from source and needs no GHCR credentials. The public GHCR image supports anonymous pulls.
- Use a new volume or a dedicated empty database. Do not share an installation between environments or create a template from a configured workspace.
- Ensure the provider supports WebSockets, adequate memory, graceful shutdown and TLS. Restrict dashboard, secret, shell and log access to trusted operators. Disable platform request logging of query strings, cookies, headers and request bodies where available.
- Set up the administrator in a trusted host terminal or through private runtime variables. Never print the entire environment or put credentials in source, a build argument, a URL or a CI log.
- Use a stable HTTPS origin. `PUBLIC_URL` overrides a generated domain. Set it to the verified origin with no path. Host validation rejects unrelated domains. Leave `PROJECTS_*` unset until you need [separate application APIs](projects.md#remote-projects).
- Run a synthetic workflow after first setup. Verify the owner and workflow still exist after a controlled restart and replacement. Test an encrypted restore before using real credentials. Provider snapshots may include encryption keys and must be protected accordingly.

## Administrator setup

These steps apply to 0.1.0-rc.4 and this checkout. Check the revision behind a template or a fork before starting. The **0.1.0-rc.3** image and older templates use the [previous setup procedure](https://github.com/ModuleXAI/modulex/blob/v0.1.0-rc.3/docs/hosting.md).

A new installation can pass its health check while the public page says **Setup pending**. Nobody can create an account there. On an empty database, choose one method.

- In a private interactive container shell, run `/opt/modulex/py/.venv/bin/python -B /opt/modulex/deploy/admin.py` and follow the hidden prompts.
- In your service's private runtime settings, set `MODULEX_ADMIN_EMAIL` to the administrator's email address and `MODULEX_ADMIN_PASSWORD` to a unique password of 12 to 512 characters. Deploy, sign in over HTTPS, then remove both variables and redeploy on the same storage. Limit who can see variables and previous deployments. Prefer the terminal if the platform exposes build inputs or retains sensitive configuration.

Changing these values cannot reset an account or appoint a different administrator on existing storage. The previous `MODULEX_INITIAL_SETUP_CODE` has no effect on this version. [Review upgrades with several owners](install.md#upgrading-older-accounts) before switching versions. To add teammates, use [Settings → Users](install.md#manage-users).

## Railway

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/modulex)

The [ModuleX template](https://railway.com/deploy/modulex) builds from the public GitHub repository. One service runs ModuleX, PostgreSQL with pgvector and Valkey. Railway provides an HTTPS address and a persistent 5 GiB volume at `/data`. Choose a [Railway plan](https://docs.railway.com/pricing/plans) that supports this volume size. Hosting charges apply.

### Deploy from the browser

1. Select **Deploy on Railway**, sign in if prompted and choose your Railway workspace. Review the service, volume and plan pricing before confirming. Leave the generated variables in place. You can set up ModuleX without an API key.
2. In **modulex → Variables**, add `MODULEX_ADMIN_EMAIL` and `MODULEX_ADMIN_PASSWORD` privately as described in [administrator setup](#administrator-setup). Deploy the changes and wait for `/readyz` to pass.
3. Open the HTTPS address and sign in. Remove both temporary variables, redeploy with the same volume and verify you can sign in again.
4. In the volume's **Backups** tab, enable a daily schedule and check retention. Run a sample workflow, redeploy and verify that the account and workflow are still there. Keep one replica and the original volume. Test a restore before entering real provider credentials.

To revisit your workspace, open its existing HTTPS address. The deploy button creates a separate installation. Review the GitHub source and automatic deployment settings before upgrading.

### Deploy with the Railway CLI

For an installation managed from a checkout, use an **empty project**. The [installer](../.railway/install.py) applies the [Railway configuration](../.railway/railway.ts). Skip these steps if you deployed the template above.

1. Install the [Railway CLI](https://docs.railway.com/cli) with `railway config` support, Node.js 22 or newer, and Python 3.11 or newer. Connect Railway to GitHub. The default source tracks `ModuleXAI/modulex` on `main`. If you use a fork, change the GitHub source in the configuration first. Review automatic updates before entering sensitive data.
2. Create an empty project in the [Railway dashboard](https://railway.com/dashboard) and copy the **project ID** from project settings. From the [repository root](../README.md#get-the-source), replace `YOUR_PROJECT_ID` below.

```sh
npm ci --prefix .railway --ignore-scripts --no-audit --no-fund
npm test --prefix .railway
railway login
python3 .railway/install.py YOUR_PROJECT_ID --environment production
```

3. Check that the [plan](https://docs.railway.com/infrastructure-as-code) creates one service and one volume with no changes or deletions. Enter the project ID when prompted. The installer generates a domain on port 8080 and redeploys so the service receives `RAILWAY_PUBLIC_DOMAIN`. Wait for the latest deployment to pass `/readyz`.
4. Follow [administrator setup](#administrator-setup) using the private container shell or **modulex → Variables**. Sign in at the generated HTTPS address and remove any temporary credentials from Railway.
5. Check **Backups** for an active daily schedule. The configuration requests one, but the first apply can leave the schedule empty. Enable daily backups on a supported plan and verify retention. Test a workflow without a model key before adding credentials.

### Troubleshooting Railway

- If **Setup pending** remains after deployment, check the selected revision, volume and presence of both temporary variables. An older installation with several owners requires the private shell. Avoid logging credential values.
- A plain import using the root Dockerfile skips the installation settings. Use the committed [Railway Dockerfile](../.railway/Dockerfile) with the build context at the repository root. Keep one replica, port 8080, the original volume at `/data` and the health path `/readyz`.
- For an existing project, check the current deployment and volume first. To upgrade an earlier installation, set **Dockerfile Path** to `.railway/Dockerfile` and redeploy from the updated source. Keep the same region, volume and variables. Do not apply a plan that replaces existing storage.
- If a deployment started before domain assignment, check the service's networking settings. Only run the first command below when the service has no generated domain. Redeploy after domain assignment.

```sh
railway domain --service modulex --port 8080 --project YOUR_PROJECT_ID --environment production
railway redeploy --service modulex --from-source --project YOUR_PROJECT_ID --environment production
```

For maintainers, run `node .railway/dockerfile.mjs` after changing the root Dockerfile. Commit the generated file and run `npm test --prefix .railway`. Railway's [builder](https://docs.railway.com/builds/dockerfiles) requires service-specific cache IDs and rejects Dockerfile volume declarations and build network flags. The generated file omits those options and enables child process reaping when Railway supplies PID 1. Local Docker builds retain their original settings.

## Render

[Deploy to Render](https://render.com/deploy?repo=https://github.com/ModuleXAI/modulex) opens the provider's review flow for the [Blueprint](../render.yaml). For a private repository, connect the authorized GitHub account in Render and choose **New → Blueprint** if the link cannot access it. For forks, select your own repository. Review the [Blueprint specification](https://render.com/docs/blueprint-spec), [Deploy to Render behavior](https://render.com/docs/deploy-to-render) and [persistent disk limits](https://render.com/docs/disks).

1. Confirm the single Docker service, the selected paid plan, one disk at `/data`, port 8080 and `/readyz`. Automatic deploys are disabled in the Blueprint.
2. Set the two private [administrator variables](#administrator-setup) in Render when prompted. Review charges before approving. Keep the generated `RENDER_EXTERNAL_HOSTNAME` enabled for the default HTTPS workspace.
3. Sign in with the administrator account, remove both temporary values and redeploy with the existing disk.
4. Keep the disk attached through upgrades. Back up PostgreSQL and the private installation material before changing versions. A single disk implies downtime during replacement. Never deploy the bundled database on an ephemeral filesystem.

## Azure Container Apps

The [azd descriptor](../azure.yaml) and [Bicep template](../infra/main.bicep) provision a dedicated resource group and a [stack](../infra/stack.bicep) with public HTTPS ingress, one application replica, a virtual network, explicit NAT egress, a private DNS zone and a PostgreSQL 15 Flexible Server with 14 days of database backups. The database subnet is separate and public database access is disabled. The template allows `VECTOR` and `PG_TRGM`. Verify [network requirements](https://learn.microsoft.com/en-us/azure/container-apps/custom-virtual-networks) and [PostgreSQL extension availability](https://learn.microsoft.com/en-us/azure/postgresql/extensions/how-to-allow-extensions) for your region.

Install Azure Developer CLI and Python 3.11 or newer on a private macOS or Linux workstation. Sign in to your own subscription. Use a unique environment name with 3 to 32 lowercase letters, digits or internal hyphens. Do not reuse the name across subscriptions or installations.

```sh
azd auth login
python3 infra/azure.py up my-workspace --public-image --location eastus
python3 infra/azure.py setup my-workspace
```

The [helper](../infra/azure.py) uses the public image without a registry credential when you pass `--public-image`. Supply `--subscription` for a specific subscription. Use `--image ghcr.io/modulexai/modulex@sha256:…` with the verified release index digest to pin an immutable version. The default uses the numbered release candidate. Review the selected account, cost and environment name before confirming. The azd workflow runs only the infrastructure provision step. Do not call `azd up` directly from the checkout with ad hoc passwords.

- The operator's installation file is `~/.config/modulex/azure/my-workspace/installation.json` with mode 0600. Keep an encrypted backup separately from PostgreSQL. Existing keys are reused. The helper refuses to regenerate missing keys when local environment state exists. Recover the original file before deployment from another computer.
- The helper creates a temporary parameter file outside the checkout and removes it when the command exits. Keep the private directory out of source control and shared backups. After a forced interruption check for leftover `provision-*` files in that directory. Avoid debug traces, shell recording and diagnostic uploads containing parameters.
- Azure receives [secret mounts](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets). The administrative password is available to the database initialization step only. That short-lived init container uses the same image, verifies the server's TLS certificate, prepares extensions and a restricted application login, then exits. The running container receives only its own settings. Protect Azure management permissions, which can expose secrets.
- Use the interactive Container Apps console in the running app to complete [administrator setup](#administrator-setup), then open `MODULEX_URL`. The setup helper prints the command to run. Only for older installations running 0.1.0-rc.3 or earlier, append `--legacy` to the local setup command to obtain the old setup code.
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

The first test validates the Render and azd schemas, compiles Bicep, checks secret scope, exercises local azd state and records Railway commands without executing them. The other tests exercise health probes, private administrator setup, HTTPS origins, persistent disks, database initialization, TLS, restart, key mismatch and container replacement. These checks cannot verify a provider's quotas, billing, live routing, registry permissions or actual managed database privileges.
