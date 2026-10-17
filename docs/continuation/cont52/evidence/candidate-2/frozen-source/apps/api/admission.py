"""Synchronous admission boundary shared by source governance and local account use."""
from __future__ import annotations
from functools import wraps
import inspect
from .core import account_coordinator


def coordinated_mutation(function):
    """Acquire local cross-process admission before any database lock.

    Keep the original resolved signature for FastAPI dependency injection. Never
    hold this thread-local reentrant lock across an async suspension. This lock
    orders revocation and use; it does not make different SQLite commits atomic.
    """
    if inspect.iscoroutinefunction(function):
        raise TypeError('coordinated_mutation requires a synchronous operation')
    signature = inspect.signature(function, eval_str=True)

    @wraps(function)
    def wrapped(*args, **kwargs):
        values = signature.bind(*args, **kwargs).arguments
        request = values.get('request')
        var = request.app.state.var_dir if request is not None else values.get('var', values.get('var_dir'))
        if var is None:
            raise RuntimeError('Mutation lacks an explicit runtime directory')
        with account_coordinator(var):
            return function(*args, **kwargs)

    wrapped.__signature__ = signature
    return wrapped
