"""Shared slowapi Limiter instance.

Split out from app.main so routers can import it and apply @limiter.limit(...)
to individual endpoints without creating a circular import (app.main imports
the routers; the routers would otherwise need to import the limiter back out
of app.main).
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
