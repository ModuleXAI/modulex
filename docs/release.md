# Private release review

This checklist covers a private release candidate. Publication of the repository, archives, screenshots and images remains a separate owner decision. Do not publish while the [asset register](../THIRD_PARTY.md) has unresolved distribution rights.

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

## Private test release

The owner approved a private GitHub test release and private Container Registry package. This channel has no automatic push, schedule, public distribution or hosting deployment. The [workflow](../.github/workflows/private-release.yml) is restricted to the canonical private repository and main branch. It uses a pinned checkout action, read-only repository access and package write permission. It never runs downloaded images. For background see [manual dispatch](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow) and [GitHub Container Registry permissions](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).

1. Confirm private visibility and absence of a conflicting package or tag. Set the numbered release candidate in [VERSION](../VERSION) and update the templates and examples. Finish source, licensing and residual-risk review for this private scope. Commit and push only the reviewed files. Record the full revision before generating the formula.
2. From the exact commit, build both Linux architectures with the version and revision labels. Save the images under the tags expected by [the release tool](../distribution/release.py). Use a builder capable of running the target CPU. Use fresh native builders when possible.

   ```sh
   version="$(cat VERSION)"
   revision="$(git rev-parse HEAD)"
   review="$(mktemp -d)"
   umask 077
   for arch in amd64 arm64; do
     image="modulex:$version-$arch"
     file="modulex-$version-linux-$arch"
     docker buildx build --platform "linux/$arch" --provenance=false --load \
       --build-arg "MODULEX_VERSION=$version" --build-arg "MODULEX_REVISION=$revision" \
       -t "$image" .
     docker image save -o "$review/$file.tar" "$image"
     python3 tests/image_review.py "$review/$file.tar"
     syft "docker-archive:$review/$file.tar" --source-name "modulex-linux-$arch" \
       --source-version "$version" -o "cyclonedx-json=$review/$file.cdx.json"
   done
   ```

3. Review both saved archives and inventories for local metadata, secrets, notices and vulnerability findings as above. Verify installed images, private operator setup, [hosted contracts](hosting.md#local-validation), backups and CLI recovery. Run `python3 tests/distribution.py`, `python3 tests/cli_install.py modulex:local` and `actionlint`. Confirm access to the original reviewed bytes and compute both SHA-256 values before uploading them.
4. On the private repository, create a prerelease for `v$version` targeting the exact reviewed commit. Attach the two image archives and CycloneDX inventories. Keep the candidate marked as being assembled until the remaining assets have been verified. Never replace a published release with unrelated bytes.
5. Manually run **Publish reviewed private images** on main with the two independently computed archive checksums. The job verifies the private repository, exact package and organization IDs, checks the release commit and labels, pushes both architectures and verifies each remote config against the original archive. If the package API returns a repository, it must match. GitHub can omit that field. After a tooling fix, the tagged commit can precede main only by changes to distribution tools, tests, documentation, formulae and workflows. Any application change requires a new candidate. The job publishes the [Compose package](https://docs.docker.com/compose/how-tos/oci-artifact/) under a separate tag on the same private package. No floating latest tag is created. Record the printed `MODULEX_IMAGE` digest and verify anonymous access remains blocked.
6. Run `python3 distribution/release.py assets "$review/launchers" "$digest"` with the index digest starting with `sha256:`. Test the generated CLI and formula with the real digest. Copy the generated `modulex.rb` into `Formula/` in a follow-up tap commit. The formula pins the launcher archive hash, which is known only after the image is stored.
7. Place the three generated files beside the two reviewed images and inventories. Run `python3 distribution/release.py checksums "$review"`. Attach the CLI archive, formula, Compose file and SHA256SUMS. Verify the downloaded bytes against the manifest and the source revision. Confirm the private prerelease state, private package linkage, platform digests and clean checkout. Never attach scanner reports, operator configuration, build logs or database state.
8. Run [Verify private distribution](../.github/workflows/verify-private.yml) on main with the metadata-only option off. This read-only job pulls each platform manifest and verifies the OCI Compose file without executing the image. Use the metadata-only option to check identity and visibility during a partial upload.
## Independent publication candidate

Keep the existing development repository, old tags, CI logs and container package private. Build the publication candidate from a reviewed tree in a new, empty directory. Use `git archive` or an export of the reviewed index. Initialize a fresh main branch with the project identity. Do not copy an existing `.git` directory or use an object store linked to the development repository. Never merge its history into the publication candidate.

Before connecting a remote, record `git rev-parse 'HEAD^{tree}'` in the reviewed checkout. In the new checkout run the following checks using that tree ID.

```sh
python3 -B tests/public_history.py "$reviewed_tree"
python3 -B tests/public_assets.py
gitleaks git --redact=100 --log-opts=--all .
gitleaks dir --redact=100 .
```

- Verify [licenses and trademark terms](../THIRD_PARTY.md), contributor rights and all assets. Inspect the actual static responses. Review the complete history, including authors, email addresses, tags and any unreachable objects.
- Recheck the private email route with the owner. Before opening contributions, require review of workflow, identity, deployment and storage changes. Configure branch rules for the three [read-only checks](../.github/workflows/checks.yml). Enable and verify [private reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository), dependency alerts and [push protection](https://docs.github.com/en/code-security/concepts/secret-security/push-protection) where supported.
- Obtain separate owner approval for any repository name change, public visibility, release or registry update. [Changing repository visibility](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) also affects Actions history. Check [package access](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility) independently.
- Keep the private workflows restricted. Use fresh release metadata and a separate package for a future public channel. Build again from the final public revision. Verify provenance, signatures or attestations, CLI hashes and cross-platform inventories. Recheck README links, anonymous clone, install, backup and restore in a clean account before advertising downloads.
