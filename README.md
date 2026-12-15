<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/modulex-text-logo-light.svg">
    <img src="web/public/modulex-text-logo.svg" alt="ModuleX" width="232">
  </picture>
</p>

# ModuleX

ModuleX is a **free, open-source AI workspace you host**. Build visual workflows, ask questions about your documents and connect your own models and tools. Accounts and data live on your installation. ModuleX runs no central service and charges no subscription. Your providers and hosting may charge for usage.

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/modulex)

[Deployment](#deployment) · [Local CLI](#run-locally-with-the-cli) · [Railway](#deploy-on-railway) · [Chat and workflow runs](#chat-and-workflow-runs) · [Contribute](CONTRIBUTING.md)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/feedback-triage.webp">
  <img src="docs/media/canvas.gif" alt="Opening the routing rules on a feedback workflow, inspecting the three destinations and moving the Slack step on Canvas.">
</picture>

**Where should a customer report go?** This draft sends bugs to Linear, outages to Slack and other feedback to a Notion backlog. Open the router to inspect each rule or ask Composer to change the summary prompt. [View the full canvas](docs/media/feedback-triage.webp)

**Preview release.** Start with the [public Docker image](#use-a-prebuilt-image), [build locally](#run-locally-with-the-cli) or [deploy on Railway](docs/hosting.md#railway). No GitHub account or registry login is required. Review [what changed](CHANGELOG.md) and the [security policy](SECURITY.md) before deploying.

**One administrator, invited users.** Only the installer can create workspaces, invite users and manage their access under **Settings → Users**. Invite people you trust to edit workflows and use shared connections. Review [what is stored and sent](SECURITY.md#who-to-trust) before adding provider keys.

The clips below show an earlier version of first sign-in. In **0.1.0-rc.4**, [set up the administrator privately](docs/install.md#first-account) before signing in. [Review the upgrade procedure](docs/install.md#upgrading-older-accounts) if you have an existing installation.

## Deployment

| Goal | Start here |
| --- | --- |
| Host a workspace in your Railway account | [Deploy on Railway](#deploy-on-railway) |
| Start with Docker and a recent Compose plugin | [Prebuilt image](#use-a-prebuilt-image) |
| Run on your computer with Git, Python and Docker | [Local CLI](#run-locally-with-the-cli) or [Docker Compose](#start-in-docker) |
| Manage start, setup, encrypted backup and upgrades | [CLI and Homebrew](docs/install.md) |
| Develop on the host | [Native dependencies](docs/deployment.md#native-installation) |
| Run on a server you control | [VM and Docker](docs/deployment.md) or [Railway, Render and Azure](docs/hosting.md) |

Builds download public dependencies. After setup, core workflows and local search can run offline. Connecting external tools, models or identity providers can send selected data to those services. Hosting providers may charge for storage, compute and network use.

### Deploy on Railway

Open the [ModuleX template](https://railway.com/new/template/modulex), sign in to Railway and choose your workspace. Review the hosting costs before confirming. The template creates one service with HTTPS and a 5 GiB volume.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/railway.webp">
  <img src="docs/media/railway.gif" alt="Opening Deploy on Railway from the ModuleX website, checking a running service with the Railway CLI and opening its first account form.">
</picture>

The 30-second recording shows the template and a check of an already running service. Check the deployed revision. For a fresh installation, set the administrator credentials privately in Railway, sign in and remove the temporary variables. [Follow the setup and backup steps](docs/hosting.md#deploy-from-the-browser).

Our test deployment passed its HTTPS health check in about 3 minutes 29 seconds. Build times vary.

<details>
<summary>Watch the deployment start from the Railway CLI (13 seconds)</summary>

You can also launch the template with `railway deploy -t modulex`. We ran this command from a signed-in Railway CLI linked to an empty project. Skip this step if you already deployed in the browser.

![Opening the template on the ModuleX website and submitting the deployment from the Railway CLI.](docs/media/railway-deploy.gif)

</details>

### Use a prebuilt image

The [public image](https://github.com/ModuleXAI/modulex/pkgs/container/modulex) supports Linux AMD64 and ARM64. For a new workspace with a recent Docker Compose plugin, run this in a clean directory. If Compose asks for confirmation, check the local port and approve the download. ModuleX starts with persistent storage on this computer.

```sh
docker compose -p modulex -f oci://ghcr.io/modulexai/modulex:compose-0.1.0-rc.4 up -d --wait
```

Create the administrator in a private terminal, then [sign in](http://localhost:8080).

```sh
docker compose -p modulex -f oci://ghcr.io/modulexai/modulex:compose-0.1.0-rc.4 exec modulex py/.venv/bin/python -B deploy/admin.py
```

See the [Compose guide](docs/install.md#compose-package) for details. If your Compose plugin lacks OCI support, download the pinned `compose.yaml` from the [release](https://github.com/ModuleXAI/modulex/releases/tag/v0.1.0-rc.4).

To download just the image, use `docker pull ghcr.io/modulexai/modulex:latest`. The `latest` tag tracks the newest published preview. The [portable CLI](docs/install.md#portable-cli), [Homebrew formula](docs/install.md#homebrew) and Compose package pin a specific image digest. Pick one installation method per workspace.

### Run locally with the CLI

Install Git, Python 3.11 or newer and Docker with Compose 2.20 or newer. Start Docker, then use the [ModuleX CLI](docs/install.md) included in the repository.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/local-cli.webp">
  <img src="docs/media/local-cli.gif" alt="Cloning ModuleX, starting a local workspace, watching the service logs, checking its health and opening the setup page in a browser.">
</picture>

The 46-second recording uses cached Docker layers. A first build can take several minutes. The lower terminal pane shows optional startup logs.

#### Get the source

```sh
git clone --depth 1 https://github.com/ModuleXAI/modulex.git
cd modulex
```

For existing installations, read the [upgrade notes](docs/deployment.md#existing-installations) before starting from a new checkout.

#### Quick start

```sh
./bin/modulex start
./bin/modulex status
./bin/modulex setup
./bin/modulex open
```

Run setup once in a **private terminal**. Enter your administrator email and a unique password at the hidden prompts. [Sign in and manage access](docs/install.md#first-account) at the address printed by the CLI.

**Port 8080 busy?** The recording uses `./bin/modulex start --project demo --port 8091` for a separate workspace. Add `--project demo` to each subsequent command, including `./bin/modulex setup --project demo`, and open [localhost on port 8091](http://localhost:8091).

### Start in Docker

Install Docker with Compose v2. From this directory, run

```sh
docker compose up --build -d --wait
docker compose exec modulex py/.venv/bin/python -B deploy/admin.py
```

The first build downloads dependencies, toolchains, a multilingual embedding model and two Code interpreters. Run the last command in a private terminal to create the administrator. Open [localhost on port 8080](http://localhost:8080) and sign in. To invite a teammate, select their workspaces in **Settings → Users** and share the single-use link privately. No email service is required.

One container serves the web interface, API, collaboration service and worker. It also runs PostgreSQL with pgvector and Valkey. The Compose port is restricted to this computer. The named volume stores application data and private installation keys. Never share the volume or use `docker compose down -v` on an installation you want to keep.

```sh
docker compose stop
docker compose start
```

### Start without Docker

On macOS or Linux, [install the local dependencies](docs/deployment.md#native-installation). Then run

```sh
python3 deploy/native.py prepare
python3 deploy/native.py up
py/.venv/bin/python -B deploy/admin.py --native
```

Use the hidden terminal prompts and sign in at [localhost on port 8080](http://localhost:8080). Run `python3 deploy/native.py status` to check readiness or `python3 deploy/native.py stop` to shut down. Docker and native installations use separate data and keys. Stop one before using the other on the same port.

## Try it without a provider

1. Open Canvas and create a workflow. Connect Start to a Response node, give it a short response and run it. Inspect the result in the run history.
2. Open KB, create a knowledge base and upload a text file. Wait for indexing and search for a related phrase. Embeddings and vector search run locally.
3. To use Assistant or Composer, open Tools and add a model credential. You can use a [local model endpoint](docs/deployment.md#local-models) or your own provider account. The selected model receives the data you send it.

## Chat and workflow runs

[Watch one continuous session from Chat to Canvas (MP4, 38 seconds)](docs/media/chat-to-canvas.mp4)

**Can we ship mobile 2.8?** Chat searches the team's knowledge base and shows the three documents behind the answer. In this example, iOS passes all three checks. Android has an open priority-one bug and falls below the target for crash-free sessions. [Read the answer](docs/media/release-chat.webp)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/release-chat.webp">
  <img src="docs/media/chat.gif" alt="Asking about mobile 2.8 in Chat. ModuleX finds the beta report, checklist and rollout playbook, then displays a comparison of iOS and Android.">
</picture>

**Run the same checks on every build.** A JavaScript function checks the metrics. An If / Else node chooses a response. Select a run to inspect the inputs, follow the highlighted path and see why iOS qualified for a 10% rollout. [Inspect the result](docs/media/mobile-release.webp)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/mobile-release.webp">
  <img src="docs/media/workflow.gif" alt="Reviewing the release rule, entering the iOS metrics, running the workflow and opening the successful run to compare its inputs and output.">
</picture>

We recorded these examples in ModuleX at normal speed with sample data. A local test endpoint supplied the model replies. ModuleX searched the documents, applied the prompt edit and ran the release checks. The feedback workflow stayed in draft and sent nothing to external tools.

## Choose a deployment

You can run ModuleX for yourself or your team without setting up Projects. Use [Projects](docs/projects.md) when another app needs an API for selected workflows or assistants. Its users can keep signing in to that app. You control the addresses, authentication and data on your installation.

| Goal | Instructions |
| --- | --- |
| Use the prebuilt image or manage a local workspace | [Install and upgrade](docs/install.md) |
| Host on Railway | [Install one service with persistent storage](docs/hosting.md#railway) |
| Host on Render | [Blueprint and setup](docs/hosting.md#render) · [Deploy to Render](https://render.com/deploy?repo=https://github.com/ModuleXAI/modulex) |
| Host on Azure Container Apps | [Azure Developer CLI and Bicep](docs/hosting.md#azure-container-apps) |
| Run on macOS or Linux without Docker | [Native setup](docs/deployment.md#native-installation) |
| Change ports, connect providers or use a VM | [Deployment guide](docs/deployment.md) |
| Run one stateless app container with your own PostgreSQL | [Container Apps and managed PostgreSQL](docs/container-apps.md) |
| Back up the installation or reset a password | [Recovery guide](docs/recovery.md) |
| Connect your app to a workflow or assistant, or publish MCP tools | [Projects and MCP](docs/projects.md) |

## How the repository is organized

| Directory | Contents |
| --- | --- |
| `web/` | Next.js, React, visual canvas, local account screens and server routes |
| `py/` | FastAPI, workflow engine, Assistant, Composer, credentials, schedules and document ingestion |
| `py/integrations/` | Tool implementations and provider manifests bundled from source |
| `realtime/` | Socket.IO workspace collaboration |
| `deploy/` | Container supervisor, local launcher and maintenance utilities |
| `tests/` | Disposable installation tests with a local model fixture |

Read the [architecture decisions](docs/decisions.md), [security model](SECURITY.md), [contribution guide](CONTRIBUTING.md) and [release checklist](docs/release.md).

## License

ModuleX contributions are released under the [MIT license](LICENSE). The existing web client retains its [Apache 2.0 license](web/LICENSE) and [notice](web/NOTICE). See [third-party material](THIRD_PARTY.md) for asset and dependency terms.
