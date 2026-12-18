import pytest

from src.engine.dcf import (
    CompanyInputs,
    ValuationParams,
    reverse_dcf_growth,
    run_dcf,
    sensitivity_1d,
    sensitivity_2d,
)


@pytest.fixture
def mmm_inputs():
    # Cifras del caso 3M (en millones de USD)
    return CompanyInputs(
        base_nopat=3_586.0,
        total_cash=3_253.0,
        total_debt=5_297.0,
        shares_outstanding=699.0,
        stock_options_value=1_216.0,
    )


@pytest.fixture
def mmm_params():
    # Supuestos exactos de tu Excel de 3M
    return ValuationParams(
        g_growth=0.075,
        reinv_rate=0.30,
        wacc_growth=0.0863,
        wacc_stable=0.0671,
        g_stable=0.03,
        years=5,
    )


def test_3m_excel_benchmark_exact_match(mmm_inputs, mmm_params):
    res = run_dcf(mmm_inputs, mmm_params)

    # Proyecciones año a año frente a la hoja de cálculo
    assert len(res.projections) == 5
    assert res.projections[0].nopat == pytest.approx(3_854.95, abs=1e-2)
    assert res.projections[0].fcff == pytest.approx(2_698.465, abs=1e-3)
    assert res.projections[0].pv_fcff == pytest.approx(2_484.08819, abs=1e-3)
    assert res.projections[4].nopat == pytest.approx(5_148.16676, abs=1e-3)
    assert res.projections[4].fcff == pytest.approx(3_603.71673, abs=1e-3)

    # Valor residual (final año 5) y valor operativo descontado a hoy
    assert res.terminal_nopat == pytest.approx(5_302.611767, abs=1e-3)
    assert res.terminal_value == pytest.approx(79_025.5107, abs=1e-3)
    assert res.operating_value == pytest.approx(64_406.5469, abs=1e-3)

    # Puente al accionista (Atar los cabos sueltos)
    assert res.equity_value == pytest.approx(61_146.5469, abs=1e-3)
    assert res.value_per_share == pytest.approx(87.4772, abs=1e-3)


def test_reverse_dcf_recovers_exact_growth(mmm_inputs, mmm_params):
    res = run_dcf(mmm_inputs, mmm_params)

    implied_g = reverse_dcf_growth(
        mmm_inputs, mmm_params, market_price=res.value_per_share
    )
    assert implied_g == pytest.approx(mmm_params.g_growth, abs=1e-5)

    # Un precio de mercado más bajo implica menor crecimiento descontado
    implied_g_lower = reverse_dcf_growth(mmm_inputs, mmm_params, market_price=75.0)
    assert implied_g_lower < mmm_params.g_growth


def test_sensitivity_monotonicity(mmm_inputs, mmm_params):
    # A mayor crecimiento g (fijando reinversión), mayor valor por acción
    curve_g = sensitivity_1d(
        mmm_inputs, mmm_params, "g_growth", [0.02, 0.05, 0.075, 0.10]
    )
    prices_g = [price for _, price in curve_g]
    assert prices_g == sorted(prices_g)

    # A mayor WACC inicial, menor valor por acción
    curve_wacc = sensitivity_1d(
        mmm_inputs, mmm_params, "wacc_growth", [0.07, 0.0863, 0.10]
    )
    prices_wacc = [price for _, price in curve_wacc]
    assert prices_wacc == sorted(prices_wacc, reverse=True)

    # Matriz 2D con dimensiones correctas (filas=wacc, columnas=g)
    grid = sensitivity_2d(
        mmm_inputs,
        mmm_params,
        row_param="wacc_growth",
        row_values=[0.075, 0.0863, 0.095],
        col_param="g_growth",
        col_values=[0.04, 0.075, 0.10],
    )
    assert len(grid) == 3
    assert all(len(row) == 3 for row in grid)
    assert grid[1][1] == pytest.approx(87.4772, abs=1e-3)


def test_invalid_params_raise_value_error():
    with pytest.raises(ValueError):
        ValuationParams(
            g_growth=0.05,
            reinv_rate=0.2,
            wacc_growth=0.08,
            wacc_stable=0.03,
            g_stable=0.03,
        )
    with pytest.raises(ValueError):
        ValuationParams(
            g_growth=0.05,
            reinv_rate=0.2,
            wacc_growth=0.08,
            wacc_stable=0.07,
            years=0,
        )