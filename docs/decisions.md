# ModuleX decisions

Updated 15 December 2026 · Public preview

The owner selected a free, self-hosted community edition, one repository, one running application container, the original ModuleX interface, user-managed credentials and the MIT license. The implementation choices below describe this checkout. The public source and container registry decisions appear in section 8.

The project is called **ModuleX**. The canonical repository is [ModuleXAI/modulex](https://github.com/ModuleXAI/modulex). It contains the web client, API, workers and realtime service in a single independent history. Community describes how the project is maintained. All features ship together. The local image is `modulex:local`. Existing installations retain their data and keys as described in [deployment](deployment.md#existing-installations).

## 1. Who operates the software

Each installation belongs to its operator. ModuleX runs no account service, API, database, file store, model gateway, licensing service, analytics collector, telemetry or update endpoint for it. Core startup and operation work with network access disabled after the build. There is no subscription, managed API key, credit balance or paid feature tier.

The build downloads dependencies, two WebAssembly interpreters, an embedding model and tokenizer assets. Model providers, external tools, OAuth providers, webhooks, remote public keys and optional hosted code execution can require network access at runtime. The operator selects those destinations and pays any associated third-party charges. A server or a cloud database chosen by the operator belongs to that deployment.

## 2. Preserve the product

Keep the Next.js and React client, the workflow canvas, original themes, FastAPI, the Python workflow engine, the Node.js Socket.IO service and the existing integration contracts. Import selected source trees without private history. Keep changes focused on routing, identity, data storage, local execution, privacy and removal of commercial dependencies. The integration catalog is part of the repository. A release build never needs a private package registry.

The sign-in flow uses a local account. The operator provisions one installation administrator. Only that administrator can create workspaces, issue single-use invitations or assign access. Provider keys continue to live in Tools. Workspace membership and credential scope must be checked by the server. See the [security model](../SECURITY.md).

### Workflow compatibility

Read imported node settings from the type-specific field at the root, a flat `config`, or `config.<type>_config`. Save a single nested copy. When a graph contains both the nested settings written by Canvas and a stale root copy, use the nested settings. LLM and Agent nodes use `user_prompt`, falling back to the older `prompt_template`. The node catalog advertises `user_prompt`. When Canvas or Composer edits a legacy node, keep both fields in sync so clearing the prompt stays effective. The routing node keeps its own `prompt_template` field. The [browser check](../tests/browser.mjs) loads an imported graph, edits both nodes, waits for realtime persistence, reopens the graph and runs it against a private test model.

### Optional Projects · 13 December 2026

Keep Projects available in Community. Use them when a separate application needs to call selected workflows or assistants with its users’ identities. Running ModuleX, inviting team members, building and running workflows, and using webhooks or workspace API keys require no Project, project domain or external identity provider.

Serve project requests on the same installation under separate hostnames. An application can sign its own user tokens and supply only the public key to ModuleX. Keep the private signing key with the issuer. An operator can also choose an external identity provider. No ModuleX service handles provisioning, user identity or traffic.

Offer local addresses on loopback. For a remote workspace, leave project addresses unset until the operator configures them. Allow endpoint preparation in that state. Show the next setup step and keep URL copying unavailable. The operator owns DNS, ingress, TLS and any custom hostname activation. A DNS check by itself grants no access. See [Projects and MCP](projects.md) for the setup and test procedure.

## 3. One running container

`docker compose up --build -d --wait` starts one service. Its image contains the web client, API, realtime service, worker, PostgreSQL, pgvector, Valkey, proxy, local model assets and code runtimes. A small init process and a [supervisor](../deploy/runtime.py) handle startup order, service failure and shutdown. Only port 8080 is published, on loopback by default. The browser uses one origin.

This choice keeps setup small for desktop users. Upgrades replace the whole image. Every service shares the container's resource limit and network namespace. Run one instance per installation. Do not attach a second replica to the same storage. The [Docker guide on multiple processes](https://docs.docker.com/engine/containers/multi-service_container/) describes the supervision responsibility.

Native mode uses the same source, schema, processes and browser routes under an unprivileged operating system account. [Deployment options](deployment.md) cover local development, offline operation and a VM.

## 4. Data and search

Use PostgreSQL 15 with [pgvector](https://github.com/pgvector/pgvector) and `pg_trgm`. One database holds application data, vectors, checkpoints, durable jobs and schedules. Valkey holds temporary cache and realtime coordination state. Its contents can be lost on restart. Files and installation secrets use the same [persistent volume](https://docs.docker.com/engine/storage/volumes/) as the local database, in separate protected directories.

Default embeddings use [multilingual MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) on the CPU. Ingestion and search use the same normalized 384-dimensional representation, padded with zeros to fit the original 1,536-dimensional column. Padding preserves cosine similarity within this model. Never mix results from different models in one collection. Re-index original documents when changing models. Pin and verify the tokenizer and architecture-specific ONNX file at build time. Disable ONNX Runtime telemetry before its first import to prevent device identifiers from entering image layers or local data. Check the finished image and a working installation for telemetry state.

For platforms with disposable container filesystems, a single app container can instead use an operator-controlled PostgreSQL database with verified TLS. This mode keeps file contents in PostgreSQL and mounts persistent installation keys as a secret. A database lease prevents simultaneous instances. See the [Container Apps guide](container-apps.md). The local Docker path needs no external database.

## 5. Execution and credentials

Local Code nodes run Python or JavaScript in a fresh [Wasmtime](https://docs.wasmtime.dev/security.html) process using bounded guest memory, time, fuel and output. The guest receives only selected input values. Python has read-only access to its standard library. There is no application filesystem mount, inherited deployment environment or network access. External execution requires an explicit operator choice.

Assistant, Composer and model nodes use a configured local OpenAI-compatible endpoint or the user's selected provider. The four direct chat provider checks request the provider's model list. Custom endpoints for those providers require explicit operator approval and use the same credential routing as execution. Remote integrations and model providers have their own data retention policies.

### Model catalog review on 2026-12-13

Keep the [provider definitions](../py/app/integrations/llm_providers/) in the repository. Loading the picker requires no provider call. A model may appear under multiple integrations, each using its own credentials, endpoint, pricing and account permissions. The catalog is a reviewed selection of chat models. The existing embedding choices and local model option are independent of this review.

- Use [OpenRouter's model list](https://openrouter.ai/api/v1/models) to verify exact slugs, text input and output, Chat Completions, tools, vision, structured output, limits and prices. Exclude batch-only and image generation routes from the chat selection. Preserve the entire `:free` suffix. If a free route reaches its quota, let the user pick a different model.
- Use the [OpenAI model list](https://developers.openai.com/api/docs/models) and [API changes](https://developers.openai.com/api/docs/changelog) to select the direct transport. Direct GPT-6 tool calls use Responses with storage disabled. OpenRouter uses Chat Completions with the provider prefix intact.
- Check [Claude API identifiers](https://platform.claude.com/docs/en/models/overview) separately from [Amazon Bedrock support](https://docs.aws.amazon.com/bedrock/latest/userguide/models-api-compatibility.html). For the new Bedrock entries use a supported geographic inference profile. Never fall back to global inference automatically. Access and prices depend on the region and account.
- Check [Gemini](https://ai.google.dev/gemini-api/docs/models) and [Grok](https://docs.x.ai/developers/models) against their direct catalogs. Omit sampling settings for models with fixed sampling. Treat listed prices as estimates for standard text requests on the review date. Recheck [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) when the current Flash pricing period ends on December 31, 2026.

Keep saved IDs and explicit workspace preferences. Hide retired entries from new selections. Mirror [Google's automatic redirects](https://ai.google.dev/gemini-api/docs/deprecations) from Gemini 2.5 Flash to 3.5 Flash-Lite and from 2.5 Pro to 3.8 Flash. Leave [retired Grok slugs](https://docs.x.ai/developers/migration/may-15-retirement) to xAI so it can preserve the request's reasoning behavior. For [discontinued OpenAI models](https://developers.openai.com/api/docs/deprecations) and unavailable OpenRouter routes without an automatic redirect, select a new model explicitly before running a saved workflow. A missing ID never authorizes a switch to another paid model.

For each refresh, compare the old identifiers and credentials with the proposed catalog. Run `python -m pytest tests/unit/services/test_community_models.py` from the Python project, then check the authenticated workspace catalog and model picker with the relevant integration enabled. These offline request tests do not verify a provider account's access or quota.

## 6. Licensing and release authority

Apply [MIT](../LICENSE) to first-party work for which the contributors can grant those rights. Retain the web client's [Apache 2.0 license](../web/LICENSE), notices and change markers, the integration library's [MIT notice](../py/integrations/LICENSE) and all third-party obligations. The current [asset register](../THIRD_PARTY.md) includes artwork that needs explicit redistribution clearance. Do not publish a source archive, Git history or image before those rights and the [release checklist](release.md) have been reviewed and the owner has authorized publication.

Future decisions should record the date, owner decision, implementation, consequences and evidence. Keep deployment-specific names, account information, secrets and private repository references out of this document.

## 7. Installation and private distribution history

The publication restrictions in this section were superseded by the [public distribution decision](#8-public-container-distribution).

**13 December 2026.** Keep one source tree and one application image for Linux AMD64 and ARM64. A source checkout builds locally. The packaged CLI and Compose file use an immutable image index. Homebrew installs a Docker-based launcher with Python and age. The operator supplies the Docker engine. Reusing the same runtime avoids separate native database, model and proxy installations for everyday users. Native development remains supported.

The CLI binds to loopback, detects prior volume names and refuses to upgrade a service owned by another installation method. Upgrades require an encrypted cold backup. The [installation guide](install.md) includes a no-registry path for authorized users. The [private release process](release.md#private-test-release) promotes reviewed archives only after digest, architecture, source and visibility checks. Keep the repository, release and registry package private. A numbered release candidate makes no claim of production readiness.

Use Railway IaC and a Render Blueprint with a single persistent disk. Use Bicep and Azure Developer CLI for replaceable Azure Container Apps instances with operator-owned managed PostgreSQL. The hosting platform supplies HTTPS and a stable origin. The local embedding model uses pgvector in the same database. No template sends credentials to a ModuleX service. Existing installations require their original keys.

Limit this phase to local [template validation](hosting.md#local-validation), disposable containers and a private GitHub test release. Provider deployments, public template listings and public redistribution require separate decisions.

### Release isolation and review

**13 December 2026.** Keep the historical development repository and its earlier packages private. Create an independent publication candidate from a reviewed snapshot. Do not transfer tags, releases, CI logs, forks, remotes, working data or build output. Publishing source, opening a registry package and publishing a release are separate owner decisions.

Preserve the application design and the upstream licenses. The settings previews now use schematic vectors with no account or browser data. Review approved public files and icon collections on every change. Keep provider credentials out of CI and run application tests against synthetic local services. The [security policy](../SECURITY.md) and [release checklist](release.md) apply to every candidate.

## 8. Public container distribution

**15 December 2026.** The maintainer approved public access to the ModuleX container package, including the versions already available in GitHub Releases. This supersedes the private distribution and separate publication candidate decisions above. The original application repository history and releases remain public. Other organizational packages retain their own policies.

Publish the Linux AMD64 and ARM64 images together. Keep the application versioned, use immutable image digests for the CLI, Homebrew and Compose package, and provide `latest` for convenient downloads. The moving tag can point to a preview. A registry pull requires no account. The setup code in 0.1.0-rc.3 applies to that release. See the [public release procedure](release.md#public-image-release).

## 9. Private installation access

**15 December 2026.** ModuleX serves one person or a trusted team per installation. The operator creates one administrator through a private host terminal or temporary deployment credentials. An internet-facing installation may show a sign-in form. It cannot offer public registration, first-owner enrollment or a shared signup key.

The administrator alone creates workspaces, issues email-bound single-use invitations and changes assignments in Settings. Users can work in several assigned workspaces. Workspace editing privileges never confer installation rights. The server checks current membership on each request. Disabling an account or removing its final assignment revokes sessions and personal API keys. Only the administrator receives an initial workspace automatically.

Preserve existing accounts on upgrade. Require an explicit choice by the operator when several owners exist. See the [operator procedure](install.md#upgrading-older-accounts). This model requires no outgoing email, identity service or ModuleX-hosted infrastructure.
