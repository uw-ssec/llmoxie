"""Pulumi program for the isolated backup storage stack.

`llmoxie backup-infra deploy` runs the program in `main.py`, which keeps the
PostgreSQL backup storage account out of the main stack so that a main-stack
destroy does not delete the backups.
"""
