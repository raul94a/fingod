# Generador de Prompts — Valoración de Farmacéuticas en Fase Clínica

Script en Python (`generar_prompts.py`) que lee las plantillas de los tres prompts del framework (**Fase 1A**, **Fase 1B** y **Fase 2**), sustituye paramétricamente los valores entre corchetes `[...]` y guarda los archivos finales listos para copiar y pegar en tu LLM.

* **Sin dependencias externas:** utiliza únicamente la librería estándar de Python 3.
* **Protección anti-error:** mantiene intactas las etiquetas de control del LLM (`[DATO NO VERIFICADO]`, `[NO CONSTA EN LOS FILINGS ADJUNTOS]` y `[NO CONSTA]`) y avisa en consola si queda algún parámetro sin sustituir.

---

## Estructura de carpetas

```text
.
├── generar_prompts.py
├── params.json                 # Parámetros de la empresa (opcional si usas CLI)
├── medicare_filtrado.csv       # Filas filtradas de tus CSV de CMS (para Fase 1B)
├── rNPV/                    #   Plantillas base (creadas con   --init)
│   ├── prompt_1A.md
│   ├── prompt_1B.md
│   └── prompt_2.md
└── outputs/                    # Prompts finales generados
    ├── {TICKER}_fase1A.md
    ├── {TICKER}_fase1B.md
    └── {TICKER}_fase2.md
```

---

## 1. Inicialización (solo la primera vez)

Ejecuta el siguiente comando para crear la carpeta `./prompts/` con las tres plantillas maestras y un archivo `params.json` de ejemplo:

```bash
python generar_prompts.py --init
```

*(Si los archivos ya existen, el script no los sobrescribe.)*

---

## 2. Flujo de trabajo recomendado (en 2 pasos)

Como la **Fase 1B** necesita los datos reales de Medicare que filtras tras obtener la lista de fármacos en la **Fase 1A**, la forma más cómoda de trabajar es:

### Paso A — Generar Fase 1A y Fase 2
```bash
python generar_prompts.py --fases 1A 2 \
  --ticker ACME \
  --nombre "Acme Therapeutics Inc." \
  --farmaco "ACM-101" \
  --precio "$12.40" \
  --catalizador "Q4 2026"
```
* Lanzas `./outputs/ACME_fase1A.md` en tu chat para obtener la tabla exacta de fármacos del *Standard of Care*.
* En paralelo o después, lanzas `./outputs/ACME_fase2.md` adjuntando el último **10-Q / 10-K** (y cualquier 8-K, 424B5 o DEF 14A adicional que quieras incluir).

### Paso B — Filtrar tu CSV de Medicare y generar Fase 1B
Una vez filtrados los fármacos en tu CSV oficial de CMS y guardadas esas filas en un archivo (ej. `medicare_filtrado.csv`), genera el Prompt 1B:

```bash
python generar_prompts.py --fases 1B \
  --ticker ACME \
  --medicare-file ./medicare_filtrado.csv
```
* Pegas `./outputs/ACME_fase1B.md` en el chat para completar los apartados 1.1 a 1.7 con tus cifras reales de Medicare.

---

## 3. Uso alternativo con `params.json` (generar las 3 fases a la vez)

Si ya tienes todos los datos (incluido el archivo de Medicare filtrado), edita `params.json`:

```json
{
  "ticker": "ACME",
  "nombre_empresa": "Acme Therapeutics Inc.",
  "farmaco": "ACM-101",
  "precio_actual": "$12.40",
  "catalizador": "Q4 2026",
  "medicare_csv_file": "./medicare_filtrado.csv",
  "medicare_texto": "",
  "extra_placeholders": {}
}
```

Y ejecuta:

```bash
python generar_prompts.py --params params.json
```

*(Nota: cualquier argumento que pases por línea de comandos tiene prioridad sobre lo escrito en `params.json`.)*

---

## 4. Referencia de opciones CLI

| Argumento | Descripción | Valor por defecto |
| :--- | :--- | :--- |
| `--init` | Crea `./prompts/` con las 3 plantillas y `params.json`. | — |
| `--params` | Ruta al archivo JSON de parámetros. | `None` |
| `--fases` | Fases a generar: `1A`, `1B`, `2` o `ALL`. | `ALL` |
| `--ticker` | Ticker de la empresa (nombra los archivos en `./outputs/`). | — |
| `--nombre` | Nombre completo de la compañía. | — |
| `--farmaco` | Nombre del activo o `"TODO EL PIPELINE"`. | — |
| `--precio` | Cotización actual (ej. `"$12.40"`). | — |
| `--catalizador` | Fecha o trimestre del próximo catalizador (ej. `"Q4 2026"`). | — |
| `--medicare-file` | Ruta al archivo CSV/TXT con las filas filtradas de Medicare. | — |
| `--prompts-dir` | Carpeta donde residen las plantillas. | `./prompts` |
| `--outputs-dir` | Carpeta donde se guardan los prompts generados. | `./outputs` |
| `--prompt-1a` / `-1b` / `-2` | Rutas personalizadas a plantillas concretas. | — |

---

## 5. Checklist manual de auditoría (antes de pasar a tu Excel de rNPV)

Para mantener una seguridad equivalente al análisis 100% manual:
1. **EDGAR (30 s):** Comprueba que no exista un **8-K** o **424B5** de ampliación de capital posterior a la fecha de cierre del 10-Q/10-K que adjuntaste.
2. **Citas (`Ctrl+F`):** Verifica en tu filing las notas y páginas citadas en las tablas de la Sección 2.
3. **Barrido contra omisiones (6 palabras clave en el 10-Q/10-K):** busca rápidamente `royalt`, `milestone`, `warrant`, `Black-Scholes`, `right of first` y `at-the-market`.