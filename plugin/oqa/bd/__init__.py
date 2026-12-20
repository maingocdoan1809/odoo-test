"""Basic Design (BD) workspace indexing, hash tracking, compact screen markdown synthesis and slicing."""
from .manifest import file_hash, load_manifest, save_manifest, scan_bd_roots, status
from .compact import build_screen_md, build_shared_messages_md, sync

__all__ = ["file_hash", "load_manifest", "save_manifest", "scan_bd_roots", "status",
           "build_screen_md", "build_shared_messages_md", "sync"]
