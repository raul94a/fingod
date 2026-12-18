from dataclasses import dataclass, replace


@dataclass(frozen=True)
class CompanyInputs:
    """Hechos objetivos del año base (misma unidad monetaria, p. ej. USD o $M)."""

    base_nopat: float           # EBIT(1 - t) del año 0
    total_cash: float           # Tesorería total (efectivo + inversiones corto plazo)
    total_debt: float           # Deuda financiera total
    shares_outstanding: float   # Acciones en circulación
    stock_options_value: float = 0.0
    long_term_investments: float = 0.0


@dataclass(frozen=True)
class ValuationParams:
    """Supuestos configurables para el DCF en dos etapas (Damodaran)."""

    g_growth: float             # Crecimiento anual de NOPAT años 1..N (ej. 0.075)
    reinv_rate: float           # Tasa de reinversión años 1..N (ej. 0.30)
    wacc_growth: float          # Coste de capital fase de crecimiento (ej. 0.0863)
    wacc_stable: float          # Coste de capital perpetuo (ej. 0.0671)
    g_stable: float = 0.03      # Crecimiento perpetuo (<= Rf)
    years: int = 5
    stable_roic: float | None = None  # Si es None, asume ROIC estable = WACC estable

    def __post_init__(self) -> None:
        if self.years < 1:
            raise ValueError("years debe ser >= 1.")
        if self.wacc_stable <= self.g_stable:
            raise ValueError(
                f"wacc_stable ({self.wacc_stable:.4f}) debe ser mayor que "
                f"g_stable ({self.g_stable:.4f})."
            )
        if self.wacc_growth <= -1.0:
            raise ValueError("wacc_growth debe ser > -1.0.")

    @property
    def stable_reinvestment_rate(self) -> float:
        """Tasa de reinversión en fase estable = g_estable / ROIC_estable."""
        roic = self.stable_roic if self.stable_roic is not None else self.wacc_stable
        if roic <= 0:
            raise ValueError("stable_roic debe ser > 0.")
        return self.g_stable / roic


@dataclass(frozen=True)
class YearlyProjection:
    year: int
    nopat: float
    reinvestment: float
    fcff: float
    pv_fcff: float


@dataclass(frozen=True)
class DCFResult:
    projections: tuple[YearlyProjection, ...]
    terminal_nopat: float
    terminal_fcff: float
    terminal_value: float
    pv_terminal_value: float
    pv_explicit_fcff: float
    operating_value: float
    equity_value: float
    value_per_share: float


def run_dcf(inputs: CompanyInputs, params: ValuationParams) -> DCFResult:
    """Ejecuta el DCF en dos etapas (Damodaran) y devuelve el valor intrínseco a HOY."""
    if inputs.shares_outstanding <= 0:
        raise ValueError("shares_outstanding debe ser > 0.")

    projections: list[YearlyProjection] = []
    current_nopat = inputs.base_nopat

    for t in range(1, params.years + 1):
        current_nopat *= 1.0 + params.g_growth
        reinvestment = current_nopat * params.reinv_rate
        fcff = current_nopat - reinvestment
        pv_fcff = fcff / ((1.0 + params.wacc_growth) ** t)
        projections.append(
            YearlyProjection(
                year=t,
                nopat=current_nopat,
                reinvestment=reinvestment,
                fcff=fcff,
                pv_fcff=pv_fcff,
            )
        )

    # Año N+1 y Valor Residual al final del año N
    terminal_nopat = current_nopat * (1.0 + params.g_stable)
    terminal_fcff = terminal_nopat * (1.0 - params.stable_reinvestment_rate)
    terminal_value = terminal_fcff / (params.wacc_stable - params.g_stable)

    # Descuento a HOY (año 0) con WACC de la fase inicial elevado a N
    pv_terminal_value = terminal_value / ((1.0 + params.wacc_growth) ** params.years)
    pv_explicit_fcff = sum(p.pv_fcff for p in projections)
    operating_value = pv_explicit_fcff + pv_terminal_value

    # Puente al accionista (Atar los cabos sueltos)
    equity_value = (
        operating_value
        + inputs.total_cash
        + inputs.long_term_investments
        - inputs.total_debt
        - inputs.stock_options_value
    )
    value_per_share = equity_value / inputs.shares_outstanding

    return DCFResult(
        projections=tuple(projections),
        terminal_nopat=terminal_nopat,
        terminal_fcff=terminal_fcff,
        terminal_value=terminal_value,
        pv_terminal_value=pv_terminal_value,
        pv_explicit_fcff=pv_explicit_fcff,
        operating_value=operating_value,
        equity_value=equity_value,
        value_per_share=value_per_share,
    )


def sensitivity_1d(
    inputs: CompanyInputs,
    base_params: ValuationParams,
    param_name: str,
    values: list[float],
) -> list[tuple[float, float]]:
    """Calcula el valor intrínseco por acción variando un único parámetro."""
    return [
        (v, run_dcf(inputs, replace(base_params, **{param_name: v})).value_per_share)
        for v in values
    ]


def sensitivity_2d(
    inputs: CompanyInputs,
    base_params: ValuationParams,
    row_param: str,
    row_values: list[float],
    col_param: str,
    col_values: list[float],
) -> list[list[float]]:
    """Genera una matriz 2D de valor por acción cruzando dos parámetros (ej. WACC vs g)."""
    return [
        [
            run_dcf(
                inputs, replace(base_params, **{row_param: rv, col_param: cv})
            ).value_per_share
            for cv in col_values
        ]
        for rv in row_values
    ]


def reverse_dcf_growth(
    inputs: CompanyInputs,
    base_params: ValuationParams,
    market_price: float,
    low: float = -0.30,
    high: float = 0.60,
    tol: float = 1e-6,
    max_iter: int = 100,
) -> float:
    """
    DCF inverso: despeja por bisección qué tasa g_growth hace que el valor
    intrínseco por acción iguale al precio de mercado actual.
    """

    def diff(g: float) -> float:
        return run_dcf(inputs, replace(base_params, g_growth=g)).value_per_share - market_price

    f_low = diff(low)
    f_high = diff(high)
    if f_low * f_high > 0:
        raise ValueError(
            f"El precio {market_price:.2f} queda fuera del rango de crecimiento "
            f"[{low:.1%}, {high:.1%}]."
        )

    for _ in range(max_iter):
        mid = (low + high) / 2.0
        f_mid = diff(mid)
        if abs(f_mid) < tol or (high - low) / 2.0 < tol:
            return mid
        if f_low * f_mid <= 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid
    return (low + high) / 2.0