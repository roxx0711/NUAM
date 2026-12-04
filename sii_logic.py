"""
Lógica tributaria SII y homologación de columnas para el Mantenedor de Calificaciones Tributarias (nuam).
Soporta DJ 1948 (Certificado N° 70) y DJ 1949 / DJ 1922 (Certificado N° 44).
"""

from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime
import csv
import io

EIGHT_DECIMALS = Decimal("0.00000001")

# Homologación oficial de columnas 8 a 37 según Documento Guía / SII
SII_COLUMNS = [
    {
        "col": 8,
        "key": "f08",
        "dj1922": 13,
        "name": "Con crédito por IDPC generados a contar del 01.01.2017",
        "short": "IDPC >= 01.01.2017",
        "group": "Afectos IGC/IA",
    },
    {
        "col": 9,
        "key": "f09",
        "dj1922": 14,
        "name": "Con crédito por IDPC acumulados hasta el 31.12.2016",
        "short": "IDPC <= 31.12.2016",
        "group": "Afectos IGC/IA",
    },
    {
        "col": 10,
        "key": "f10",
        "dj1922": 15,
        "name": "Con derecho a crédito por pago de IDPC voluntario",
        "short": "IDPC Voluntario",
        "group": "Afectos IGC/IA",
    },
    {
        "col": 11,
        "key": "f11",
        "dj1922": 16,
        "name": "Sin derecho a crédito",
        "short": "Sin derecho a crédito",
        "group": "Afectos IGC/IA",
    },
    {
        "col": 12,
        "key": "f12",
        "dj1922": 17,
        "name": "Rentas provenientes del registro RAP y Diferencia Inicial de sociedad acogida al ex Art. 14 TER A) LIR",
        "short": "Registro RAP / 14 TER A",
        "group": "Rentas Con Tributación Cumplida",
    },
    {
        "col": 13,
        "key": "f13",
        "dj1922": 18,
        "name": "Otras rentas percibidas Sin Prioridad en su orden de imputación",
        "short": "Otras rentas s/prioridad",
        "group": "Rentas Con Tributación Cumplida",
    },
    {
        "col": 14,
        "key": "f14",
        "dj1922": 19,
        "name": "Exceso Distribuciones Desproporcionadas (N°9 Art.14 A)",
        "short": "Exceso Dist. Desprop.",
        "group": "Rentas Con Tributación Cumplida",
    },
    {
        "col": 15,
        "key": "f15",
        "dj1922": 20,
        "name": "Utilidades afectadas con impuesto sustitutivo al FUT (ISFUT) Ley N°20.780",
        "short": "ISFUT Ley 20.780",
        "group": "Rentas Con Tributación Cumplida",
    },
    {
        "col": 16,
        "key": "f16",
        "dj1922": 21,
        "name": "Rentas generadas hasta el 31.12.1983 y/o utilidades afectadas con impuesto sustitutivo al FUT (ISFUT) LEY N°21.210",
        "short": "Rentas <=1983 / ISFUT 21.210",
        "group": "Rentas Con Tributación Cumplida",
    },
    {
        "col": 17,
        "key": "f17",
        "dj1922": 22,
        "name": "Rentas Exentas de Impuesto Global Complementario (IGC) (Artículo 11, Ley 18.401), Afectas a Impuesto Adicional",
        "short": "Exentas IGC Art.11",
        "group": "Rentas Exentas",
    },
    {
        "col": 18,
        "key": "f18",
        "dj1922": 23,
        "name": "Rentas Exentas de Impuesto Global Complementario (IGC) y/o Impuesto Adicional (IA)",
        "short": "Exentas IGC y/o IA",
        "group": "Rentas Exentas",
    },
    {
        "col": 19,
        "key": "f19",
        "dj1922": 24,
        "name": "Ingresos No Constitutivos de Renta",
        "short": "INR",
        "group": "Ingresos No Constitutivos de Renta",
    },
    {
        "col": 20,
        "key": "f20",
        "dj1922": 30,
        "name": "No Sujetos a Restitución generados Hasta el 31.12.2019 Sin derecho",
        "short": "NSR <=2019 S/Der.",
        "group": "Créditos >= 01.01.2017 (Afectas)",
    },
    {
        "col": 21,
        "key": "f21",
        "dj1922": 31,
        "name": "No Sujetos a Restitución generados Hasta el 31.12.2019 Con derecho",
        "short": "NSR <=2019 C/Der.",
        "group": "Créditos >= 01.01.2017 (Afectas)",
    },
    {
        "col": 22,
        "key": "f22",
        "dj1922": 32,
        "name": "No Sujetos a Restitución generados a contar del 01.01.2020 Sin derecho",
        "short": "NSR >=2020 S/Der.",
        "group": "Créditos >= 01.01.2017 (Afectas)",
    },
    {
        "col": 23,
        "key": "f23",
        "dj1922": 33,
        "name": "No Sujetos a Restitución generados a contar del 01.01.2020 Con derecho",
        "short": "NSR >=2020 C/Der.",
        "group": "Créditos >= 01.01.2017 (Afectas)",
    },
    {
        "col": 24,
        "key": "f24",
        "dj1922": 34,
        "name": "Sujeto a restitución sin derecho",
        "short": "SR >=2017 S/Der.",
        "group": "Créditos >= 01.01.2017 (Afectas)",
    },
    {
        "col": 25,
        "key": "f25",
        "dj1922": 35,
        "name": "Sujeto a restitución Con derecho",
        "short": "SR >=2017 C/Der.",
        "group": "Créditos >= 01.01.2017 (Afectas)",
    },
    {
        "col": 26,
        "key": "f26",
        "dj1922": 36,
        "name": "Sujeto a restitución Sin derecho (Rentas Exentas)",
        "short": "SR Exentas S/Der.",
        "group": "Créditos >= 01.01.2017 (Exentas)",
    },
    {
        "col": 27,
        "key": "f27",
        "dj1922": 37,
        "name": "Sujeto a restitución Con derecho (Rentas Exentas)",
        "short": "SR Exentas C/Der.",
        "group": "Créditos >= 01.01.2017 (Exentas)",
    },
    {
        "col": 28,
        "key": "f28",
        "dj1922": 38,
        "name": "Crédito IPE (Acumulados a contar del 01.01.2017)",
        "short": "Crédito IPE >=2017",
        "group": "Créditos >= 01.01.2017 (IPE)",
    },
    {
        "col": 29,
        "key": "f29",
        "dj1922": 39,
        "name": "Asociados a Rentas Afectas, sin derecho",
        "short": "Afectas <=2016 S/Der.",
        "group": "Créditos <= 31.12.2016",
    },
    {
        "col": 30,
        "key": "f30",
        "dj1922": 40,
        "name": "Asociados a Rentas Afectas, Con derecho",
        "short": "Afectas <=2016 C/Der.",
        "group": "Créditos <= 31.12.2016",
    },
    {
        "col": 31,
        "key": "f31",
        "dj1922": 41,
        "name": "Asociados a Rentas Exentas (artículo 11, Ley 18.401), sin derecho",
        "short": "Exentas Art.11 S/Der.",
        "group": "Créditos <= 31.12.2016",
    },
    {
        "col": 32,
        "key": "f32",
        "dj1922": 42,
        "name": "Asociados a Rentas Exentas (artículo 11, Ley 18.401), con derecho",
        "short": "Exentas Art.11 C/Der.",
        "group": "Créditos <= 31.12.2016",
    },
    {
        "col": 33,
        "key": "f33",
        "dj1922": 43,
        "name": "Crédito por IPE (Acumulados hasta el 31.12.2016)",
        "short": "Crédito IPE <=2016",
        "group": "Créditos <= 31.12.2016",
    },
    {
        "col": 34,
        "key": "f34",
        "dj1922": 44,
        "name": "Crédito por impuesto tasa adicional, Ex. Art. 21 LIR",
        "short": "Ex. Art. 21 LIR",
        "group": "Otros Créditos / Tasas",
    },
    {
        "col": 35,
        "key": "f35",
        "dj1922": 45,
        "name": "Tasa Efectiva del crédito del FUT (TEF)",
        "short": "TEF",
        "group": "Otros Créditos / Tasas",
    },
    {
        "col": 36,
        "key": "f36",
        "dj1922": 46,
        "name": "Tasa Efectiva del crédito del FUNT (TEX)",
        "short": "TEX",
        "group": "Otros Créditos / Tasas",
    },
    {
        "col": 37,
        "key": "f37",
        "dj1922": 47,
        "name": "Devolución de Capital Art. 17 N° 7 LIR",
        "short": "Devolución Capital Art.17",
        "group": "Otros Créditos / Tasas",
    },
]

FACTOR_KEYS = [c["key"] for c in SII_COLUMNS]
BASE_SUM_8_19_KEYS = [f"f{i:02d}" for i in range(8, 20)]
RULE_SUM_8_16_KEYS = [f"f{i:02d}" for i in range(8, 17)]

MARKETS = {
    "ACN": "Acciones",
    "CFI": "CFI",
    "FM": "Fondos mutuos",
}

MARKET_ALIASES = {
    "ACN": "ACN",
    "ACCIONES": "ACN",
    "CFI": "CFI",
    "FM": "FM",
    "FONDOS MUTUOS": "FM",
    "FONDOS_MUTUOS": "FM",
}


def normalize_market(value: str) -> str:
    if not value:
        return ""
    v = str(value).strip().upper()
    return MARKET_ALIASES.get(v, v if v in MARKETS else "")


def round8(val: Decimal) -> float:
    return float(val.quantize(EIGHT_DECIMALS, rounding=ROUND_HALF_UP))


def to_decimal(val, default=Decimal("0")) -> Decimal:
    if val is None or val == "":
        return default
    try:
        return Decimal(str(val).replace(",", "."))
    except Exception:
        raise ValueError(f"Valor numérico inválido: {val}")


def parse_date_flexible(date_str: str) -> str:
    """Acepta DD-MM-AAAA, DD/MM/AAAA o YYYY-MM-DD y retorna YYYY-MM-DD."""
    if not date_str or not str(date_str).strip():
        raise ValueError("Fecha de pago es obligatoria")
    s = str(date_str).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Formato de fecha inválido '{s}'. Use DD-MM-AAAA o YYYY-MM-DD")


def calculate_factors_from_amounts(amounts: dict) -> dict:
    """
    Calcula los factores (8 decimales) dividiendo cada monto por la suma de las columnas 8 a 19.
    """
    dec_amounts = {}
    for k in FACTOR_KEYS:
        dec_amounts[k] = to_decimal(amounts.get(k, 0))
        if dec_amounts[k] < 0:
            raise ValueError(f"El monto {k} no puede ser negativo")

    denom = sum(dec_amounts[k] for k in BASE_SUM_8_19_KEYS)
    if denom <= 0:
        raise ValueError(
            "La suma de los montos base (columnas 8 a 19) debe ser mayor que 0 para calcular factores."
        )

    factors = {}
    for k in FACTOR_KEYS:
        factors[k] = round8(dec_amounts[k] / denom)

    sum_8_16 = round8(sum(Decimal(str(factors[k])) for k in RULE_SUM_8_16_KEYS))
    return {
        "factors": factors,
        "sum_base_amounts_8_19": float(denom),
        "sum_factors_8_16": sum_8_16,
        "is_valid_sum_8_16": sum_8_16 <= 1.00000001,  # tolerancia de redondeo 8vo decimal
    }


def validate_factors(factors: dict) -> dict:
    """
    Valida que todos los factores estén entre 0 y 1, con máximo 8 decimales,
    y que la suma de los factores 8 al 16 sea <= 1.
    """
    cleaned = {}
    for k in FACTOR_KEYS:
        d = to_decimal(factors.get(k, 0))
        if d < 0 or d > 1:
            raise ValueError(f"Factor {k} debe estar entre 0 y 1 (valor: {d})")
        cleaned[k] = round8(d)

    f19b = round8(to_decimal(factors.get("f19b", 0)))
    cleaned["f19b"] = f19b

    sum_8_16 = round8(sum(Decimal(str(cleaned[k])) for k in RULE_SUM_8_16_KEYS))
    if sum_8_16 > 1.00000001:
        raise ValueError(
            f"Regla de negocio violada: la suma de los factores 8 al 16 es {sum_8_16:.8f} y no puede superar 1.00000000."
        )

    return {
        "factors": cleaned,
        "sum_factors_8_16": sum_8_16,
        "is_valid": True,
    }


def build_csv_template(mode: str = "factores") -> str:
    """Genera un archivo CSV de ejemplo/formato oficial para montos o factores."""
    output = io.StringIO()
    writer = csv.writer(output)
    headers = [
        "ejercicio",
        "mercado",
        "instrumento",
        "fecha_pago",
        "descripcion",
        "secuencia",
        "dividendo",
        "isfut",
        "factor_actualizacion",
        "valor_historico",
        "tipo_sociedad",
    ] + [f"col_{c['col']}" for c in SII_COLUMNS]
    writer.writerow(headers)

    if mode == "montos":
        row = [
            "2026",
            "ACN",
            "COPEC",
            "15-05-2026",
            "Dividendo Definitivo 2026",
            "10500",
            "1",
            "0",
            "1.00000000",
            "368745318",
            "A",
            "192770580",  # col 8
            "64161878",   # col 9
            "0",          # col 10
            "111812860",  # col 11
        ] + ["0"] * 13 + ["71298705"] + ["0"] * 4 + ["15837333"] + ["0"] * 7
    else:
        row = [
            "2026",
            "ACN",
            "COPEC",
            "15-05-2026",
            "Dividendo Definitivo 2026",
            "10500",
            "1",
            "0",
            "1.00000000",
            "368745318",
            "A",
            "0.52277431",  # col 8
            "0.17400052",  # col 9
            "0.00000000",  # col 10
            "0.30322517",  # col 11
        ] + ["0.00000000"] * 13 + ["0.19335488"] + ["0.00000000"] * 4 + ["0.04294924"] + ["0.00000000"] * 7

    writer.writerow(row)
    return output.getvalue()


def parse_and_validate_csv(csv_text: str, mode: str = "factores") -> list:
    """
    Parsea un CSV de carga masiva (mode='factores' o 'montos'), valida columnas,
    tipos de datos, fechas, secuencia > 10000 y regla suma 8-16 <= 1.
    """
    if not csv_text or not csv_text.strip():
        raise ValueError("El archivo CSV está vacío.")

    # Detectar delimitador (, o ;)
    sample = csv_text[:2048]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(csv_text.strip()), delimiter=delimiter)

    if not reader.fieldnames:
        raise ValueError("No se encontraron encabezados en el archivo CSV.")

    normalized_headers = [h.strip().lower() for h in reader.fieldnames if h]
    required_base = {"ejercicio", "mercado", "instrumento", "fecha_pago", "secuencia"}
    missing = required_base - set(normalized_headers)
    if missing:
        raise ValueError(
            f"Faltan columnas obligatorias en el CSV: {', '.join(sorted(missing))}"
        )

    rows_result = []
    for idx, raw_row in enumerate(reader, start=2):
        row = { (k.strip().lower() if k else ""): (v.strip() if v is not None else "") for k, v in raw_row.items() }
        errors = []
        parsed = {}

        # Ejercicio
        try:
            ejercicio = int(row.get("ejercicio", ""))
            if ejercicio < 2000 or ejercicio > 2100:
                errors.append("Ejercicio fuera de rango (2000-2100)")
            parsed["ejercicio"] = ejercicio
        except Exception:
            errors.append("Ejercicio debe ser numérico de 4 dígitos")
            parsed["ejercicio"] = row.get("ejercicio", "")

        # Mercado
        mercado = normalize_market(row.get("mercado", ""))
        if not mercado:
            errors.append(f"Mercado inválido '{row.get('mercado', '')}' (use ACN, CFI o FM)")
        parsed["mercado"] = mercado or row.get("mercado", "")

        # Instrumento
        instrumento = row.get("instrumento", "").upper()
        if not instrumento:
            errors.append("Instrumento es obligatorio")
        parsed["instrumento"] = instrumento

        # Fecha pago
        try:
            parsed["fecha_pago"] = parse_date_flexible(row.get("fecha_pago", ""))
        except ValueError as e:
            errors.append(str(e))
            parsed["fecha_pago"] = row.get("fecha_pago", "")

        # Secuencia > 10000
        try:
            secuencia = int(row.get("secuencia", ""))
            if secuencia <= 10000:
                errors.append("Secuencia debe ser mayor a 10.000")
            parsed["secuencia"] = secuencia
        except Exception:
            errors.append("Secuencia debe ser un número entero")
            parsed["secuencia"] = row.get("secuencia", "")

        parsed["descripcion"] = row.get("descripcion", "") or "Dividendo cargado por CSV"
        parsed["dividendo"] = int(row.get("dividendo") or 0) if str(row.get("dividendo") or "0").isdigit() else 0
        parsed["isfut"] = str(row.get("isfut", "0")).lower() in ("1", "si", "sí", "true", "s")
        try:
            parsed["factor_actualizacion"] = float(to_decimal(row.get("factor_actualizacion", 0)))
        except ValueError as e:
            errors.append(str(e))
            parsed["factor_actualizacion"] = 0.0
        try:
            parsed["valor_historico"] = float(to_decimal(row.get("valor_historico", 0)))
        except ValueError as e:
            errors.append(str(e))
            parsed["valor_historico"] = 0.0
        parsed["tipo_sociedad"] = (row.get("tipo_sociedad", "A") or "A").upper()[:1]

        # Columnas 8..37
        col_values = {}
        for c in SII_COLUMNS:
            col_num = c["col"]
            key = c["key"]
            raw_val = (
                row.get(f"col_{col_num}")
                or row.get(f"factor_{col_num}")
                or row.get(f"f{col_num:02d}")
                or row.get(str(col_num))
                or "0"
            )
            try:
                col_values[key] = float(to_decimal(raw_val))
            except ValueError:
                errors.append(f"Columna {col_num} tiene valor inválido '{raw_val}'")
                col_values[key] = 0.0

        if not errors:
            try:
                if mode == "montos":
                    calc = calculate_factors_from_amounts(col_values)
                    parsed["montos"] = col_values
                    parsed["factors"] = calc["factors"]
                    parsed["sum_factors_8_16"] = calc["sum_factors_8_16"]
                    if not calc["is_valid_sum_8_16"]:
                        errors.append(
                            f"Suma factores 8–16 ({calc['sum_factors_8_16']:.8f}) supera 1"
                        )
                else:
                    val = validate_factors(col_values)
                    parsed["montos"] = {k: 0.0 for k in FACTOR_KEYS}
                    parsed["factors"] = val["factors"]
                    parsed["sum_factors_8_16"] = val["sum_factors_8_16"]
            except ValueError as e:
                errors.append(str(e))
                parsed["montos"] = {k: 0.0 for k in FACTOR_KEYS}
                parsed["factors"] = col_values
                parsed["sum_factors_8_16"] = 0.0
        else:
            parsed["montos"] = {k: 0.0 for k in FACTOR_KEYS}
            parsed["factors"] = col_values
            parsed["sum_factors_8_16"] = 0.0

        rows_result.append(
            {
                "line": idx,
                "valid": len(errors) == 0,
                "errors": errors,
                "data": parsed,
            }
        )

    return rows_result
