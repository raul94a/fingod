#!/usr/bin/env python3
"""
Generador paramétrico de prompts para valoración de farmacéuticas en fase clínica.

Lee las plantillas de los tres prompts (1A, 1B y 2) desde disco, sustituye los
parámetros entre corchetes [...] (protegiendo las etiquetas de control del LLM)
y guarda los resultados en:
    ./outputs/{TICKER}_fase1A.md
    ./outputs/{TICKER}_fase1B.md
    ./outputs/{TICKER}_fase2.md

Uso rápido:
    1) Crear plantillas y JSON de ejemplo (solo la primera vez):
       python generar_prompts.py --init

    2) Ejecutar usando un archivo de parámetros JSON:
       python generar_prompts.py --params params.json

    3) O pasando los parámetros directamente por línea de comandos:
       python generar_prompts.py \
           --ticker XYZ \
           --nombre "XYZ Therapeutics" \
           --farmaco "XYZ-101" \
           --precio "$14.50" \
           --catalizador "Q4 2026" \
           --medicare-file ./medicare_filtrado.csv
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, Tuple

# Etiquetas literales de control dentro de los prompts que NUNCA deben sustituirse
PROTECTED_BRACKETS = {
    "[DATO NO VERIFICADO]",
    "[NO CONSTA EN LOS FILINGS ADJUNTOS]",
    "[NO CONSTA]",
}

# Definición de los 3 prompts: clave interna -> (archivo plantilla por defecto, numero, letra)
PROMPT_SPECS: Dict[str, Tuple[str, str, str]] = {
    "1A": ("prompt_1A.md", "1", "A"),
    "1B": ("prompt_1B.md", "1", "B"),
    "2": ("prompt_2.md", "2", ""),
}

DEFAULT_TEMPLATES: Dict[str, str] = {
    "prompt_1A.md": """Actúa como un analista senior de biotecnología e investigación clínica. Vamos a empezar la Sección 1 para una sola compañía.

- Empresa / Ticker: [NOMBRE Y TICKER]
- Fármaco(s) a valorar: [NOMBRE DEL ACTIVO O "TODO EL PIPELINE"]

TAREA ÚNICA DE ESTE TURNO:
No redactes todavía el análisis completo ni calcules valoraciones. Devuelve únicamente:
1. Enfermedad objetivo y subtipos/biomarcadores relevantes.
2. Lista exacta de TODOS los fármacos ya aprobados que forman el Estándar de Cuidado (Standard of Care) y comparables directos por subtipo (incluyendo off-label si es first-in-class), en una tabla con estas columnas:
   | Fármaco (Marca comercial) | Principio activo (Genérico) | Subtipo | Compañía | Vía de administración | Parte de Medicare (Part B / Part D) | Código HCPCS (si es Part B) |

Regla: si algún dato no es verificable en fuentes primarias (FDA, guías clínicas), escribe "[DATO NO VERIFICADO]".
Detente tras la tabla para que yo filtre estos fármacos en mis CSV de Medicare y te pegue los datos reales.
""",
    "prompt_1B.md": """Aquí tienes los datos reales extraídos directamente de mis CSV de Medicare Part B y/o Part D para los comparables que identificaste:

[PEGAR AQUÍ LAS FILAS DE TU CSV DE MEDICARE]

Con estos datos oficiales (no los modifiques ni los sustituyas por cifras de internet), completa los apartados 1.1 a 1.7 de investigación clínica, competitiva y propiedad intelectual.

REGLAS ESTRICTAS:
1. Si un dato no aparece en fuentes primarias verificables (ClinicalTrials.gov, FDA, EMA, literatura médica o SEC), escribe "[DATO NO VERIFICADO]". Cita fuente y fecha en cada cifra.
2. En los datos de Medicare Part D que te he pegado, usa siempre la fila "Overall" (nunca sumes fabricantes) y ten en cuenta que es gasto bruto antes de rebates.
3. NO calcules Peak Sales, finanzas ni rNPV.

ENTREGA ESTOS APARTADOS:
- 1.1 Plataforma y pipeline: tecnología, fase clínica actual del activo objetivo y resto del pipeline relevante.
- 1.2 Enfermedades objetivo, subtipos y tabla consolidada de Medicare: organiza los datos que te he pegado (gasto total, beneficiarios, gasto medio/beneficiario y coste por unidad/dosis o ASP) y añade una nota breve indicando qué peso aproximado tiene la población Medicare (≥65 años) sobre el total de pacientes de esta enfermedad en EE. UU.
- 1.3 Prevalencia/Incidencia (EE. UU., Europa y Japón) y catalizadores: diferencia claramente prevalencia de incidencia, propón el embudo epidemiológico preliminar en EE. UU. (N_US = Población × % Diagnosticados × % Subgrupo × % Tratados elegibles) y lista los próximos catalizadores con fecha o trimestre estimado.
- 1.4 Estándar de cuidado y competencia en desarrollo: competidores clínicos por fase y mecanismo.
- 1.5 Evidencia clínica propia y fracasos de clase:
  * Datos propios publicados (nombre del ensayo, fase, eficacia, seguridad).
  * Fracasos históricos de la misma clase o diana (nombre del ensayo, compañía y motivo exacto de discontinuación: eficacia o seguridad).
  * Rango orientativo de PoS por fase restante basado en esos precedentes (yo fijaré la PoS definitiva en mi Excel).
- 1.6 Moat y vulnerabilidades: vía de administración, conveniencia y riesgos comerciales, regulatorios o industriales/CDMO (incluyendo aranceles o bloqueos en países de fabricación).
- 1.7 Propiedad intelectual, exclusividad y licencias:
  * Expiración de la patente principal (composición de materia), posibles extensiones y exclusividad regulatoria.
  * Derechos territoriales: confirma si la compañía controla el 100% de EE. UU., Europa y Japón o si hay geografías licenciadas.
  * Cláusulas de licencia: pagos por hitos (milestones) y % de royalties sobre Ventas Netas pagaderos a universidades o licenciantes.

Cierra con una tabla breve de "Inputs de Sección 1 listos para Excel" (N_US preliminar, Derechos Ex-US Sí/No, % Royalties sobre Ventas Netas, Año LOE, Próximo catalizador y rango orientativo de PoS).
""",
    "prompt_2.md": """Actúa como un analista financiero especialista en biotech y auditoría de filings de la SEC. Completa únicamente la Sección 2 (Apartados 2.1 a 2.5) utilizando EXCLUSIVAMENTE los SEC filings que te adjunto en este mensaje (puede ser un único 10-Q o 10-K, o varios documentos complementarios como 8-K, 424B5, S-3/F-3, DEF 14A, 13D/13G, Form 4, 20-F o 6-K).

- Empresa / Ticker: [NOMBRE Y TICKER]
- Cotización actual: [$ PRECIO ACTUAL]
- Fecha estimada del próximo catalizador (de Sección 1): [TRIMESTRE / AÑO]

REGLAS ESTRICTAS:
1. Inventario y orden cronológico: Antes de empezar, lista los filings adjuntos ordenados del más reciente al más antiguo (tipo de documento, fecha de cierre y fecha de presentación).
2. Prioridad entre documentos:
   - Los hechos posteriores (8-K, 424B5, 6-K o nota Subsequent Events) prevalecen siempre sobre cifras anteriores de caja, deuda, acciones o programas ATM/Shelf.
   - Si el 10-Q más reciente omite un desglose estructural (ej. tabla de opciones por tramos de strike, cláusulas de warrants, licencias o gobernanza) y he adjuntado un 10-K, 20-F o DEF 14A, toma el dato de ese documento e indica claramente su fecha anterior.
3. Cero invención: Extrae TODAS las cifras exclusivamente de los archivos adjuntos, citando en cada fila el filing exacto, fecha y nota/página para auditoría con Ctrl+F. Si un dato no figura en ninguno de los archivos adjuntos, escribe exactamente "[NO CONSTA EN LOS FILINGS ADJUNTOS]". PROHIBIDO inventar cifras, poner 0 por falta de datos o rellenar de memoria.
4. Acciones básicas: Usa la cifra de portada del último 10-Q/10-K/20-F ajustada por emisiones posteriores confirmadas en Subsequent Events, 8-K o 424B5. NUNCA uses el promedio ponderado ni las diluted shares de la cuenta de pérdidas y ganancias.
5. Divisa y ADS: Si es empresa extranjera (20-F/6-K), especifica el ratio de ADS a acción ordinaria y unifica todas las cifras (caja, acciones, strikes y precios) a la misma unidad desde el principio.
6. Operating leases: Anótalos solo como nota informativa; NO los restes de la Caja Neta para evitar doble conteo con el gasto operativo. Resta únicamente deuda financiera y finance leases fuera del gasto recurrente.
7. Sin duplicidades: No sumes el efectivo de ejercicio de opciones aparte a la caja, y no cuentes la deuda convertible dos veces (o resta como deuda o se convierte en acciones, nunca ambas).
8. No calcules Peak Sales ni rNPV.

ENTREGABLES OBLIGATORIOS:

2.0. Inventario de filings analizados (del más reciente al más antiguo).

2.1. Tesorería, deuda y Caja Neta:
- Caja, equivalentes e inversiones a corto plazo (ajustando por captaciones netas posteriores si hay un 8-K/424B5 adjunto), deuda financiera no convertida y Caja Neta resultante (+ nota breve sobre operating leases relevantes).

2.2. Cash burn real (ajustado por SBC) y cash runway:
- Cruza cuenta de resultados y Estado de Flujos de Efectivo (Cash Flow from Operations) para descontar SBC y depreciaciones/amortizaciones.
- Calcula el burn trimestral real, proyecta el resto del año, estima el cash runway en trimestres/años (incorporando caja nueva si hubo ampliación posterior) y compáralo con la guía oficial de caja de la directiva.

2.3. Estructura de capital diluida:
- Aplica TSM sobre las opciones/warrants en dinero a la cotización actual (usando tabla por tramos de strike si consta en los filings adjuntos, o WAEP avisando que es aproximación). Revisa si los warrants tienen cláusula Black-Scholes ante buyout o si la deuda convertible tiene capped calls / make-whole.
- Entrega esta tabla exacta:

| Componente | Unidad / Ratio | Cantidad bruta | Strike / WAEP | Hoy (FD_hoy) | Buyout (tramos para mi Excel) | Fallo / Caja (S_base) | Filing, fecha y nota/pág. |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Acciones básicas | | | — | | | | |
| Pre-funded warrants (PFWs) | | | nominal | | | | |
| Preferentes convertibles | | | | | | | |
| RSUs / PSUs pendientes | | | $0 | | | | |
| Opciones (TSM) | | | | | | 0 | |
| Warrants ordinarios (TSM / BS) | | | | | | 0 | |
| Deuda convertible | | | | | | 0 (es deuda) | |
| **TOTAL** | | | | **FD_hoy** | *(tramos arriba)* | **S_base** | |

2.4. Riesgo de dilución inmediata:
- Comprueba Shelf S-3/F-3 vigente (y si aplica regla Baby Shelf por float < $75M), cupo libre y uso del ATM/ELOC en los últimos 2 trimestres, y el funding gap respecto al catalizador (colchón mínimo exigible: 6-12 meses post-dato).

| Factor | Dato / Importe disponible | Lectura práctica | Filing, fecha y nota/pág. |
| :--- | :--- | :--- | :--- |
| Shelf S-3 / F-3 | | | |
| Programa ATM / ELOC | | | |
| Funding gap pre-catalizador | | | |
| Semáforo de dilución inmediata | Bajo / Medio / Alto | | |

2.5. Insiders, gobernanza y blindajes anti-OPA:
- Separa acciones reales de opciones, compras en mercado abierto de ventas automáticas 10b5-1, y blindajes estándar de Delaware (staggered board, blank-check preferred, Sección 203 — no alarmar por ellos) de frenos reales (doble clase de voto, accionista controlador >30-50%, poison pill activa o ROFR/ROFN de un socio). Si no constan en los filings adjuntos, márcalo sin inventar.

| Factor | Dato / Hallazgo clave | Impacto en un posible buyout | Filing, fecha y nota/pág. |
| :--- | :--- | :--- | :--- |
| Propiedad insiders y Form 4 | | | |
| Fondos especialistas (13D/13G) | | | |
| Perfil CEO e incentivos CoC | | | |
| Blindajes y bloqueos reales | | | |
| Predisposición a buyout | Alta / Media / Baja / [NO CONSTA] | | — |

2.6. Cierre para auditoría rápida y puente con Sección 1:
- Lista brevemente qué campos quedaron como "[NO CONSTA EN LOS FILINGS ADJUNTOS]" y qué filing concreto de EDGAR necesitaría subir solo si decido profundizar en esta empresa.
- Si alguno de los filings adjuntos (ej. 10-K, 20-F u 8-K) incluye datos verificables de patentes (LOE), derechos territoriales Ex-US o % de royalties sobre Ventas Netas del punto 1.7, añádelos aquí con nota y página para contrastar la Sección 1.
""",
}

EXAMPLE_PARAMS = {
    "ticker": "ACME",
    "nombre_empresa": "Acme Therapeutics Inc.",
    "farmaco": "ACM-101",
    "precio_actual": "$12.40",
    "catalizador": "Q4 2026",
    "medicare_csv_file": "./medicare_filtrado.csv",
    "medicare_texto": "",
    "extra_placeholders": {}
}


def init_workspace(prompts_dir: Path, params_path: Path) -> None:
    """Crea la carpeta de plantillas con los 3 prompts y un params.json de ejemplo."""
    prompts_dir.mkdir(parents=True, exist_ok=True)
    for filename, content in DEFAULT_TEMPLATES.items():
        target = prompts_dir / filename
        if not target.exists():
            target.write_text(content, encoding="utf-8")
            print(f"[INIT] Creada plantilla: {target}")
        else:
            print(f"[INIT] Ya existe (no sobrescrita): {target}")

    if not params_path.exists():
        params_path.write_text(
            json.dumps(EXAMPLE_PARAMS, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"[INIT] Creado archivo de parámetros de ejemplo: {params_path}")
    else:
        print(f"[INIT] Ya existe (no sobrescrito): {params_path}")


def load_medicare_content(medicare_file: str | None, medicare_text: str | None) -> str | None:
    """Carga los datos filtrados de Medicare desde un archivo o desde texto directo."""
    if medicare_file:
        path = Path(medicare_file)
        if not path.exists():
            raise FileNotFoundError(f"No se encuentra el archivo de Medicare: {path}")
        return path.read_text(encoding="utf-8").strip()
    if medicare_text and medicare_text.strip():
        return medicare_text.strip()
    return None


def build_replacements(cfg: dict) -> Dict[str, str]:
    """Construye el diccionario exacto de corchetes -> valor sustituido."""
    ticker = str(cfg.get("ticker", "")).strip().upper()
    nombre = str(cfg.get("nombre_empresa", "")).strip()
    nombre_y_ticker = f"{nombre} ({ticker})" if (nombre and ticker) else (nombre or ticker)

    replacements: Dict[str, str] = {}
    if nombre_y_ticker:
        replacements["[NOMBRE Y TICKER]"] = nombre_y_ticker
    if cfg.get("farmaco"):
        replacements['[NOMBRE DEL ACTIVO O "TODO EL PIPELINE"]'] = str(cfg["farmaco"]).strip()
    if cfg.get("precio_actual"):
        replacements["[$ PRECIO ACTUAL]"] = str(cfg["precio_actual"]).strip()
    if cfg.get("catalizador"):
        replacements["[TRIMESTRE / AÑO]"] = str(cfg["catalizador"]).strip()

    medicare_data = load_medicare_content(
        cfg.get("medicare_csv_file"), cfg.get("medicare_texto")
    )
    if medicare_data is not None:
        replacements["[PEGAR AQUÍ LAS FILAS DE TU CSV DE MEDICARE]"] = medicare_data

    # Permite sustituir cualquier corchete adicional personalizado definido en params.json
    extra = cfg.get("extra_placeholders") or {}
    for k, v in extra.items():
        key = k if (k.startswith("[") and k.endswith("]")) else f"[{k}]"
        if key in PROTECTED_BRACKETS:
            continue
        replacements[key] = str(v)

    return replacements


def substitute_placeholders(text: str, replacements: Dict[str, str]) -> Tuple[str, list[str]]:
    """Sustituye corchetes de parámetros y devuelve el texto + posibles placeholders sin resolver."""
    result = text
    for placeholder, value in replacements.items():
        if placeholder in PROTECTED_BRACKETS:
            continue
        result = result.replace(placeholder, value)

    # Detecta cualquier otro [TEXTO] que haya quedado sin sustituir (ignorando etiquetas protegidas)
    remaining = []
    for match in re.findall(r"\[[^\[\]\n]+\]", result):
        if match not in PROTECTED_BRACKETS and match not in remaining:
            remaining.append(match)
    return result, remaining


def sanitize_ticker(ticker: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "", ticker.strip().upper())
    if not cleaned:
        raise ValueError("Debes proporcionar un TICKER válido para nombrar los archivos de salida.")
    return cleaned


def resolve_phases(raw_phases: Iterable[str]) -> list[str]:
    selected = []
    for p in raw_phases:
        norm = p.strip().upper()
        if norm == "ALL":
            return ["1A", "1B", "2"]
        if norm not in PROMPT_SPECS:
            raise ValueError(f"Fase no reconocida: {p}. Usa: 1A, 1B, 2 o ALL.")
        if norm not in selected:
            selected.append(norm)
    return selected


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sustituye parámetros entre corchetes en los 3 prompts biotech y guarda en ./outputs/{TICKER}_fase{NUMERO}[LETRA].md"
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="Crea ./prompts/ con las 3 plantillas base y un params.json de ejemplo.",
    )
    parser.add_argument(
        "--prompts-dir",
        default="./prompts",
        help="Carpeta donde están prompt_1A.md, prompt_1B.md y prompt_2.md (por defecto: ./prompts).",
    )
    parser.add_argument(
        "--outputs-dir",
        default="./outputs",
        help="Carpeta de salida (por defecto: ./outputs).",
    )
    parser.add_argument(
        "--params",
        default=None,
        help="Ruta a un archivo JSON con los parámetros (opcional si se pasan por CLI).",
    )
    parser.add_argument(
        "--fases",
        nargs="+",
        default=["ALL"],
        help="Fases a generar: 1A 1B 2 o ALL (por defecto: ALL).",
    )
    parser.add_argument("--ticker", help="Ticker de la empresa (ej. ACME).")
    parser.add_argument("--nombre", help="Nombre completo de la empresa.")
    parser.add_argument("--farmaco", help='Fármaco objetivo o "TODO EL PIPELINE".')
    parser.add_argument("--precio", help='Cotización actual (ej. "$12.40").')
    parser.add_argument("--catalizador", help='Próximo catalizador (ej. "Q4 2026").')
    parser.add_argument(
        "--medicare-file",
        help="Ruta al archivo CSV/TXT con las filas filtradas de Medicare para el Prompt 1B.",
    )
    parser.add_argument(
        "--prompt-1a", help="Ruta alternativa al archivo plantilla del Prompt 1A."
    )
    parser.add_argument(
        "--prompt-1b", help="Ruta alternativa al archivo plantilla del Prompt 1B."
    )
    parser.add_argument(
        "--prompt-2", help="Ruta alternativa al archivo plantilla del Prompt 2."
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    prompts_dir = Path(args.prompts_dir)
    outputs_dir = Path(args.outputs_dir)

    if args.init:
        init_workspace(prompts_dir, Path(args.params or "params.json"))
        return 0

    cfg: dict = {}
    if args.params:
        params_path = Path(args.params)
        if not params_path.exists():
            print(f"[ERROR] No existe el archivo de parámetros: {params_path}", file=sys.stderr)
            return 1
        cfg = json.loads(params_path.read_text(encoding="utf-8"))

    # Los argumentos CLI tienen prioridad sobre params.json
    cli_overrides = {
        "ticker": args.ticker,
        "nombre_empresa": args.nombre,
        "farmaco": args.farmaco,
        "precio_actual": args.precio,
        "catalizador": args.catalizador,
        "medicare_csv_file": args.medicare_file,
    }
    for k, v in cli_overrides.items():
        if v is not None:
            cfg[k] = v

    try:
        ticker = sanitize_ticker(str(cfg.get("ticker", "")))
        phases = resolve_phases(args.fases)
        replacements = build_replacements(cfg)
    except (ValueError, FileNotFoundError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    custom_paths = {
        "1A": args.prompt_1a,
        "1B": args.prompt_1b,
        "2": args.prompt_2,
    }

    outputs_dir.mkdir(parents=True, exist_ok=True)

    for phase in phases:
        default_name, numero, letra = PROMPT_SPECS[phase]
        template_path = Path(custom_paths[phase]) if custom_paths[phase] else (prompts_dir / default_name)

        if not template_path.exists():
            print(
                f"[ERROR] No se encontró la plantilla para fase {phase}: {template_path}. "
                f"Ejecuta primero `python {Path(__file__).name} --init` o indica la ruta.",
                file=sys.stderr,
            )
            return 1

        template_text = template_path.read_text(encoding="utf-8")
        rendered, remaining = substitute_placeholders(template_text, replacements)

        out_name = f"{ticker}_fase{numero}{letra}.md"
        out_path = outputs_dir / out_name
        out_path.write_text(rendered, encoding="utf-8")

        status = "OK" if not remaining else f"AVISO - corchetes pendientes: {remaining}"
        print(f"[{status}] {template_path} -> {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
