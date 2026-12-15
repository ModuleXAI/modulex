# Release notes

## 0.1.0-rc.4

- Set up the sole administrator in a private terminal or through temporary hosting credentials. Public sign-in has no account creation option.
- Manage invitations, workspace access and account status in **Settings → Users**. Links are single-use and expire after 24 hours.
- [Review the upgrade procedure](docs/install.md#upgrading-older-accounts) before deploying. Multiple existing owners require a private selection. Old pending invitations are canceled when the administrator is chosen.

## 0.1.0-rc.3

- Public Linux AMD64 and ARM64 images can be pulled without a registry account. The CLI, Homebrew and Compose package pin the reviewed multi-platform digest. The `latest` tag follows published previews.
- The image build normalizes application directory and file permissions across both platforms. Native CI checks image layers, dependencies, setup, upgrade and encrypted recovery before publication.
- Workflows now accept decimal inputs from Canvas, including saved drafts that use the `number` field type. Existing `float` and `integer` fields keep their behavior. No database migration is required.

## 0.1.0-rc.2

Originally a private test candidate for trusted workspaces. Use a clean source build or the reviewed replacement packages. Earlier builds include unintended personal information inside preview images. The original history and previous release assets are now public. Do not reuse old previews or redistribute previous downloads.

### Changes

- The settings screen uses lightweight vector previews. Theme colors, layout, tool icons, onboarding and the sidebar keep their existing appearance.
- Sign-in, owner setup and invitation forms wait for the client and explicitly use POST. Earlier builds could put form data in a URL during a slow page load. See [operator guidance](SECURITY.md#older-test-builds).
- Authentication and provider diagnostics omit user details and credential metadata. Credential checks use UTC timestamps with an explicit offset.
- Attachment handling rejects unsupported extensions and keeps nested code fences inside their documents. Image previews stay in the browser.
- The source and image checks verify reviewed public assets. The web image includes attribution for the mention components and workflow vocabulary.
- Read-only pull request checks, dependency updates, a [conduct policy](CODE_OF_CONDUCT.md) and a [private reporting route](SECURITY.md) are available.

### Upgrade and recovery

Back up your data and matching encryption keys using the [recovery guide](docs/recovery.md). Keep the existing volume and installation method. Follow the [upgrade instructions](docs/install.md) and confirm the owner, a saved workflow, a document and search after restart. No database schema change is needed for this update. Replace old serving containers, clear cached previews and make sure a proxy is not serving old assets. Keep prior backups private.

### Coverage and limitations

The [release checklist](docs/release.md) covers ARM64 and AMD64 Linux images, local macOS development, loopback HTTPS, the CLI, persistence and recovery. Emulation supplements native testing. Provider tests use local fixtures. Cloud templates receive local validation only. No hosted availability, live model access or compatibility with every provider API is guaranteed. Invited users have administrator capabilities. Review [integration limitations](docs/provider-coverage.md) before enabling external actions.
