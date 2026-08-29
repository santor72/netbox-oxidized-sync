"""Signal registration for export-affecting inventory changes.

Handlers are added with reload orchestration in phase 6. The module exists now
so plugin startup has one stable signal-registration entry point.
"""
