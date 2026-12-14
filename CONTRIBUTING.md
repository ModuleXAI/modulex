# Contributing to ModuleX

Read the [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md) before contributing. Keep this checkout, the build outputs and any screenshots private until the [release review](docs/release.md) is complete.

## Before making a change

1. Describe the user problem and the smallest change that addresses it. Check the [design decisions](docs/decisions.md) for self-hosting, credential ownership and interface constraints.
2. Use a disposable installation. Keep personal keys, production data, exported workflows and deployment files outside the repository. Use generated test data and reserved example domains.
3. Keep changes focused. Keep existing component styling, accessibility, keyboard navigation and light, dark and midnight themes. Preserve API contracts for stored graphs. Document migrations and rollback steps.
4. Use local assets by default. Explain any new network request, what triggers it, what data it sends and how the operator controls it. Use the existing credential service and test with an isolated substitute endpoint.
5. Discuss incompatible schema changes, new external dependencies, changes to authentication or model routing and changes to distribution terms before merging. Record accepted decisions in English.

For a security concern follow [private reporting](SECURITY.md#report-a-concern-privately). Keep discussions respectful, critique the work and avoid personal information. A maintainer should review changes involving credentials, permissions, storage, migrations or executable content. Contributors must have the right to submit their changes under the applicable [licenses](THIRD_PARTY.md).

## Developer setup

Use Python 3.12, uv, Node.js 22, npm, Bun and Valkey. Use a clean shell without production credentials. Run these examples from the repository root. Locked installations are intentional. Update a lockfile with its owning package manager when a dependency changes.

```sh
(cd py && uv sync --frozen --extra test --no-install-project --python 3.12)
(cd web && bun install --frozen-lockfile --ignore-scripts)
(cd realtime && npm ci --ignore-scripts --no-fund --no-audit)
```

For a complete environment, follow [native setup](docs/deployment.md#native-installation) or build the [Docker service](docs/deployment.md#docker-installation). Keep runtime data outside this directory. Stop native mode before rebuilding the same checkout. The [package of integrations](py/integrations/pyproject.toml) installs from the working tree. Update its manifests and action implementations together.

## Fast checks

Run with a local `valkey-server` on your executable search path. A fixture starts a private cache on a temporary Unix socket. Use the interpreters from a prepared installation, or download the pinned versions once.

```sh
export MODULEX_WASI_DIR="${MODULEX_HOME:-$HOME/.local/share/modulex}/runtime/wasi"
test -f "$MODULEX_WASI_DIR/qjs.wasm" || python3 deploy/download_wasi.py "$MODULEX_WASI_DIR"
(cd py && .venv/bin/python -m pytest tests/unit --tb=short)
(cd realtime && npm run typecheck && npm test)
(cd web && bun run typecheck && bun test && bun run lint --max-warnings 171)
python3 -B tests/public_assets.py
python3 -B tests/distribution.py
```

The [read-only checks](.github/workflows/checks.yml) run on pull requests and main. They also verify lockfiles and build the clients. Keep private credentials and publishing permissions out of these jobs. The current lint ceiling tracks existing warnings. Fix warnings in changed code, lower the ceiling as the backlog shrinks and check for skipped tests. Add a regression test for behavioral changes. Use the [installation tests](docs/release.md#installation-tests) for changes that cross services. A passing type check cannot verify browser behavior, credential isolation or a database upgrade.

## Prepare a change for review

Stage only intended source files. Run `git diff --cached --check` and `python3 tests/source_review.py`. Review both the diff and a redacted secret scan. Keep the review results outside the checkout. Include a description, the checks run, any unavailable services, data compatibility and operator instructions. Never include raw request captures, account identifiers, tokens or private logs.

Use MIT for first-party community contributions and retain the terms of existing sources. Preserve notices in the web client and mark modified original files. Keep third-party artwork and dependency records up to date. No contribution or release step requires a ModuleX account.
