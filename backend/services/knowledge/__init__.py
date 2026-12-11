"""Knowledge base (spec 39): approved policies, academic documents, course catalogs and advising resources, parsed into
passages and searchable with Postgres full-text search. `search()` is what the AI assistant (spec 40) calls."""
from services.knowledge.catalog_sync import sync_after_publish, sync_catalog
from services.knowledge.documents import (MAX_BYTES, add_version, approve, archive, create, delete, detail, get,
                                          is_live, list_documents, passages, process, reprocess, restore, row,
                                          status_label, summary, update, version_file)
from services.knowledge.search import live_conditions, search

__all__ = ["MAX_BYTES", "add_version", "approve", "archive", "create", "delete", "detail", "get", "is_live",
           "list_documents", "passages", "process", "reprocess", "restore", "row", "status_label", "summary", "update",
           "version_file", "live_conditions", "search", "sync_catalog", "sync_after_publish"]
