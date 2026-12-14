# Install ModuleX

Choose one method for a given installation. All Docker methods run the UI, API, workers, collaboration, PostgreSQL with pgvector and Valkey in **one Linux container**. You supply the machine and any model credentials. The initial download or build needs internet access. The core workspace runs locally.

Build from the [public source](#source) or [deploy on Railway](hosting.md#railway) without signing in to GHCR. The [release page](https://github.com/ModuleXAI/modulex/releases/tag/v0.1.0-rc.2) contains the CLI, Compose file, image archives, inventories and SHA-256 checksums. Use a trusted checkout and private operator terminal. Prebuilt images pulled from GHCR require registry access.

| Situation | Start here |
| --- | --- |
| You have the repository and want to build locally | [Source](#source) |
| You have private registry access and want a single command | [Compose package](#compose-package) |
| You use Homebrew on macOS or Linux | [Homebrew](#homebrew) |
| You want the CLI without Homebrew or a local build | [Portable CLI](#portable-cli) |
| You have GitHub repository access without registry access | [Load an archive](#load-an-archive) |
| You want a hosted instance on your own account | [Railway, Render or Azure](hosting.md) |
| You want to avoid Docker entirely | [Native setup for contributors](deployment.md#native-installation) |

**Existing users** should [identify their volume](deployment.md#existing-installations) first. Reusing a service name with a different Compose file can replace its container. Changing the project name can silently select empty storage. Never use `down -v` to update a live installation.

## Requirements

Use Docker with Linux containers on AMD64 or ARM64. The CLI needs Docker Compose 2.20 or newer and Python 3.11 or newer. Use a recent Docker Compose release with OCI support for the registry-hosted Compose file. Test that `docker compose publish --help` is available. [age](https://age-encryption.org/) and `age-keygen` are required for encrypted backup and recovery. Homebrew installs Python and age. Install and start your preferred Docker engine separately.

For a private registry pull, sign in to GitHub Container Registry with your GitHub username and a [classic token with read:packages](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry). Use a credential store and the password prompt. Never include the token in a command, Compose file or support message.

```sh
docker login ghcr.io
```

A registry credential downloads the software. Enter model provider keys only in the local workspace's credential manager. No ModuleX account is required.

## Source

From the [repository root](../README.md#get-the-source), run

```sh
./bin/modulex start
./bin/modulex setup
```

Open [localhost on port 8080](http://localhost:8080) and use the code from your terminal to [create the first account](#first-account). If port 8080 is busy, use `./bin/modulex start --port 8091` for a new installation and open the address printed by the CLI.

The first command builds the checkout if the project is new. For an existing project it starts the existing container. To use the prebuilt image on the first start instead, run `./bin/modulex start --image ghcr.io/modulexai/modulex:0.1.0-rc.2`. The [plain Compose instructions](deployment.md#docker-installation) work without the CLI.

## Compose package

From a trusted directory without a local `.env` file, review the [Compose artifact](https://docs.docker.com/compose/how-tos/oci-artifact/) and its prompts. The manifest uses an immutable image digest. On a new installation run

```sh
docker compose -p modulex -f oci://ghcr.io/modulexai/modulex:compose-0.1.0-rc.2 up -d --wait
```

Read the setup code privately, using the same project and file on each command.

```sh
docker compose -p modulex -f oci://ghcr.io/modulexai/modulex:compose-0.1.0-rc.2 exec -T modulex cat /data/private/SETUP_TOKEN
```

Set `MODULEX_PORT=8091` before the first command if port 8080 is occupied. This package accepts only the loopback port. Use the repository Compose setup for provider overrides, custom origins or a [VM with HTTPS](deployment.md#vm-with-https).

For Compose versions without OCI support, download `compose.yaml` from the release to its own directory, verify its checksum and run `docker compose -p modulex -f compose.yaml up -d --wait` there. This file is for the prebuilt image. The repository's [Compose file](../compose.yaml) also supports building from source.

## Homebrew

This repository is a [Homebrew tap with an explicit URL](https://docs.brew.sh/Taps). Use a Git configuration with read access and an authenticated GitHub CLI. The installer uses GitHub CLI to prefetch the small launcher into Homebrew's download cache. Homebrew checks it against the formula's pinned SHA-256 before installation.

From a trusted checkout of **main**, use the [installer](../distribution/install-homebrew.sh). It checks the tap origin and the generated formula in `Formula/modulex.rb` from the [release template](../distribution/modulex.rb.in), grants Homebrew trust to that one formula, primes the download cache and runs Homebrew. It does not start the application.

```sh
./distribution/install-homebrew.sh
```

To perform the same installation manually without this checkout, run

```sh
brew tap modulexai/modulex https://github.com/ModuleXAI/modulex.git
formula=modulexai/modulex/modulex
if brew help trust >/dev/null 2>&1; then brew trust --formula "$formula"; fi
archive="$(brew --cache --build-from-source "$formula")"
mkdir -p "$(dirname "$archive")"
test -f "$archive" || gh release download v0.1.0-rc.2 --repo ModuleXAI/modulex -p modulex-0.1.0-rc.2-cli.tar.gz -O "$archive"
brew install "$formula"
```

After either installation, sign in to GHCR and run

```sh
modulex doctor
modulex start
modulex setup
```

For a machine without registry access, follow [Load an archive](#load-an-archive) before `modulex start`. The tap comes from this monorepo. The formula installs the launcher, a pinned image reference and the backup helper. It never starts a daemon or creates a database during installation. Upgrading the formula updates the launcher. Update the running workspace explicitly with [an encrypted backup](#operate-and-upgrade).

## Portable CLI

Use a fresh private directory and verify the downloaded files. Substitute `sha256sum` for `shasum -a 256` on systems without shasum.

```sh
umask 077
gh release download v0.1.0-rc.2 --repo ModuleXAI/modulex -p modulex-0.1.0-rc.2-cli.tar.gz -p SHA256SUMS
grep '  modulex-0.1.0-rc.2-cli.tar.gz$' SHA256SUMS | shasum -a 256 -c -
tar -xzf modulex-0.1.0-rc.2-cli.tar.gz
cd modulex-0.1.0-rc.2
./bin/modulex start
./bin/modulex setup
```

Keep the extracted directory together. Use `./bin/modulex` in place of `modulex` below. This archive does not contain a Dockerfile or application source.

## Load an archive

Select the **Docker server's** architecture with `docker version --format '{{.Server.Arch}}'`. Use a fresh directory. Choose `arm64` for Apple Silicon or `amd64` for an x86-64 host.

```sh
umask 077
arch=arm64
image="modulex-0.1.0-rc.2-linux-$arch.tar"
gh release download v0.1.0-rc.2 --repo ModuleXAI/modulex -p "$image" -p SHA256SUMS
grep "  $image\$" SHA256SUMS | shasum -a 256 -c -
docker image load --input "$image"
modulex start --image "modulex:0.1.0-rc.2-$arch"
modulex setup
```

Use only your own trusted image archives. Stop on a checksum failure. No registry login is needed for this path. A preloaded local tag requires `--image` only when creating the installation or upgrading it.

## First account

Open [localhost on port 8080](http://localhost:8080) or the address printed by the CLI. Enter the one-time setup code and create an owner with a unique password of at least 12 characters. The CLI displays the code only in an interactive terminal before an owner exists. Never paste it into a URL, ticket, transcript or screenshot. Invite other users from the workspace. For lost access use [account recovery](recovery.md#lost-account-password).

## Operate and upgrade

```sh
modulex status
modulex open
modulex logs
modulex stop
modulex start
modulex restart
```

Use `--project NAME` on every command for a named installation. For example, `modulex start --project sandbox --port 8091` creates a separate workspace on another port. The CLI detects older `modulex-community` volumes and asks you to select the project if the choice is ambiguous. It operates on a local Docker context. On a server, use a trusted shell on the machine itself.

Set [local model options](deployment.md#local-models) before the first start. An upgrade retains the existing model and network settings. The CLI shows only selected lifecycle events and refuses to replace a service managed by a different Compose configuration.

Use an unused backup filename outside the checkout. With no recipient, age prompts for a passphrase. Keep it separate from the backup. Use `--recipient age1…` with a public age recipient and `--identity PATH` on restore for key-based encryption.

```sh
modulex stop
modulex backup "$HOME/modulex-recovery.age"
modulex restore "$HOME/modulex-recovery.age" --project recovered --port 8091
modulex start --project recovered
```

Use the original image and CPU architecture for recovery. Add `--image` to the restore command when needed. A failed restore cannot be started as a new workspace. For a wrong key, rerun restore with the same project and correct key without repeating image flags. **Do not run a restored production copy alongside the original** where scheduled jobs, webhooks or integrations can execute twice. Use an isolated recovery host for a drill.

To update a CLI-managed workspace, first obtain the new launcher. Check its version and the release notes. Then run

```sh
modulex upgrade --backup "$HOME/modulex-before-upgrade.age"
```

The packaged CLI selects its pinned image. The source launcher builds the current checkout. You can also supply an explicit `--image`. The CLI prepares the image before stopping, takes a cold encrypted backup and replaces the container using the same named volume. If backup fails it attempts to restart the old service. If migration fails, retain the volume and restore into a fresh project using the original release. Read the [recovery guide](recovery.md) before changing a working installation.
