"""Talking to Odoo: JSON-RPC (read-only metadata and approved setup) and the sitemap."""


class RpcError(Exception):
    """Odoo answered with an error, or did not answer."""
