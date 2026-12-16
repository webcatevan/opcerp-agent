from __future__ import annotations

from opcerp_agent.connectors.mock import MockConnector
from opcerp_agent.connectors.scopes import (
    CUSTOMERS_READ,
    FINANCE_READ,
    INVENTORY_READ,
    QUALITY_READ,
    scopes_for_opcerp_account_type,
)
from opcerp_agent.connectors.spi import SpiError, SpiErrorCode


def test_opcerp_account_type_mapping():
    roles, scopes = scopes_for_opcerp_account_type("admin")
    assert "admin" in roles
    assert CUSTOMERS_READ in scopes
    assert INVENTORY_READ in scopes

    roles, scopes = scopes_for_opcerp_account_type("operator")
    assert CUSTOMERS_READ not in scopes
    assert FINANCE_READ not in scopes
    assert INVENTORY_READ in scopes
    assert QUALITY_READ in scopes

    roles, scopes = scopes_for_opcerp_account_type("customer")
    assert INVENTORY_READ not in scopes


def test_mock_no_inventory_forbidden():
    c = MockConnector()
    p = c.identity_resolve("Bearer no-inventory")
    assert INVENTORY_READ not in p.scopes
    try:
        c.metrics_invoke(p, "metrics.low_stock", {})
        assert False
    except SpiError as e:
        assert e.code == SpiErrorCode.FORBIDDEN


def test_mock_catalog_hides_inventory_and_customers():
    c = MockConnector()
    p = c.identity_resolve("Bearer no-inventory")
    names = {o.semantic_name for o in c.semantic_catalog_list(p)}
    assert "库存余额" not in names
    assert "物料" not in names
    assert "客户" not in names
    assert "销售订单" in names

    op = c.identity_resolve("Bearer alice")
    op_names = {o.semantic_name for o in c.semantic_catalog_list(op)}
    assert "发票" not in op_names
    assert "质检单" in op_names

    admin = c.identity_resolve("Bearer admin")
    admin_names = {o.semantic_name for o in c.semantic_catalog_list(admin)}
    assert "客户" in admin_names
    assert "发票" in admin_names
    assert "会计科目" in admin_names
