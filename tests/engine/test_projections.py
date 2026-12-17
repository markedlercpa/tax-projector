from decimal import Decimal

import pytest

from ez_engine import D, ProjectionInput, compute_projection


def _p(method: str, **kw: object) -> ProjectionInput:
    base: dict[str, object] = dict(
        category_code="X",
        py_full=D("120000"),
        py_ytd=D("80000"),
        cy_ytd=D("90000"),
        method=method,
        months_covered=9,
    )
    base.update(kw)
    return ProjectionInput(**base)  # type: ignore[arg-type]


def test_annualize() -> None:
    r = compute_projection(_p("annualize"))
    assert r.remaining == D("30000.00")
    assert r.fy_projection == D("120000.00")


def test_py_seasonality() -> None:
    r = compute_projection(_p("py_seasonality"))
    # 90000 x (120000 / 80000) - 90000 = 45000
    assert r.remaining == D("45000.00")
    assert r.fy_projection == D("135000.00")


def test_py_seasonality_zero_py_ytd_flags() -> None:
    r = compute_projection(_p("py_seasonality", py_ytd=D("0")))
    assert r.remaining == D("0.00")
    assert r.flags


def test_fixed() -> None:
    r = compute_projection(_p("fixed", fixed_monthly=D("2500")))
    assert r.remaining == D("7500.00")
    assert r.fy_projection == D("97500.00")


def test_fixed_requires_amount() -> None:
    with pytest.raises(ValueError):
        compute_projection(_p("fixed"))


def test_hold_at_py_flags_assumption() -> None:
    r = compute_projection(_p("hold_at_py"))
    assert r.fy_projection == D("120000.00")
    assert any("Assumption" in f for f in r.flags)


def test_adjustments_add() -> None:
    r = compute_projection(_p("annualize", adjustments=(D("1000"), D("-250.50"))))
    assert r.adjustment_total == D("749.50")
    assert r.fy_projection == D("120749.50")


def test_trace_has_rule_and_authority() -> None:
    r = compute_projection(_p("annualize"))
    assert all(t.rule and t.authority for t in r.trace)


def test_rejects_unknown_method_and_bad_months() -> None:
    with pytest.raises(ValueError):
        compute_projection(_p("run_rate"))
    with pytest.raises(ValueError):
        compute_projection(_p("annualize", months_covered=0))


def test_float_refused() -> None:
    with pytest.raises(TypeError):
        D(1.5)  # type: ignore[arg-type]


def test_rounding_half_up() -> None:
    r = compute_projection(_p("annualize", cy_ytd=D("100"), months_covered=7))
    # 100 / 7 x 5 = 71.428... -> 71.43
    assert r.remaining == Decimal("71.43")
