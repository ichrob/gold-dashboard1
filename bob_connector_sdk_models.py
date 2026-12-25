"""Version-pinned, offline SDK model probe. No client instantiation or broker calls.

Run only inside the dedicated lab process (MCP installs its audit hook before
importing this module). The CI run additionally disables OS-level networking.
"""
from importlib.metadata import PackageNotFoundError, version


PIN = "3.0.36"


def probe():
    """Return only model-compatibility evidence, never request payloads."""
    result = {"scope": "LOCAL_SDK_MODELS_ONLY", "expectedVersion": PIN,
              "installedVersion": None, "accountConnected": False,
              "actualBrokerCompatibility": "NOT_TESTED", "realOrders": 0,
              "clientCreated": False, "models": {}}
    try:
        result["installedVersion"] = version("degiro-connector")
    except PackageNotFoundError:
        return dict(result, status="NOT_INSTALLED")
    if result["installedVersion"] != PIN:
        return dict(result, status="VERSION_MISMATCH")
    try:
        # Pure data models for account reads from Bob's existing read-only
        # SDK worker. No API/transport/session/credential object is created.
        from degiro_connector.trading.models.account import UpdateOption, UpdateRequest
        local_portfolio = UpdateRequest(option=UpdateOption.PORTFOLIO, last_updated=0)
        local_orders = UpdateRequest(option=UpdateOption.ORDERS, last_updated=0)
        result["models"]["portfolioReadModel"] = (
            local_portfolio.option == UpdateOption.PORTFOLIO and local_portfolio.last_updated == 0)
        result["models"]["openOrdersReadModel"] = (
            local_orders.option == UpdateOption.ORDERS and local_orders.last_updated == 0)
        from degiro_connector.trading.models.product_search import WarrantsRequest
        # A fictional search label that is never transmitted.
        local_warrant = WarrantsRequest(search_text="BOB-FIXTURE-ONLY",
                                        offset=0, limit=1, require_total=True,
                                        sort_columns="name", sort_types="asc")
        result["models"]["warrantsSearchModel"] = (local_warrant.limit == 1)
    except Exception as exc:
        return dict(result, status="MODEL_IMPORT_OR_VALIDATION_FAILED",
                    errorType=type(exc).__name__)
    return dict(result, status=("MODEL_FIXTURE_PASSED" if len(result["models"]) == 3
                                and all(result["models"].values()) else "MODEL_VALIDATION_FAILED"))
