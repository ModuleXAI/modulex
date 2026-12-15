<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/modulex-text-logo-light.svg">
    <img src="web/public/modulex-text-logo.svg" alt="ModuleX" width="232">
  </picture>
</p>

# ModuleX

ModuleX is a **free, open-source AI workspace you host**. Build visual workflows, ask questions about your documents and connect your own models and tools. Accounts and data live on your installation. ModuleX runs no central service and charges no subscription. Your providers and hosting may charge for usage.

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/modulex)

[Run locally](#quick-start) · [Railway walkthrough](#deploy-on-railway) · [Chat and workflow runs](#chat-and-workflow-runs) · [Contribute](CONTRIBUTING.md)

![ModuleX Canvas with a feedback summary, an AI router, three destinations and a Composer conversation editing the prompt](docs/media/feedback-triage.webp)

**Where should a customer report go?** In this example, Composer edits the prompt to keep the exact error message. The draft routes bugs to Linear, outages to Slack and other feedback to a Notion backlog.

**Preview release.** Build from the current source for local use or [install on Railway](docs/hosting.md#railway). Neither path needs access to the private container registry. Review [what changed](CHANGELOG.md) and the [security policy](SECURITY.md) before deploying.

**Invite only trusted administrators.** Invited members can create workflows and use shared connections. Use a separate installation for people who should not have this access. Review [what is stored and sent](SECURITY.md#who-to-trust) before adding real provider keys.

## Choose an installation

| Goal | Start here |
| --- | --- |
| Run on your computer with Git, Python and Docker | [Quick start](#quick-start) or [Docker Compose](#start-in-docker) |
| Host a workspace in your Railway account | [Deploy on Railway](https://railway.com/new/template/modulex) and [create the first account](docs/hosting.md#railway) |
| Manage start, setup, encrypted backup and upgrades | [CLI and Homebrew](docs/install.md) |
| Develop on the host | [Native dependencies](docs/deployment.md#native-installation) |
| Run on a server you control | [VM and Docker](docs/deployment.md) or [Railway, Render and Azure](docs/hosting.md) |

Builds download public dependencies. After setup, core workflows and local search can run offline. Connecting external tools, models or identity providers can send selected data to those services. Hosting providers may charge for storage, compute and network use.

## Deploy on Railway

Select **Deploy on Railway** above or on the ModuleX website. Sign in to Railway, choose your workspace and review the [template](https://railway.com/deploy/modulex) before you confirm. Railway bills for hosting. The template includes one service, HTTPS and a 5 GiB volume.

<details>
<summary>Watch the 16.5-second walkthrough from the deploy button to first setup</summary>

![The ModuleX website opens the Railway template. A time-compressed deployment timeline leads to the first account form.](docs/media/railway.gif)

In this test, the HTTPS health check passed **3 minutes 51 seconds** after the template request. Build times vary. The walkthrough omits private account screens and compresses the wait.

</details>

Once the service is healthy, open its HTTPS address. Use the generated setup code from Railway to [create the first account and enable backups](docs/hosting.md#railway). Keep the code private.

## Get the source

```sh
git clone https://github.com/ModuleXAI/modulex.git
cd modulex
```

For existing installations, read the [upgrade notes](docs/deployment.md#existing-installations) before starting from a new checkout.

## Quick start

For a new installation with Docker, Compose and Python 3.11 or newer, use the [launcher](docs/install.md) in this checkout.

```sh
./bin/modulex start
./bin/modulex setup
```

Open [localhost on port 8080](http://localhost:8080) and claim the first account. The first start builds the checkout. To skip the build, use [Homebrew](docs/install.md#homebrew), the [portable CLI](docs/install.md#portable-cli) or the following one-command installation after [signing in to the private registry](docs/install.md#requirements).

```sh
docker compose -p modulex -f oci://ghcr.io/modulexai/modulex:compose-0.1.0-rc.2 up -d --wait
```

Read the [first-account instructions for Compose](docs/install.md#compose-package). Pick one installation method per workspace. The test release includes [downloadable images](docs/install.md#load-an-archive) for Linux AMD64 and ARM64.

For Homebrew, run `./distribution/install-homebrew.sh` from a trusted main checkout with GitHub CLI access. Then use `modulex doctor`, `modulex start` and `modulex setup`. See the [installation instructions](docs/install.md#homebrew) for registry access and offline images.

## Start in Docker

Install Docker with Compose v2. From this directory, run

```sh
docker compose up --build -d --wait
docker compose exec -T modulex cat /data/private/SETUP_TOKEN
```

The first build downloads dependencies, toolchains, a multilingual embedding model and two Code interpreters. Read the setup code in a private terminal. Open [localhost on port 8080](http://localhost:8080), enter the code and create the owner account with a password of at least 12 characters. The code works only before the first account exists. Invite others from workspace settings. No email service is required.

One container serves the web interface, API, collaboration service and worker. It also runs PostgreSQL with pgvector and Valkey. The Compose port is restricted to this computer. The named volume stores application data and private installation keys. Never share the volume or use `docker compose down -v` on an installation you want to keep.

```sh
docker compose stop
docker compose start
```

## Start without Docker

On macOS or Linux, [install the local dependencies](docs/deployment.md#native-installation). Then run

```sh
python3 deploy/native.py prepare
python3 deploy/native.py up
cat "${MODULEX_HOME:-$HOME/.local/share/modulex}/data/private/SETUP_TOKEN"
```

Use the same browser setup as Docker. Run `python3 deploy/native.py status` to check readiness or `python3 deploy/native.py stop` to shut down. Docker and native installations use separate data and keys. Stop one before using the other on the same port.

## Try it without a provider

1. Open Canvas and create a workflow. Connect Start to a Response node, give it a short response and run it. Inspect the result in the run history.
2. Open KB, create a knowledge base and upload a text file. Wait for indexing and search for a related phrase. Embeddings and vector search run locally.
3. To use Assistant or Composer, open Tools and add a model credential. You can use a [local model endpoint](docs/deployment.md#local-models) or your own provider account. The selected model receives the data you send it.

## Chat and workflow runs

**Can we ship mobile 2.8?** Chat searches the team's knowledge base and shows the three documents behind the answer. In this example, iOS passes all three checks. Android has an open priority-one bug and falls below the target for crash-free sessions.

![Chat comparing iOS and Android against the release checklist, with the beta report, checklist and rollout playbook listed as sources](docs/media/release-chat.webp)

**Run the same checks on every build.** A JavaScript function checks the metrics. An If / Else node chooses a response. Select a run to inspect the inputs, follow the highlighted path and see why iOS qualified for a 10% rollout.

![Canvas showing a successful iOS test run, the branch it followed and the recommendation to monitor the first 10% for two hours](docs/media/mobile-release.webp)

These screenshots come from a disposable ModuleX installation with sample data. A local test endpoint supplied the example model replies. ModuleX performed the document search, prompt edit and release checks. The demo sent no messages to external tools.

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
