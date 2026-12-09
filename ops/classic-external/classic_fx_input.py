"""Request-scoped provider adapter, used only in the private classic model package."""
from contextvars import ContextVar

frozen_fx = ContextVar('classic_fx', default=None)


def market_input(kind):
    fx = frozen_fx.get()
    if kind != 'fx' or not isinstance(fx, dict):
        raise ValueError('dated FX unavailable')
    return fx
