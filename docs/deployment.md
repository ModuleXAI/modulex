# Run your own ModuleX

Choose one installation mode. Each installation has its own owner, workspace data and private keys. No ModuleX account, server or data migration is required. Keep the source checkout separate from the data directory and backup destination.

| Mode | Services you supply | Durable state |
| --- | --- | --- |
| [CLI, Homebrew or prebuilt Compose](install.md) | Local Docker engine and Compose | Named volume at `/data` |
| [Railway or Render](hosting.md) | Hosted Docker service, stable HTTPS domain and persistent disk | One volume at `/data` |
| [Azure template](hosting.md#azure-container-apps) | Your Azure subscription | Private managed PostgreSQL and operator keys |
| [Docker on a computer or VM](#docker-installation) | Docker Engine with Compose v2 | Named volume at `/data` |
| [Native installation](#native-installation) | Local executables on your PATH | `$MODULEX_HOME/data` |
| [Container Apps or another replaceable host](container-apps.md) | Container runtime, TLS PostgreSQL and a secret store | PostgreSQL and a separate private settings file |

## Docker installation

Start with 4 CPU cores, 6 GiB of RAM for a build and at least 20 GiB of free disk space for the build cache, image and initial data. A small installation tested on an ARM64 Mac used about 2 GiB at peak during an offline workflow and indexing run. Leave headroom. Large files, models, code and concurrent workloads can use more. Size any chat model server separately.

Run these commands in the repository root.

```sh
docker compose up --build -d --wait
docker compose ps
docker compose exec modulex py/.venv/bin/python -B deploy/admin.py
```

Run the last command in a trusted terminal. Enter the administrator email and a unique password of 12 to 512 characters. Open [http://localhost:8080](http://localhost:8080) and sign in. Only the installation administrator can [invite users and assign workspaces](install.md#manage-users).

Compose publishes only `127.0.0.1:8080`. Use the hostname in `PUBLIC_URL` when opening the browser. For another local port, set the variable consistently for the project.

```sh
export MODULEX_PORT=8090
docker compose up -d --wait
```

The local address becomes `http://localhost:8090`. To stop and restart the existing container, use `docker compose stop` and `docker compose start`. An upgrade or configuration change needs `docker compose up -d --wait`. Add `--build` after changing source. Keep the Compose project name stable so the same volume is selected. Back up the installation before upgrading. Removing the data volume deletes the database, keys and uploaded files.

Use a recent Docker Engine with BuildKit and Compose v2. The first build fetches the pinned Dockerfile frontend, public packages and verified assets. For a disconnected machine, build on a trusted machine with the target CPU architecture, export with `docker image save`, transfer the private archive over a trusted channel, verify its checksum, load with `docker image load` and run `docker compose up --no-build -d --wait` with the same Compose file. Never ship a populated volume with the image.

## Existing installations

Review [administrator selection on upgrade](install.md#upgrading-older-accounts) before changing the running version. Keep a private shell available if there are multiple owners.

A fresh checkout uses the directory name `modulex`. Changing a Compose project name can select a new, empty volume. Before upgrading, back up the installation, check the existing project with `docker compose ls` and stop the old instance. Keep the same project name for every Compose command. For example, if the existing project is `modulex-community`, run `export COMPOSE_PROJECT_NAME=modulex-community` in the new checkout before starting it. Compare the resolved volume name in `docker compose config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["volumes"]["modulex-data"]["name"])'` with `docker volume ls`. Keep the original volume and installation keys together.

Native installations use `~/.local/share/modulex` by default. If this directory is absent and `~/.local/share/modulex-community` exists, the launcher keeps using the older directory. To select it explicitly, set `MODULEX_HOME` to that path before running any commands, including backup and restore. Keep the same setting in any existing launchers. When both directories exist, the new path has priority unless you set `MODULEX_HOME`.

## Native installation

Use an unprivileged account on macOS or Linux. These versions match the build environment.

| Component | Requirements |
| --- | --- |
| Python and packages | Python 3.12, uv 0.7.11 |
| Web and realtime | Node.js 22, npm and Bun 1.2.16 |
| Storage | PostgreSQL 15 server, `pg_config`, `initdb`, `psql`, pgvector and pg_trgm installed for that server |
| Coordination and ingress | `valkey-server` and `nginx` |
| Backup | [age](https://github.com/FiloSottile/age) on the host |

Install executables from trusted packages. Check that `pg_config --sharedir` points at the matching server installation. The launcher starts its own processes on loopback with dedicated data. No global PostgreSQL or Valkey service is required. Use local storage with POSIX file locks.

```sh
export MODULEX_HOME="${MODULEX_HOME:-$HOME/.local/share/modulex}"  # For a new installation
python3 deploy/native.py prepare
python3 deploy/native.py up
python3 deploy/native.py status
py/.venv/bin/python -B deploy/admin.py --native
```

Enter the administrator credentials privately in the terminal and sign in at the same URL as Docker. The `up` command starts ModuleX in the background and waits for it to become ready. It does not install a startup service. Use `python3 deploy/native.py stop` for a clean shutdown. The launcher controls only this installation over a private Unix socket. For troubleshooting, use `python3 deploy/native.py start` to see foreground startup stages and press Ctrl+C to stop it.

Use the same `MODULEX_HOME` for all commands. It defaults to `~/.local/share/modulex`. You may place trusted runtime executables in `$MODULEX_HOME/tools/bin` for this installation alone. Keep that directory, its parent and the installation home owned by your account and protected from writes by other users. Wait for all processes to exit before backing up or preparing an upgrade. Keep `MODULEX_HOME` outside the repository. `runtime/` holds reproducible assets, while `data/` is unique to the installation. Native processes share your operating system account. Use a dedicated account on shared machines.

## Local models

Document search works without a chat provider or a model download at runtime. Assistant, Composer and model nodes require an inference endpoint. For a local endpoint supporting the [OpenAI-compatible protocol](https://docs.ollama.com/api/openai-compatibility), start your model server, load a model with tool calling support and use its exact identifier.

```sh
export LOCAL_MODEL_ID='replace-with-installed-model-name'
export LOCAL_MODEL_BASE_URL='http://host.docker.internal:11434/v1'
docker compose up -d --wait
```

In native mode use `http://127.0.0.1:11434/v1` and restart the launcher. On Linux Docker Engine, a host gateway mapping may be required. Add `extra_hosts: ["host.docker.internal:host-gateway"]` to the `modulex` service in a private Compose override. The model server must accept connections from that gateway. Restrict its listening address and firewall accordingly. A network-disabled container cannot reach a separate model server.

Open **Tools → Add credential → Local model**. Enter the server's token. For Ollama without authentication, enter `ollama`. Then select the local model and credential in the model picker. Check that your model supports the tool calls and context size your workflow needs. A model used through a third party can send that party prompts, files, retrieved text and tool results.

For a cloud model, create a credential for that provider in Tools. The provider check reads its model list where supported. For an alternate HTTPS endpoint, set `MODULEX_MODEL_BASE_URLS` to a comma-separated list of exact entries such as `openai=https://models.example.org/v1,anthropic=https://gateway.example.org`. Use the matching address in the credential form. Supported keys are `openai`, `anthropic`, `gemini` and `xai`. Include `/v1beta` for the Gemini-compatible API. Only approve endpoints you trust to receive keys. A compatible provider must implement the selected provider's model IDs and API.

## Workflows and integrations

The local Code node supports Python and JavaScript. Use named inputs, then return a final expression. Python can also assign `result`. The runtime includes the WASI-compatible Python standard library and QuickJS. Native packages, npm modules, arbitrary network connections, host paths and injected credentials are unavailable in local Code. A guest has 128 MiB of linear memory, 8 MiB of input, 1 MiB of combined output and a 30-second default timeout with a 120-second maximum. A separate computation budget can stop expensive code sooner. Use a workflow HTTP node for external requests. Set `MODULEX_CODE_PROVIDER=disabled` to disable Code.

HTTP nodes, webhooks and MCP clients reject private destinations by default. For a trusted internal service, narrowly scope `HTTP_EGRESS_ALLOWLIST` to a hostname or a specific address. This makes those destinations available to workflow authors across the installation. Avoid broad subnets. The operator's local model selection does not grant workflow HTTP access to the model network. Apply independent network egress controls to the container. Third-party SDKs and direct database connectors can use their own transports.

For OAuth, register your own application with the provider. Complete consent in the browser session that started it within five minutes. Start over after a denial or an expired request. Register the exact callback `PUBLIC_URL/backend/credentials/oauth2/callback` with the actual origin substituted. For example, `http://localhost:8080/backend/credentials/oauth2/callback` is the default. Use the provider's client credentials in the form where supported. To supply installation-wide OAuth clients or the optional E2B API key, create a private file outside the repository. The helper prompts without echoing values.

```sh
mkdir -p -m 700 "$HOME/.config/modulex"
python3 deploy/provider_config.py "$HOME/.config/modulex/providers.json" github gmail
```

For native mode, export `MODULEX_PROVIDER_CONFIG` with the absolute filename before starting. For Docker, add a local `compose.override.yaml` file with the following service configuration. Keep the actual secret file outside the checkout.

```yaml
services:
  modulex:
    environment:
      MODULEX_PROVIDER_CONFIG: /opt/modulex/private/providers.json
    volumes:
      - ${HOME}/.config/modulex/providers.json:/opt/modulex/private/providers.json:ro
```

If an operator chooses hosted E2B execution, add `e2b` to the helper's provider list and explicitly set `MODULEX_CODE_PROVIDER=e2b`. This sends code and input data to a third party. Guest internet access there is disabled by default. Only enable `E2B_ALLOW_NETWORK=true` through the service environment after reviewing the data policy. No hosted account is necessary for local Code.

## Database connectors and Obsidian

The PostgreSQL and MySQL tools connect to the database chosen in Tools. The connection test opens and closes a real driver connection. Use a dedicated, least-privilege account and the server name on the certificate. Leave SSL Mode blank or use `verify`. The only exception is an explicit `disabled` on `127.0.0.1` or `::1`. Inside Docker that address belongs to the container. Keep the application's own database and installation keys private.

The Obsidian connector uses the HTTPS plugin at `https://127.0.0.1:27124` by default. Set `MODULEX_OBSIDIAN_URL` to approve a different exact HTTPS address. In native mode, export `MODULEX_CONNECTOR_CA_FILE` with the path to a trusted PEM certificate bundle if a connector needs a private certificate authority. Include only public trust certificates. The same trust store applies to the PostgreSQL, MySQL and Obsidian tools. The deployment database has its [own certificate configuration](container-apps.md).

For Docker put the following in `compose.override.yaml`, adapting the address and file path to your installation. Combine entries under a single `services.modulex` block if you already use a provider file.

```yaml
services:
  modulex:
    environment:
      MODULEX_OBSIDIAN_URL: https://notes.example.org:27124
      MODULEX_CONNECTOR_CA_FILE: /opt/modulex/private/connector-ca.pem
    volumes:
      - ${HOME}/.config/modulex/connector-ca.pem:/opt/modulex/private/connector-ca.pem:ro
```

## Resource limits

Resource controls belong to the installation operator. To set a limit, export a positive integer before starting native mode or add it under `services.modulex.environment` in a local Compose override. Recreate the service after a configuration change.

| Variable | Default and scope |
| --- | --- |
| `MAX_WORKSPACE_MEMBERS` | No configured member cap. The workspace owner counts as a member. |
| `MAX_PROJECTS`, `MAX_KNOWLEDGE_BASES` | No configured cap per workspace |
| `MAX_STORAGE_BYTES` | No configured storage budget. Monitor the underlying disk and database. |
| `MAX_FILE_SIZE_BYTES` | 52,428,800 bytes. Use a smaller value to lower the upload limit. |
| `API_REQUESTS_PER_MINUTE`, `RUNS_PER_MINUTE` | 1,000 API requests and 120 synchronous runs per minute. Individual endpoints can impose additional limits. |

## VM with HTTPS

Keep the default loopback publication. Put a TLS reverse proxy on the VM and set `PUBLIC_URL=https://workflows.example.org` for the actual domain. Forward the original Host, preserve WebSocket upgrades for `/socket.io/`, allow streaming responses and set request body and timeout limits that fit your workload. Disable logging of query strings, bodies, authorization and cookies at the outer proxy as well. Expose only TLS and restricted administration ports. A deployment on a public network requires its own DNS, certificate, patching and access policy.

The [nginx example](https.conf) belongs in your existing `http` block. Replace both occurrences of the hostname and supply your full certificate chain and private key through protected files on the VM. Keep the certificate key out of this checkout. The example handles the main installation. Additional Project hostnames need separate [DNS and proxy rules](projects.md). Check [nginx TLS configuration](https://nginx.org/en/docs/http/ngx_http_ssl_module.html) and [WebSocket forwarding](https://nginx.org/en/docs/http/websocket.html) when adapting another reverse proxy.

```sh
export PUBLIC_URL=https://workflows.example.org
docker compose up -d --wait
nginx -t
```

Use your actual domain in place of `workflows.example.org`. Apply the proxy configuration using your normal service manager after syntax validation. Verify the public hostname, certificate chain, secure session cookie and live connections before inviting anyone. The inner proxy sees the outer proxy's network address. Apply client-specific request limits at the trusted outer boundary. Exclude private values from its diagnostics and any upstream monitoring.

The health endpoint is `GET /backend/system/health` on the configured hostname. Docker's health check also checks the realtime service and web listener. Inspect `docker compose ps` and the fixed lifecycle messages from `docker compose logs --tail=30 modulex` if startup fails. Check the configured origin, available memory, disk space, private settings and volume ownership. Stop on a key mismatch. [Recover the matching data and keys](recovery.md) before restarting.
