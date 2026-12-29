#!/usr/bin/env python3
"""
Genera el prompt de Fase 1A leyendo la plantilla prompt_1A.md,
sustituyendo los corchetes de parámetros y guardando el resultado en:
    ./outputs/{TICKER}_fase1A.md

Ejemplo de uso:
    python fase1A.py --ticker ACME --nombre "Acme Therapeutics" --farmaco "ACM-101"
"""

import argparse
import re
import sys
from pathlib import Path

PROTECTED = {"[DATO NO VERIFICADO]"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Genera ./outputs/{TICKER}_fase1A.md a partir de prompt_1A.md"
    )
    parser.add_argument("--ticker", required=True, help="Ticker de la empresa (ej. ACME)")
    parser.add_argument("--nombre", default="", help="Nombre completo de la empresa (opcional)")
    parser.add_argument(
        "--farmaco",
        default="TODO EL PIPELINE",
        help='Nombre del fármaco o "TODO EL PIPELINE" (por defecto: TODO EL PIPELINE)',
    )
    parser.add_argument(
        "--plantilla",
        default="./rNPV/fase1A.md",
        help="Ruta al archivo plantilla de Fase 1A (por defecto: ./rNPV/fase1A.md)",
    )
    parser.add_argument(
        "--outputs-dir",
        default="./outputs",
        help="Carpeta de salida (por defecto: ./outputs)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    ticker = re.sub(r"[^A-Za-z0-9._-]+", "", args.ticker.strip().upper())
    if not ticker:
        print("[ERROR] Ticker no válido.", file=sys.stderr)
        return 1

    template_path = Path(args.plantilla)
    if not template_path.exists():
        print(f"[ERROR] No existe la plantilla: {template_path}", file=sys.stderr)
        return 1

    nombre = args.nombre.strip()
    nombre_y_ticker = f"{nombre} ({ticker})" if nombre else ticker

    replacements = {
        "[NOMBRE Y TICKER]": nombre_y_ticker,
        '[NOMBRE DEL ACTIVO O "TODO EL PIPELINE"]': args.farmaco.strip(),
    }

    text = template_path.read_text(encoding="utf-8")
    for placeholder, value in replacements.items():
        text = text.replace(placeholder, value)

    # Comprobar que no haya quedado ningún corchete sin sustituir (salvo etiquetas protegidas)
    pending = [
        m for m in re.findall(r"\[[^\[\]\n]+\]", text)
        if m not in PROTECTED
    ]

    outputs_dir = Path(args.outputs_dir)
    outputs_dir.mkdir(parents=True, exist_ok=True)
    out_path = outputs_dir / f"{ticker}_fase1A.md"
    out_path.write_text(text, encoding="utf-8")

    if pending:
        print(f"[AVISO] Guardado {out_path} con corchetes pendientes: {pending}")
    else:
        print(f"[OK] Generado: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())