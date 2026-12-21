"""Compatibility access to browser-runtime platform support."""
from ..runtime.platform import directory, kernel, mutex, own_children, secure_directory

__all__ = ["directory", "kernel", "mutex", "own_children", "secure_directory"]
