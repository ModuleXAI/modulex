# ModuleX release review

The source and GHCR package are public. Each new release still requires a maintainer to review and publish the candidate. Do not publish while the [asset register](../THIRD_PARTY.md) has unresolved distribution rights.

## Review the source

1. Record the revision and intended platforms in a private review note. Confirm the entire reachable history belongs to this repository. Review staged files, commit authors, branch names, tags, submodules, remote URLs and large objects. Avoid personal email addresses and workspace paths in public metadata.
2. Use [the contribution guide](../CONTRIBUTING.md) for unit tests, type checks and lint. Check the index after staging the intended files.

   ```sh
   git diff --cached --check
   python3 tests/source_review.py
   ```

3. Review a clean checkout of the exact revision. Scan both its contents and all history. Example commands using [Gitleaks](https://github.com/gitleaks/gitleaks) after the first commit follow. Configure the shell to stop on errors. Use a private directory for any reports.

   ```sh
   gitleaks git --redact=100 --log-opts=--all .
   gitleaks dir --redact=100 .
   ```

   The directory scan belongs in a clean source snapshot without dependencies, caches or generated files. Also review text, examples, SVG metadata, raster images, static configuration, copied test data and source maps manually. If a real secret appears, stop distribution, revoke it and review its history privately before starting again.

4. Check lockfiles and compiler inputs. Run `bun audit` in `web/`, `npm audit` in `realtime/` and `tests/` and [pip-audit](https://github.com/pypa/pip-audit) on the installed Python packages. Registry checks can send package names and versions externally. Review local packages, compiled components, editor assets, model files and native libraries separately.
5. Verify origin, licensing, notices, vulnerability status and hashes for every copied component. Resolve all findings or record an owner-approved exception with impact, mitigations and a review date. Confirm a private security reporting channel, supported versions and an update process. Read the [security model](../SECURITY.md).

## Installation tests

Run on disposable infrastructure with no production configuration. Use one suite at a time on smaller machines. The first build and browser installation download public components.

```sh
docker compose build
sh tests/offline.sh
sh tests/admin_access.sh
python3 tests/managed_postgres.py
py/.venv/bin/python tests/recovery.py
```

The [offline test](../tests/offline.sh) uses a new anonymous volume with networking disabled. It exercises credentials, local model requests, workflows, code execution, schedules, files, multilingual retrieval, MCP, projects, authentication and restart. The [external database test](../tests/managed_postgres.py) uses an isolated Docker network, a disposable TLS database and replacement containers. A successful test here covers the application contract. Test a target platform's ingress, secret mounts and storage separately before relying on it.

The [recovery test](../tests/recovery.py) uses temporary age keys and new Compose project names. Install `age` and `age-keygen` on the host and use the Python environment from the contribution guide. It verifies that active, nonempty and truncated recovery scenarios fail safely, then checks the restored account.

After [native preparation](deployment.md#native-installation), check native recovery, collaboration and a browser session.

```sh
py/.venv/bin/python tests/native_lifecycle.py
py/.venv/bin/python tests/native_install.py
py/.venv/bin/python tests/recovery.py --native
(cd tests && npm ci --ignore-scripts --no-audit && npx --no-install playwright-core install chromium)
py/.venv/bin/python tests/browser_install.py
py/.venv/bin/python tests/browser_install.py --docker
py/.venv/bin/python tests/https_install.py
```

Set `CHROMIUM_EXECUTABLE_PATH` to a compatible local Chromium executable to skip the browser download. The browser edits imported LLM and Agent prompts, checks their saved form after reload, then runs the deployment and verifies the inputs seen by the local provider. The Docker browser run uses the same assertions with a fresh Compose project, an in-container model fixture and a disposable data volume. Each native suite allocates a new data directory. The collaboration and offline fixtures use loopback port 18093 inside their respective environments. Tests use synthetic accounts and a substitute model endpoint. They never require a real provider key.

The [HTTPS test](../tests/https_install.py) uses the [VM proxy example](https.conf) with a temporary signing authority, loopback ports and a fresh container. It requires nginx with TLS support on the host and the web dependencies for the realtime client. Only the test processes trust the temporary authority. The test covers browser redirects, cookie attributes, file and workflow operations and two authenticated users collaborating over a secure WebSocket.

Check the setup, visible workflows, keyboard navigation and original light, dark and midnight themes. Review [the browser test](../tests/browser.mjs) for coverage. Verify the browser uses the installation origin during core flows. Review content security policy, file previews, authentication, revocation, concurrent access and the absence of sensitive output in application and outer proxy logs. Use explicit operator approval and a dedicated test account before testing any real external provider.

## Inspect the actual image

Build for each intended CPU separately. Include a build from a source archive extracted with `umask 077`. Check that the unprivileged service account can read its application files and cannot modify them. The [Dockerfile](../Dockerfile) sets [COPY permissions](https://docs.docker.com/reference/dockerfile/#copy---chmod) for checked-in sources. This does not change the permissions of the checkout, installation volume or mounted secrets. Inspect all layers for files that might have been deleted later in a build. Review image history, labels, source locations and environment defaults. Store digests, private reports and inventories outside the checkout.

```sh
umask 077
review=$(mktemp -d)
docker image save -o "$review/modulex.tar" modulex:local
python3 tests/image_review.py "$review/modulex.tar"
syft "docker-archive:$review/modulex.tar" -o "cyclonedx-json=$review/sbom.json"
trivy image --input "$review/modulex.tar" --scanners vuln --format json --output "$review/findings.json"
trivy image --input "$review/modulex.tar" --scanners secret --format json --output "$review/secrets.json"
shasum -a 256 "$review/modulex.tar"
```

Keep scanner output private. Secret scanner reports can contain matching text even in a false alarm. Check the rule, location and context without copying sensitive values into the review note. The [layer check](../tests/image_review.py) validates the runtime environment, inspects earlier layers for unexpected paths or local state, checks available content digests and verifies the presence of notices. It does not replace a secret scan.

Use an up-to-date advisory database. [Syft](https://github.com/anchore/syft) and [Trivy](https://trivy.dev/) have different package coverage. Confirm versions of binaries compiled from source against their upstream advisories. Review severity, available fixes, exposure, compensating controls and omissions. Never label an image vulnerability-free on the strength of an automated scan.

## Decide whether to distribute

Record test platforms, residual risks, attribution, restore evidence, checksums and compatibility in the private review note. Verify a fresh import of the exact image without network access. Check the [backup and rollback procedure](recovery.md) using a separate destination. Never distribute a data volume, signing identity, setup code, recipient identity, local override or provider settings.

Obtain the owner's decision for the exact material and visibility before making the repository public, publishing a container or sharing binaries. Update the local candidate statements only after all release conditions are resolved.

## Public image release

The build and publication workflows run on the canonical main branch. A build never has package write permission. Pull requests cannot trigger publication. Keep the historical private workflows restricted to private repositories.

1. Choose a fresh preview version in [VERSION](../VERSION). Match the Azure image default, check the Dockerfiles and review the changelog. A version change on main starts [Build and review ModuleX images](../.github/workflows/build-images.yml). Dispatch it on main to rebuild after a fix.
2. Wait for the main checks and both native Linux jobs. Each job checks all saved layers, scans with Trivy and exercises the CLI on a disposable installation, including backup and restore. Any high or critical finding or unrecognized secret match stops the build. The [secret check](../distribution/verify_scan.py) verifies exact file hashes, rule IDs and line numbers for reviewed SDK documentation. Inspect other advisories before promotion. Release artifacts expire after three days.
3. Download both artifacts from that successful run into a fresh directory. Compare their hashes against the job logs, inspect the CycloneDX inventories, verify the labeled revision and test the saved images. Keep raw findings outside the repository and release.

```sh
version=$(cat VERSION)
review=$(mktemp -d)
gh run download "$RUN_ID" --pattern 'modulex-*' --dir "$review"
shasum -a 256 "$review"/modulex-*/*.tar "$review"/modulex-*/*.cdx.json
```

4. Dispatch [Publish verified public images](../.github/workflows/publish-images.yml) on main with the build run ID and both reviewed tar SHA-256 values. The job verifies the package, build source, current application inputs, labels and manifest contents. It publishes the numbered platform index, its pinned Compose package and the moving `latest` tag. Repeat attempts verify existing version tags. Only promote a new version if all three references and the GitHub attestation can be verified. Never replace the contents of a released version.
5. Compare the printed index digest with an anonymous pull and the Compose configuration. Verify the attestation against the publishing workflow and check the build revision on each platform. Generate the launcher and formula from the reviewed source. Supply the complete `sha256:…` index digest.

```sh
gh attestation verify "oci://ghcr.io/modulexai/modulex@$DIGEST" --repo ModuleXAI/modulex --signer-workflow ModuleXAI/modulex/.github/workflows/publish-images.yml
python3 distribution/release.py assets "$review/assets" "$DIGEST"
cp "$review"/modulex-*/*.tar "$review"/modulex-*/*.cdx.json "$review/assets/"
python3 distribution/release.py checksums "$review/assets"
```

6. Create the prerelease for `v$version` at the exact build commit. Attach the eight files from `assets/` and verify the public downloads. Commit the generated `modulex.rb` to [Formula](../Formula/), update installation examples and test anonymous installation from a clean terminal. Keep backups and setup codes private.

## Private test release

The first two candidates were built before the repository opened. Their historical workflows reject public repositories. The image archives and matching GHCR tags are now publicly accessible. Use the current [installation guide](install.md) for new deployments.

## Independent publication candidate

The original isolation review used a separate clean export. The owner subsequently released the existing source history. Use an independent export for a new distribution when its history needs separate review.

```sh
python3 -B tests/public_history.py "$reviewed_tree"
python3 -B tests/public_assets.py
gitleaks git --redact=100 --log-opts=--all .
gitleaks dir --redact=100 .
```

- Verify [licenses and trademark terms](../THIRD_PARTY.md), contributor rights and all assets. Inspect the actual static responses. Review the complete history, including authors, email addresses, tags and any unreachable objects.
- Recheck the private email route with the owner. Before opening contributions, require review of workflow, identity, deployment and storage changes. Configure branch rules for the three [read-only checks](../.github/workflows/checks.yml). Enable and verify [private reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository), dependency alerts and [push protection](https://docs.github.com/en/code-security/concepts/secret-security/push-protection) where supported.
- Obtain separate owner approval for any repository name change, public visibility, release or registry update. [Changing repository visibility](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) also affects Actions history. Check [package access](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility) independently.
- Keep the private workflows restricted. Build from the reviewed public revision. Verify provenance, signatures or attestations, CLI hashes and cross-platform inventories. Recheck README links, anonymous clone, install, backup and restore in a clean account before advertising downloads.
