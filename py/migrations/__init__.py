"""
ModuleX Migrations Package

This package contains two types of migrations:

1. Schema Migrations (migrations/schema/)
   - One-time database schema changes
   - Table creation, column additions, index creation
   - Run manually or through migration tracking system
   - Examples: create_organization_credentials_system.py

2. Sync Migrations (migrations/sync/)
   - Recurring data synchronization tasks
   - Run automatically on every deployment
   - Sync JSON configs to database
   - Examples: sync_modulex_keys.py, sync_oauth_providers.py
"""
