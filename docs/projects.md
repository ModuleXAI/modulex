# Projects and MCP

A Project exposes individual endpoints to callers who carry a signed identity. An MCP server exposes a selected set of tools to an MCP client. Both are hosted by your installation. Start by deploying a workflow with a simple Response and no sensitive inputs. Check its results in Canvas.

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
2. Keep the issuer `https://localhost`, paste the public key URI and enter a unique audience such as `example-workflow`. The local verifier checks the ES256 signature and requires the audience. The issuer is an identifier. Verifying this local key requires no network request.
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

Use an HTTPS application backend to issue short-lived tokens to authenticated users. Keep signing keys out of browser code. For a remote identity provider, verify the expected issuer, audience and allowed algorithms. A remote key set can require outbound HTTPS access. Restrict browser origins to the intended clients.

For project subdomains configure `PROJECTS_BASE_DOMAIN` in the service environment, for example `projects.example.org`. Provision matching wildcard DNS and TLS at your ingress. Preserve the original Host and restrict these hosts to `/api/v1/`. Use a separate hostname for the main UI and never share its session cookies with project hosts. The default for public installations is no project base domain. Changing a setting cannot provision a DNS record or certificate. Any custom-domain verification and binding must be operated by you.

## Publish tools over MCP

1. In **Settings → MCP**, select **New MCP server**. Give each consuming application its own key.
2. Select only the deployed workflows and built-in tools that client should use. Review file access, workflow side effects and the credentials those workflows can invoke.
3. Save the initial key in the client's secret store when it is shown. Copy the displayed server URL. It ends in `/backend/mcp/serve/<server-id>` on the installation's origin.
4. Configure the client for Streamable HTTP with a Bearer authorization header. Keep keys out of URLs and shared configuration. A client on a different computer needs a reachable, authenticated HTTPS deployment.
5. Connect and inspect the tools list before authorizing actions. Revoke a key in Settings when access ends. Rotate by creating and verifying a replacement, then revoking the old one.

The [disposable integration test](../tests/services.py) exercises project identity, MCP discovery, tool execution and revocation without third-party accounts.
