# Projects and MCP

Projects are optional. Imagine a help center that sends a signed-in customer's question to a workflow. A Project gives that app an API for the workflow. The customer keeps using the help center's login and needs no ModuleX account. The same installation hosts the editor and the project API on separate addresses.

| Goal | What to set up |
| --- | --- |
| Run ModuleX for yourself or a team on a laptop, VM or container host | Use the [regular installation](deployment.md). Leave project settings unset. |
| Trigger a workflow from your own server or a webhook | Use an appropriately scoped workspace API key or webhook. Keep keys on the server. |
| Let your app call selected workflows or assistants on behalf of individual users | Create a Project and add endpoints. Your app or identity provider issues signed user tokens. |
| Make selected tools available to an MCP client | Use an [MCP server](#publish-tools-over-mcp). |

For the first test, deploy a workflow with a simple Response and no sensitive inputs. Check its results in Canvas.

## A local Project

### 1. Create a signer

Keep the private signing key with the application that issues identities. This example runs a short-lived helper with the network disabled. Run it from a POSIX shell under your own account. Use a new directory for each project.

```sh
export SIGNER_HOME="$HOME/.config/example-project"
mkdir -p -m 700 "$SIGNER_HOME"
project_key() {
  docker run --rm --pull=never --network=none --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$SIGNER_HOME,dst=/out" \
    --entrypoint /opt/modulex/py/.venv/bin/python \
    modulex-community:local /opt/modulex/deploy/project_key.py "$@"
}
project_key init /out/issuer.pem
```

For a [native installation](deployment.md#native-installation) use the prepared Python environment instead.

```sh
export SIGNER_HOME="$HOME/.config/example-project"
mkdir -p -m 700 "$SIGNER_HOME"
py/.venv/bin/python deploy/project_key.py init "$SIGNER_HOME/issuer.pem"
```

Both helpers print the public key URI. The private file stays in the directory you created. Use `public` in place of `init` to recover the public URI later. Protect the private key with filesystem permissions and encrypted storage. Keep it outside the source tree and the running ModuleX service.

### 2. Configure the endpoint

1. Open **Projects → New project**. Choose a name and slug, then select **Local public key**.
2. Paste the public key URI and enter a unique audience such as `example-workflow`. **Issuer and clock settings** defaults to `https://localhost` as the issuer identifier. The local verifier checks the ES256 signature and audience without a network request.
3. Add a workflow endpoint named `example`. Select the deployed workflow. A live endpoint follows the current deployment. Choose a pinned deployment if updates should be deliberate. Grant only the credentials required by that endpoint.
4. Copy the generated base URL. The project hostname is a separate routing boundary. The standard endpoint path is `/api/v1/example`.

### 3. Issue a short-lived token

Use the same shell as step 1. The helper creates a new file with owner-only permissions. It refuses to overwrite a file. Use opaque user IDs. Tokens are signed and their claims are readable by the holder.

```sh
project_key issue /out/issuer.pem --subject demo-user \
  --audience example-workflow --output /out/request.token
```

For native mode run

```sh
py/.venv/bin/python deploy/project_key.py issue "$SIGNER_HOME/issuer.pem" \
  --subject demo-user --audience example-workflow --output "$SIGNER_HOME/request.token"
```

### 4. Make a request

Within five minutes, run the example below on the installation host with Python 3. Paste the project's generated local base URL at the prompt. This example connects directly to loopback, preserves the project hostname, avoids proxies and redirects and only prints the HTTP status. It expects an endpoint with no required inputs. It removes the demonstration token after reading it.

```sh
python3 -c '
import http.client, os, pathlib, re, urllib.parse
url = urllib.parse.urlsplit(input("Local project base URL: ").strip())
if (url.scheme != "http" or not re.fullmatch(r"[a-z0-9-]+\.localhost(:[0-9]+)?", url.netloc)
        or url.path not in ("", "/") or url.query or url.fragment):
    raise SystemExit("Use the generated local project URL")
file = pathlib.Path(os.environ["SIGNER_HOME"]) / "request.token"
token = file.read_text().strip()
file.unlink()
conn = http.client.HTTPConnection("127.0.0.1", url.port or 80, timeout=60)
conn.request("POST", "/api/v1/example", "{}", headers={
    "Host": url.netloc, "Content-Type": "application/json", "Authorization": "Bearer " + token
})
print("Status", conn.getresponse().status)
conn.close()
'
```

A successful request returns 200. Check the project's execution history. For a 401, check the audience, issuer, clock, public key and token expiry. For a 404, check the host, endpoint name and enabled deployment.

## Remote Projects

The workspace and its API endpoints run in one container. `PUBLIC_URL` is the workspace address. On a remote installation that has no project domain, you can still prepare Projects and endpoints. They have no callable address until you configure one. A workspace on a platform-provided URL needs no additional domain for normal use.

### Serve project subdomains

1. Choose a dedicated domain you control, such as `projects.example.org`. In the service environment set `PROJECTS_BASE_DOMAIN=projects.example.org` without a scheme or port. Keep `PUBLIC_URL` set to the workspace URL, for example `https://workspace.example.org`. With Compose, set those variables in the shell and run `docker compose up -d --wait`. On a container host, update the app environment and restart using the [single-instance procedure](container-apps.md#operate-a-single-instance).
2. Open **Projects → Settings & Domain** for the project and copy the generated base URL. The generated label can differ from the project slug. Configure DNS and HTTPS for that exact hostname, or for `*.projects.example.org` where supported. The hosting provider or reverse proxy must accept the host and forward it to this installation. See [Azure custom domains](https://learn.microsoft.com/en-us/azure/container-apps/custom-domains-certificates) or [Railway domains](https://docs.railway.com/networking/domains) for platform settings.
3. Preserve the original Host header. Restrict project hosts to `/api/v1/`. Keep workspace cookies scoped to the workspace host. Setting an environment variable does not create DNS records or certificates.
4. Choose **Local public key** to verify your app's tokens on the server, or select your identity provider. Issue short-lived tokens only to authenticated users. Keep private signing keys out of browser code. Match issuer and audience to the project. A remote key set can require outbound HTTPS access. For browser clients, allow only the intended origins in **Settings & Domain**.
5. Test a signed request at the project URL and verify its workflow result in **Logs**. Exclude tokens, request headers and payloads from ingress logs.

### Optional custom hostname

Use this advanced option for a separate hostname such as `api.example.net`. Skip it when the generated subdomain is sufficient. This workflow requires a direct CNAME and an ownership TXT record. Use a subdomain outside the generated project namespace and distinct from the workspace host.

1. Set both `PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET` to your ingress hostname and `PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID` to its public verification value. Use only values intended for DNS publication. Restart the service with these settings. Leaving them unset hides this option.
2. In **Settings & Domain**, enter the hostname, select **Verify**, and publish the displayed CNAME and TXT records. Select **Verify** again after propagation. A successful check sets the state to **Verifying**. This records DNS verification only.
3. Bind that hostname to your ingress, configure HTTPS and verify the certificate. Confirm that you trust the project to serve the hostname. Obtain the project ID from `/projects/<project-id>` in the workspace. Then run the following command from the operator console. Replace both sample values.

   ```sh
   docker compose exec -T modulex py/.venv/bin/python deploy/project_domain.py PROJECT_ID api.example.net
   ```

   In a running container shell, run `py/.venv/bin/python deploy/project_domain.py PROJECT_ID api.example.net` from `/opt/modulex`. The command rechecks DNS, then activates only that verified project and hostname. The operator is responsible for the certificate and its renewal. There is no hosted provisioning job.
4. Reload the project, allow up to 30 seconds for routing caches to refresh and test a signed request over HTTPS. To disconnect, remove the custom domain in **Settings & Domain** and remove its ingress binding and DNS records.

## Publish tools over MCP

1. In **Settings → MCP**, select **New MCP server**. Give each consuming application its own key.
2. Select only the deployed workflows and built-in tools that client should use. Review file access, workflow side effects and the credentials those workflows can invoke.
3. Save the initial key in the client's secret store when it is shown. Copy the displayed server URL. It ends in `/backend/mcp/serve/<server-id>` on the installation's origin.
4. Configure the client for Streamable HTTP with a Bearer authorization header. Keep keys out of URLs and shared configuration. A client on a different computer needs a reachable, authenticated HTTPS deployment.
5. Connect and inspect the tools list before authorizing actions. Revoke a key in Settings when access ends. Rotate by creating and verifying a replacement, then revoking the old one.

The [disposable integration test](../tests/services.py) exercises project identity, MCP discovery, tool execution and revocation without third-party accounts.
