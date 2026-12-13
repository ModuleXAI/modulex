<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/modulex-text-logo-light.svg">
    <img src="web/public/modulex-text-logo.svg" alt="ModuleX" width="232">
  </picture>
</p>

# ModuleX

Build visual workflows, connect your own models and tools, search documents, and collaborate in a workspace you run. ModuleX has no subscription, credit balance, hosted account or central service. The software is free. Your providers and infrastructure may have their own costs.

**Private release candidate.** The [asset register](THIRD_PARTY.md) lists items that still need redistribution clearance. Keep this checkout and its images private until that review is complete.

## Get the source

```sh
git clone https://github.com/ModuleXAI/modulex.git
cd modulex
```

For existing installations, read the [upgrade notes](docs/deployment.md#existing-installations) before starting from a new checkout.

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

## Choose a deployment

You can run ModuleX for yourself or your team without setting up Projects. Use [Projects](docs/projects.md) when another app needs an API for selected workflows or assistants. Its users can keep signing in to that app. You control the addresses, authentication and data on your installation.

| Goal | Instructions |
| --- | --- |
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
