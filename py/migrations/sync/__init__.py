"""
Sync Migrations (Recurring)

Data synchronization migrations that run on every deployment:

1. sync_integration_catalog.py - Sync integration metadata from JSON schemas
2. sync_oauth_providers.py - Sync OAuth provider configurations
3. sync_modulex_keys.py - Sync encrypted ModuleX API keys
4. sync_subscription_plans.py - Sync subscription plan configurations
5. sync_workflow_builder_details.py - Sync workflow builder node metadata (functions, transformers)

These migrations ensure database data matches the latest code configuration.
They use strategies like TRUNCATE & RELOAD or UPSERT to maintain data consistency.
"""
