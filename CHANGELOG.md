# Release notes

## Unreleased

- Workflows now accept decimal inputs from Canvas, including saved drafts that use the `number` field type. Existing `float` and `integer` fields keep their behavior. No database migration is required.

## 0.1.0-rc.2

Private test candidate for trusted workspaces. Use a clean source build or the reviewed replacement packages. Earlier builds include unintended personal information inside preview images. Keep those builds and the original repository history private. Do not reuse old previews or redistribute previous downloads.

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
