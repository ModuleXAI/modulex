# Replaceable containers and managed PostgreSQL

For a VM or laptop, start with [one Docker container and one persistent volume](deployment.md). This guide covers hosts that replace the container's filesystem. Use the [public ModuleX image](install.md#requirements) with your own secret store, hostname with TLS and dedicated PostgreSQL database. ModuleX operates none of these services.

The same image runs one web client, API, worker, realtime process, local vector encoder, ephemeral Valkey and ingress. The bundled database stays off. The operator's database stores application tables, schedules, workflow history, vectors and file bytes. A private settings file supplies the connection and installation keys on each start. Losing this file can make credentials unrecoverable.

## Decide whether your app needs a Project

For a team workspace on a container host such as Azure Container Apps or Railway, configure the workspace URL, ingress and persistent storage. Leave all `PROJECTS_*` variables unset. The workspace runs without a project domain or external sign-in provider.

For an app whose users call workflows or assistants, use [remote Projects](projects.md#remote-projects). Keep the workspace address in `PUBLIC_URL`. Arrange separate project hostnames and forward them to the same container. These addresses require explicit routing and TLS on your hosting platform. The Azure example below uses private ingress. Choose a route reachable by the calling app if you add project endpoints.

## Prepare a new installation

1. Provision an empty PostgreSQL database. The tested major version is 15. Give it a dedicated login role that owns this database, can create schema objects and has no cluster administration privileges. Use a direct connection that preserves sessions. The lease and job notifications require persistent sessions. Avoid transaction pooling.
2. As a database administrator, enable the following extensions in that database. Managed services may require an extension allowlist. Verify that the application role can use both extensions and the `public` schema.

   ```sql
   CREATE EXTENSION IF NOT EXISTS vector;
   CREATE EXTENSION IF NOT EXISTS pg_trgm;
   ```

3. Restrict access to the deployment network. Configure TLS and use the database hostname in the certificate. For private certificate authorities mount the PEM trust bundle and set `MODULEX_CA_FILE` to its absolute path in the container. Server identity verification stays enabled.
4. On a trusted computer, generate the settings once. The helper reads the password with echo disabled and refuses to overwrite a file. The destination must be outside the checkout.

   ```sh
   mkdir -p -m 700 "$HOME/.config/modulex"
   python3 deploy/postgres_config.py "$HOME/.config/modulex/settings.json"
   ```

5. Use the full JSON file as one secret. Keep an encrypted recovery copy separately. Rotate database credentials by updating only the connection fields. Preserve every generated installation key. The server compares a digest stored in the database at startup. Unrelated keys or a preexisting installation without a matching record are rejected.

## Try this mode with Docker

Use a fresh installation and an unused port. Use an empty disposable data directory. The default Compose volume for a bundled installation must remain separate.

```sh
docker run --name modulex-external --detach --pull=never \
  --security-opt no-new-privileges:true \
  --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add SETUID \
  --cap-add SETGID --cap-add FOWNER --cap-add KILL \
  -p 127.0.0.1:8092:8080 -e PUBLIC_URL=http://localhost:8092 \
  -e MODULEX_DATABASE_CONFIG=/opt/modulex/private/settings.json \
  --mount "type=bind,src=$HOME/.config/modulex/settings.json,dst=/opt/modulex/private/settings.json,readonly" \
  modulex:local
docker inspect --format '{{.State.Health.Status}}' modulex-external
```

Once healthy, create the administrator in a private terminal with `docker exec -it modulex-external /opt/modulex/py/.venv/bin/python -B /opt/modulex/deploy/admin.py`. Sign in at `http://localhost:8092`. Stop with `docker stop -t 60 modulex-external`. For an existing installation back up the database and private settings before replacing the container.

## Azure Container Apps

For a new environment use the [Azure Developer CLI and Bicep guide](hosting.md#azure-container-apps). It provisions the network, database and app together. The manual example below is for an existing environment where the operator already supplies these resources.

This is an operator deployment example. Local tests exercise the replaceable application against a separate TLS database. They do not provision Azure resources. The cloud account, registry, networking and costs belong to the operator. Verify image and asset rights before transferring an image to any registry.

Use a [Linux AMD64 image](https://learn.microsoft.com/en-us/azure/container-apps/containers) built from the reviewed revision. Pin the image by digest. Public GHCR pulls require no registry credentials. Scope the managed identity to the secrets it needs. Ensure the environment allows the startup identity to create private directories and drop privileges for the service processes. Keep the container filesystem writable for temporary data. Never mount the Docker socket or grant privileged mode.

Create a secret named `modulex-installation` using a protected secret reference. Prefer [Key Vault references and selected secret files](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets). Keep secret values out of source, command arguments, deployment logs and templates. Mount only the required settings file below the image's root-only private directory. If a separate provider configuration is needed, use another named secret and `MODULEX_PROVIDER_CONFIG`.

The following fragment belongs under `properties` of an existing Container App definition. Merge it with the operator's secret references, registry, identity, environment and domain bindings. Replace the digest and origin placeholders. The example assumes internal access and operator-managed TLS. Adapt resources to your plan and measured demand.

```yaml
configuration:
  activeRevisionsMode: Multiple
  ingress:
    external: false
    allowInsecure: false
    targetPort: 8080
    transport: auto
template:
  scale:
    minReplicas: 1
    maxReplicas: 1
  volumes:
    - name: installation
      storageType: Secret
      secrets:
        - secretRef: modulex-installation
          path: settings.json
  containers:
    - name: modulex
      image: ghcr.io/modulexai/modulex@sha256:replace-with-reviewed-digest
      resources:
        cpu: 2
        memory: 4Gi
      env:
        - name: PUBLIC_URL
          value: https://workflows.example.org
        - name: MODULEX_DATABASE_CONFIG
          value: /opt/modulex/private/instance/settings.json
      volumeMounts:
        - volumeName: installation
          mountPath: /opt/modulex/private/instance
      probes:
        - type: Startup
          tcpSocket:
            port: 8080
          periodSeconds: 5
          failureThreshold: 60
        - type: Readiness
          tcpSocket:
            port: 8080
          periodSeconds: 10
          failureThreshold: 3
        - type: Liveness
          tcpSocket:
            port: 8080
          periodSeconds: 30
          failureThreshold: 3
```

Use the [Container Apps schema](https://learn.microsoft.com/en-us/azure/templates/microsoft.app/containerapps) and [probe settings](https://learn.microsoft.com/en-us/azure/container-apps/health-probes) for the target environment. The proxy starts only after internal services pass their startup checks. A TCP probe avoids a host mismatch. Monitor `GET /backend/system/health` on the actual HTTPS hostname as well. Verify streaming, request timeouts, upload limits and WebSocket support at every proxy.

## Operate a single instance

- Keep [minimum and maximum replicas](https://learn.microsoft.com/en-us/azure/container-apps/scale-app) at one. Scaling to zero pauses background work. One replica per revision can still produce two processes during rollout.
- In [multiple revision mode](https://learn.microsoft.com/en-us/azure/container-apps/revisions), use a maintenance window. Stop incoming work, take a verified backup, deactivate the old revision and wait for it to stop. Then start the replacement, route all traffic to it and keep older revisions inactive. There is downtime. A second process cannot acquire the same database lease.
- Use a trusted operator console to retrieve the initial owner code privately. Verify origin, login, credentials, document search, workflow execution, realtime collaboration and schedules after deployment. Replacing the container should preserve the owner, files and workflow history.
- Monitor PostgreSQL capacity, connection counts, backups, storage growth from file bodies and available CPU and memory. Restrict access to platform logs and disable sensitive request logging at proxies and in database diagnostics. Keep private data out of health checks.
- Follow [external database recovery](recovery.md#external-postgresql) for a rollback. Restore matching data and keys together. Moving a bundled installation into this mode needs an explicit file and database migration. Changing the connection variable alone cannot migrate existing files.
