"""The web API. Thin on purpose: it checks who is asking and hands over to the service."""

from .app import create_app

__all__ = ["create_app"]
