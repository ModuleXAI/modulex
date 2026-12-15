# Security policy

## Report a concern privately

Email [contact@modulex.dev](mailto:contact@modulex.dev) with the subject **ModuleX security report**. For a highly sensitive report, request a secure exchange method first. Keep the initial message free of secrets. Do not open a public issue, discussion or pull request. Where GitHub shows **Report a vulnerability** in the Security tab, you can also use [private reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability).

Include the affected revision or image digest, operating system, installation mode, expected behavior, observed impact and a minimal reproduction using synthetic data on your own isolated test instance. Omit production URLs, identifiers, credentials, request captures, screenshots of real workspaces, logs and backups. Never post a suspected vulnerability or a real key in a public issue.

## Supported versions

| Version | Security maintenance |
| --- | --- |
| Current `main` and latest reviewed 0.1 release candidate | Report privately. Fixes land on main before a replacement candidate. |
| Earlier candidates and unversioned images | Superseded. Back up and upgrade before inviting others. |
| Stable releases | No stable version has been published. |

Review the [release notes](CHANGELOG.md) before upgrading. Use a verified replacement image or a clean build. A code update cannot remove copies of a file already present in Git history, downloaded packages, browser caches or backups. Keep previous test downloads and credentials private.

## Older test builds

Upgrade before entering real account data. In earlier builds, submitting a sign-in or registration form before client scripts loaded could include the fields in a local URL. If you saw this behavior or suspect exposure, change that password anywhere it was reused, revoke affected sessions and invitations and replace any unused exposed setup code. Restrict access to browser history, proxy logs and monitoring systems. Follow your incident retention procedures and avoid copying sensitive URLs into reports. The new controls keep the server-rendered fields disabled and use same-origin POST for all three account flows.

## Who to trust

- The operator controls the host, image, database, volume and installation keys. Anyone with operating system or Docker administration rights can access sensitive data. Use a dedicated account, encrypted disks and private backups. Keep the laptop and VM patched.
- The installation administrator creates workspaces, invites users and changes assignments. Invite only trusted collaborators. Users can author workflows and use shared connections in their workspaces. There is no read-only invitation role. Give mutually untrusted users separate installations.
- An application, project or MCP client can invoke the operations granted to it. Outputs can disclose data from credentials or tools it is allowed to use. Give each consumer a separate key and the smallest required set of workflows and tools. Use restricted provider accounts.
- A workflow, retrieved document or model response can contain untrusted instructions. Review generated workflows before deployment, especially tool parameters, outbound requests, webhook triggers, scheduled jobs and operations with side effects. A real test run can change external systems.

## Protect the installation

**Hosted installs.** Treat the provider dashboard, registry and orchestrator as privileged. The [hosting templates](docs/hosting.md) require a stable HTTPS domain and persistent storage. Limit access to service variables, secret mounts, backups, deployment history and platform logs. Prefer private terminal setup. Remove temporary administrator variables after sign-in. Keep credentials out of builds, repository files, issue reports, URLs and logs. Restrict ingress separately if even the sign-in page must stay private.

**Software updates.** Verify [release checksums](docs/install.md#load-an-archive), the selected architecture and the publisher before importing archives. Keep a separate encrypted backup before changing versions. The [public image workflow](.github/workflows/publish-images.yml) checks the source revision and archive hashes before publishing. Use a pinned digest for repeatable deployments. The `latest` tag can move between preview builds.

**Setup and sessions.** The operator creates one administrator privately. Web registration requires a single-use invitation matching the email address. Share links privately. They expire after 24 hours. There is no independent mailbox verification. The browser clears the invitation fragment and submits its value in the request body. The database stores its digest. The local login uses Argon2id password hashes. The browser receives an HttpOnly, SameSite=Lax session cookie with a seven-day lifetime. HTTPS origins also set Secure. Session records hold digests. Logout and [password reset](docs/recovery.md#lost-account-password) invalidate sessions. Login, invitations and administrative recovery do not depend on email delivery.

**Revoking access.** The server checks current workspace membership on requests and rechecks realtime sessions on incoming messages and at five-second intervals. Removing the final workspace or disabling an account invalidates sessions and revokes personal API keys. Removing one workspace revokes keys scoped to it. Review separate integration credentials, scheduled jobs, running work and previously exported data when offboarding someone.

**Browser.** The [Next.js request proxy](web/proxy.ts) creates a fresh nonce for scripts on each dynamic page. The browser connects to this installation for HTTP and WebSocket calls. Opening a video result can contact the embedded video service. The interface needs inline styles. Test file editing, streaming and themes when changing the [content security policy](https://nextjs.org/docs/app/guides/content-security-policy). Never cache authenticated pages at a shared proxy.

**Secrets.** Installations generate independent random keys. Provider credentials use authenticated encryption with per-credential key derivation. This protects stored credential values while the master key remains private. The running backend can decrypt authorized credentials. Database records, documents, prompts, workflow inputs, outputs and history can contain plain user content. Keep passwords and tokens in credential fields. Do not put them in chat, source, node text, URLs, shared shell history or example files. Keep encryption keys with their matching data when restoring. See [OWASP secrets management](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html).

**Network.** Compose publishes one loopback port. The native launcher binds locally and runs under your account. For a VM, keep the default binding, terminate TLS at a trusted proxy, set the exact `PUBLIC_URL`, preserve Host, limit inbound traffic and disable sensitive request logging. Prefer a private network. The bundled proxy listens on plain HTTP within its network boundary. Protect the service network and avoid untrusted containers on the same network. Never publish PostgreSQL, Valkey or the internal service ports. Never give workflows access to Docker administration.

**Outbound access.** After the build, core workflows and local document search need no internet access. Selected integrations, identity providers, remote JWKS, hosted model inference and optional hosted Code execution can contact external services. Data can leave the installation through these features. Apply outbound firewall restrictions, including restrictions on cloud metadata, internal networks and control planes. The HTTP node's destination checks do not cover every SDK, database driver or third-party tool. Review the installation-wide allowlist and model endpoints before enabling them. Avoid machine credentials with broad privileges.

**Code nodes.** The default Python and JavaScript interpreters run as WebAssembly guests in a separate process with memory, time, computation and byte limits. Guests receive explicit inputs. Avoid supplying secrets. Keep the interpreter, standard library and Wasmtime versions current. Disable Code with `MODULEX_CODE_PROVIDER=disabled` if it is unnecessary. Read the [execution limits](docs/deployment.md#workflows-and-integrations) before enabling a remote execution provider.

**Files.** Workspace and knowledge objects use separate storage. A signed, time-limited upload authorization binds staged bytes to the caller, workspace, purpose and size. An interrupted upload can remain until its authorization expires and cleanup succeeds. Authenticated downloads check the current workspace and a live metadata record. Treat file contents as untrusted. Preview restrictions do not scan documents for malware. Archiving a record does not guarantee physical erasure. Remember storage snapshots and backups when handling a deletion request.

**OAuth.** A connection must return to the signed-in browser that started the authorization. The installation stores encrypted, state-bound data in Valkey for at most five minutes, consumes it once and checks that the active user still administers the workspace. The external provider sees its own client ID and callback address. Clear pending authorization by waiting for expiry or restarting the installation.

## Diagnostics and incident response

The launchers set `ORT_DISABLE_TELEMETRY=1` before ONNX Runtime initializes. This also covers its import check during the image build. The [runtime privacy guide](https://github.com/microsoft/onnxruntime/blob/v1.32.0/docs/Privacy.md#disabling-telemetry) explains why a later API call would be insufficient. The offline installation test checks for device and event cache files after document indexing and retrieval.

The packaged launcher emits fixed lifecycle messages. It suppresses child process output and disables proxy and API access logs. Workspace history and the audit view are application data. They have separate access controls and can identify activity. External proxies, cloud services, database tools, debugging builds and browser developer tools can collect additional data. Limit retention and review those settings before exposing any service. Follow [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html).

If exposure is suspected, isolate the installation, pause external work and preserve access-restricted evidence. Revoke affected provider, project, MCP and application credentials at their issuers. Invalidate sessions and review workspace members. Treat access to the volume or installation settings as possible exposure of all recoverable credentials. Coordinate a clean recovery and re-entry of affected secrets. Replacing the encryption key in place can destroy access to stored credentials.

Use the [release checklist](docs/release.md) before redistribution. Automated checks have limited coverage. A clean scan alone cannot establish that an application is secure.
