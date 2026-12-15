# Install ModuleX

Choose one method for a given installation. All Docker methods run the UI, API, workers, collaboration, PostgreSQL with pgvector and Valkey in **one Linux container**. You supply the machine and any model credentials. The initial download or build needs internet access. The core workspace runs locally.

Build from the [public source](#source) or [deploy on Railway](hosting.md#railway) without signing in to GHCR. The [release page](https://github.com/ModuleXAI/modulex/releases/tag/v0.1.0-rc.4) contains the CLI, Compose file, image archives, inventories and SHA-256 checksums. Use a trusted checkout and private operator terminal. Anyone can pull the [public image](https://github.com/ModuleXAI/modulex/pkgs/container/modulex) anonymously.

| Situation | Start here |
| --- | --- |
| You have the repository and want to build locally | [Source](#source) |
| You want a single Docker command | [Compose package](#compose-package) |
| You use Homebrew on macOS or Linux | [Homebrew](#homebrew) |
| You want the CLI without Homebrew or a local build | [Portable CLI](#portable-cli) |
| You need to transfer the image to an offline machine | [Load an archive](#load-an-archive) |
| You want a hosted instance on your own account | [Railway, Render or Azure](hosting.md) |
| You want to avoid Docker entirely | [Native setup for contributors](deployment.md#native-installation) |

**Existing users** should [identify their volume](deployment.md#existing-installations) first. Reusing a service name with a different Compose file can replace its container. Changing the project name can silently select empty storage. Never use `down -v` to update a live installation.

Use the launcher that matches the image. **0.1.0-rc.4** and this checkout use [private administrator setup](#first-account). For 0.1.0-rc.3 and earlier, see the [previous first-account process](https://github.com/ModuleXAI/modulex/blob/v0.1.0-rc.3/docs/install.md#first-account).

## Requirements

Use Docker with Linux containers on AMD64 or ARM64. The CLI needs Docker Compose 2.20 or newer and Python 3.11 or newer. Use a recent Docker Compose release with OCI support for the registry-hosted Compose file. Test that `docker compose publish --help` is available. [age](https://age-encryption.org/) and `age-keygen` are required for encrypted backup and recovery. Homebrew installs Python and age. Install and start your preferred Docker engine separately.

The official image is public. To download the latest preview without running it, use

```sh
docker pull ghcr.io/modulexai/modulex:latest
```

The `latest` tag moves with each reviewed publication. Prefer the numbered Compose package or the digest in the release's `compose.yaml` for repeatable installs. A pull leaves existing containers and data unchanged. Enter model provider keys only in your own workspace.

## Source

From the [repository root](../README.md#get-the-source), run

```sh
./bin/modulex start
./bin/modulex setup
```

Open [localhost on port 8080](http://localhost:8080) and [sign in as the administrator](#first-account) you created in the terminal. If port 8080 is busy, use `./bin/modulex start --port 8091` for a new installation and open the address printed by the CLI.

The first command builds the checkout if the project is new. For an existing project it starts the existing container. To use the prebuilt image on the first start instead, run `./bin/modulex start --image ghcr.io/modulexai/modulex:0.1.0-rc.4`. The [plain Compose instructions](deployment.md#docker-installation) work without the CLI.

## Compose package

From a trusted directory without a local `.env` file, review the [Compose artifact](https://docs.docker.com/compose/how-tos/oci-artifact/) and its prompts. The manifest uses an immutable image digest. On a new installation run

```sh
docker compose -p modulex -f oci://ghcr.io/modulexai/modulex:compose-0.1.0-rc.4 up -d --wait
```

If Docker asks to use the displayed variables, check that `MODULEX_PORT` matches the local port you want before confirming. Create the administrator in a private terminal using the same project and file. Enter an email address and a unique password at the hidden prompts.

```sh
docker compose -p modulex -f oci://ghcr.io/modulexai/modulex:compose-0.1.0-rc.4 exec modulex py/.venv/bin/python -B deploy/admin.py
```

Set `MODULEX_PORT=8091` before the first command if port 8080 is occupied. This package accepts only the loopback port. Use the repository Compose setup for provider overrides, custom origins or a [VM with HTTPS](deployment.md#vm-with-https).

For Compose versions without OCI support, download `compose.yaml` from the release to its own directory, verify its checksum and run `docker compose -p modulex -f compose.yaml up -d --wait` there. This file is for the prebuilt image. The repository's [Compose file](../compose.yaml) also supports building from source.

## Homebrew

Install from the [ModuleX tap](https://docs.brew.sh/Taps) on macOS or Linux. The formula downloads the public CLI archive and verifies its SHA-256 checksum. Review the [formula](../Formula/modulex.rb) before trusting it.

```sh
brew tap modulexai/modulex https://github.com/ModuleXAI/modulex.git
formula=modulexai/modulex/modulex
if brew help trust >/dev/null 2>&1; then brew trust --formula "$formula"; fi
brew install "$formula"
```

From a trusted checkout of main, `./distribution/install-homebrew.sh` performs the same installation and checks the tap origin. Start Docker, then run

```sh
modulex doctor
modulex start
modulex setup
```

For an offline machine, follow [Load an archive](#load-an-archive) before `modulex start`. The tap comes from this monorepo. The formula installs the launcher, a pinned image reference and the backup helper. It never starts a daemon or creates a database during installation. Upgrading the formula updates the launcher. Update the running workspace explicitly with [an encrypted backup](#operate-and-upgrade).

## Portable CLI

Use a fresh private directory and verify the downloaded files. Substitute `sha256sum` for `shasum -a 256` on systems without shasum.

```sh
set -e
umask 077
base=https://github.com/ModuleXAI/modulex/releases/download/v0.1.0-rc.4
curl -fSLO "$base/modulex-0.1.0-rc.4-cli.tar.gz"
curl -fSLO "$base/SHA256SUMS"
grep '  modulex-0.1.0-rc.4-cli.tar.gz$' SHA256SUMS | shasum -a 256 -c -
tar -xzf modulex-0.1.0-rc.4-cli.tar.gz
cd modulex-0.1.0-rc.4
./bin/modulex start
./bin/modulex setup
```

Keep the extracted directory together. Use `./bin/modulex` in place of `modulex` below. This archive does not contain a Dockerfile or application source.

## Load an archive

Select the **Docker server's** architecture with `docker version --format '{{.Server.Arch}}'`. Use a fresh directory. Choose `arm64` for Apple Silicon or `amd64` for an x86-64 host.

```sh
set -e
umask 077
arch=arm64
image="modulex-0.1.0-rc.4-linux-$arch.tar"
base=https://github.com/ModuleXAI/modulex/releases/download/v0.1.0-rc.4
curl -fSLO "$base/$image"
curl -fSLO "$base/SHA256SUMS"
grep "  $image\$" SHA256SUMS | shasum -a 256 -c -
docker image load --input "$image"
modulex start --image "modulex:0.1.0-rc.4-$arch"
modulex setup
```

Use only your own trusted image archives. Stop on a checksum failure. No registry login is needed for this path. A preloaded local tag requires `--image` only when creating the installation or upgrading it.

## First account

After starting the service, run `modulex setup` once in a private terminal. Use `./bin/modulex setup` from a checkout or extracted CLI archive. For a Compose or native installation, use the [corresponding host command](deployment.md). Enter an email address and a unique password of 12 to 512 characters. Both prompts are hidden. Open the address printed by the CLI and sign in. The first sign-in creates the initial workspace.

An unconfigured server shows **Setup pending**. A configured server shows **Sign in**. A visitor cannot claim the server or request an account. A public URL still exposes the sign-in page. Use a private network or an access proxy if that page should also be private. Check your webhook and Projects routes before restricting the entire host.

For a [hosted installation](hosting.md), the operator can provision the administrator with the temporary runtime variables `MODULEX_ADMIN_EMAIL` and `MODULEX_ADMIN_PASSWORD` on an empty database. Remove both after sign-in and redeploy with the same storage. Re-running setup or changing those variables cannot reset a password. For lost access use [account recovery](recovery.md#lost-account-password).

### Manage users

1. As the administrator, create workspaces with the workspace switcher. For personal use, stop here.
2. Open **Settings → Users → Invite user**, enter the person's email, choose one or more workspaces and select **Create invitation**.
3. Copy the link before closing the dialog. Share it through a trusted private channel. ModuleX does not send mail or verify mailbox ownership. The recipient opens the link, enters the matching email address and chooses a password. Anyone with both the link and the address could redeem it.
4. Links expire after 24 hours and work once. Cancel a pending invitation or issue a replacement to the same email to invalidate the old link.
5. Select an existing user to change workspaces or clear **Account enabled**. Removing the last workspace or disabling the account signs them out and revokes their personal API keys. Re-enabling requires a new sign-in and new keys. You can keep assignments while an account is disabled.

Users can edit workflows and use shared connections in assigned workspaces. They cannot create workspaces, invite others or assign access. Removing a workspace revokes keys scoped to it. Review shared integrations and running automations separately when someone leaves.

### Upgrading older accounts

[Back up your installation](recovery.md) first. On startup a single active owner becomes the administrator, even if they own several workspaces. If several active owners exist, access stays locked. Run the same private host setup command and enter the existing credentials of the intended owner. For a hosted container, open a trusted interactive shell and run `/opt/modulex/py/.venv/bin/python -B /opt/modulex/deploy/admin.py`. If no eligible owner exists, recover the original installation before proceeding.

The upgrade keeps existing accounts and assignments, signs the chosen administrator out and cancels pending invitations. Review **Settings → Users** and issue fresh invitations as needed. Previous setup codes cannot register users. Keep the original private files with the database for backup and recovery.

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
