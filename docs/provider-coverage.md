# Provider test coverage

The automated installation suite uses an isolated, OpenAI-compatible test server with a synthetic key. It checks credential testing, masking, request routing, assistant replies, workflow model calls and persistence. The registry tests load the bundled connector definitions. These checks cannot confirm a provider's current account policies, charges, rate limits or live responses.

## Checks requiring an operator account

For a live model test, choose the integration that issued the key. An OpenRouter key belongs in OpenRouter. Direct OpenAI and Anthropic keys belong in their respective integrations. Use a new restricted key, enter it only in **Tools → Add credential**, test with one harmless prompt, verify usage on the provider and remove and revoke the key. Test OAuth separately with a disposable account and a matching callback origin. Never post raw payloads or account information in an issue.

## Connector assumptions to verify

These operations have unresolved contract checks in the bundled integration sources. Use a sandbox account and the provider's current official documentation before relying on them. Operations that upload files or register hooks can change provider data.

| Integration | Confirmation needed |
| --- | --- |
| [Brandfetch](../py/integrations/src/modulex_integrations/tools/brandfetch/tools.py) | Search authentication requirements |
| [Daytona](../py/integrations/src/modulex_integrations/tools/daytona/tools.py) | Toolbox upload endpoint and request format |
| [Grain](../py/integrations/src/modulex_integrations/tools/grain/tools.py) | View and hook routes |
| [Icypeas](../py/integrations/src/modulex_integrations/tools/icypeas/tools.py) | Single-search result envelope |
| [Quiver](../py/integrations/src/modulex_integrations/tools/quiver/tools.py) | Embedded image and reference inputs |
| [Serper](../py/integrations/src/modulex_integrations/tools/serper/manifest.py) | Search response fields |
| [Twilio Voice](../py/integrations/src/modulex_integrations/tools/twilio_voice/tools.py) | Recording metadata |
| [Vanta](../py/integrations/src/modulex_integrations/tools/vanta/tools.py) | Document upload, download and submission |
| [WhatsApp](../py/integrations/src/modulex_integrations/tools/whatsapp/manifest.py) | Identity response and permissions |

Record the provider, date, operation and outcome without identifiers or keys. For confirmed changes, add a synthetic contract fixture, update the integration and its manifest together and remove the corresponding entry here.
