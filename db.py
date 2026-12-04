"""
Capa de persistencia híbrida para el Mantenedor de Calificaciones Tributarias (nuam):
- Tablas relacionales (modelo MySQL implementado sobre SQLite para ejecución local inmediata)
- Colecciones documentales (modelo MongoDB para cargas CSV y bitácora de auditoría inmutable)
"""

import json
import os
import sqlite3
from datetime import datetime
from typing import Optional

from sii_logic import FACTOR_KEYS, calculate_factors_from_amounts

DB_PATH = os.environ.get("NUAM_DB_PATH", os.path.join(os.path.dirname(__file__), "nuam_calificaciones.db"))


def get_conn(db_path: Optional[str] = None) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init_db(db_path: Optional[str] = None):
    conn = get_conn(db_path)
    cur = conn.cursor()

    # Tablas relacionales (MySQL-equivalent)
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS corredores (
            id TEXT PRIMARY KEY,
            nombre TEXT NOT NULL,
            rut TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS usuarios (
            username TEXT PRIMARY KEY,
            nombre TEXT NOT NULL,
            rol TEXT NOT NULL, -- 'CORREDOR' | 'BOLSA_ADMIN'
            corredor_id TEXT,
            FOREIGN KEY (corredor_id) REFERENCES corredores(id)
        );

        CREATE TABLE IF NOT EXISTS calificaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ejercicio INTEGER NOT NULL,
            mercado TEXT NOT NULL,           -- 'ACN', 'CFI', 'FM'
            instrumento TEXT NOT NULL,
            no_inscrito INTEGER NOT NULL DEFAULT 0,
            fecha_pago TEXT NOT NULL,        -- YYYY-MM-DD
            descripcion TEXT NOT NULL,
            secuencia INTEGER NOT NULL,
            dividendo INTEGER NOT NULL DEFAULT 0,
            isfut INTEGER NOT NULL DEFAULT 0,
            factor_actualizacion REAL NOT NULL DEFAULT 0.0,
            valor_historico REAL NOT NULL DEFAULT 0.0,
            tipo_sociedad TEXT NOT NULL DEFAULT 'A',
            origen TEXT NOT NULL,            -- 'Corredor' | 'Sistema'
            corredor_id TEXT NOT NULL DEFAULT '', -- '' para Bolsa/Sistema
            fuente TEXT NOT NULL,            -- 'Manual' | 'Archivo' | 'Sistema'
            sum_factors_8_16 REAL NOT NULL DEFAULT 0.0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (mercado, instrumento, secuencia, ejercicio, corredor_id)
        );

        CREATE TABLE IF NOT EXISTS calificacion_montos (
            calificacion_id INTEGER PRIMARY KEY,
            montos_json TEXT NOT NULL,
            FOREIGN KEY (calificacion_id) REFERENCES calificaciones(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS calificacion_factores (
            calificacion_id INTEGER PRIMARY KEY,
            factores_json TEXT NOT NULL,
            f19b REAL NOT NULL DEFAULT 0.0,
            FOREIGN KEY (calificacion_id) REFERENCES calificaciones(id) ON DELETE CASCADE
        );

        -- Colecciones documentales (MongoDB-equivalent)
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            usuario TEXT NOT NULL,
            rol TEXT NOT NULL,
            corredor_id TEXT NOT NULL DEFAULT '',
            accion TEXT NOT NULL,            -- CREATE, UPDATE, DELETE, CSV_UPSERT, LOCAL_OVERRIDE
            fuente TEXT NOT NULL,
            llave_unica TEXT NOT NULL,
            calificacion_id INTEGER,
            antes_json TEXT,
            despues_json TEXT
        );

        CREATE TABLE IF NOT EXISTS csv_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            usuario TEXT NOT NULL,
            corredor_id TEXT NOT NULL DEFAULT '',
            modo TEXT NOT NULL,              -- 'montos' | 'factores'
            filename TEXT NOT NULL,
            total_filas INTEGER NOT NULL,
            nuevos INTEGER NOT NULL,
            actualizados INTEGER NOT NULL,
            errores INTEGER NOT NULL,
            resumen_json TEXT NOT NULL
        );
        """
    )

    # Seed inicial si está vacío
    count = cur.execute("SELECT COUNT(*) FROM corredores").fetchone()[0]
    if count == 0:
        cur.executemany(
            "INSERT INTO corredores (id, nombre, rut) VALUES (?, ?, ?)",
            [
                ("CORR-BANCHILE", "Banchile Corredores de Bolsa S.A.", "96.543.210-1"),
                ("CORR-LARRAIN", "LarrainVial Corredora de Bolsa S.A.", "96.812.340-5"),
                ("CORR-ITAU", "Itaú Corredores de Bolsa Ltda.", "76.123.456-7"),
            ],
        )
        cur.executemany(
            "INSERT INTO usuarios (username, nombre, rol, corredor_id) VALUES (?, ?, ?, ?)",
            [
                ("analista.banchile", "Valentina Ríos (Banchile)", "CORREDOR", "CORR-BANCHILE"),
                ("analista.larrain", "Janier Torres (LarrainVial)", "CORREDOR", "CORR-LARRAIN"),
                ("admin.bolsa", "Operador Oficial Bolsa nuam", "BOLSA_ADMIN", None),
            ],
        )

        # Registros iniciales de Bolsa / Sistema
        copec_amounts = {k: 0.0 for k in FACTOR_KEYS}
        copec_amounts["f08"] = 192770580
        copec_amounts["f09"] = 64161878
        copec_amounts["f11"] = 111812860
        copec_amounts["f25"] = 71298705
        copec_amounts["f30"] = 15837333
        copec_calc = calculate_factors_from_amounts(copec_amounts)

        bsan_amounts = {k: 0.0 for k in FACTOR_KEYS}
        bsan_amounts["f08"] = 85000000
        bsan_amounts["f11"] = 15000000
        bsan_amounts["f21"] = 12450000
        bsan_calc = calculate_factors_from_amounts(bsan_amounts)

        cfi_amounts = {k: 0.0 for k in FACTOR_KEYS}
        cfi_amounts["f15"] = 45000000
        cfi_amounts["f18"] = 15000000
        cfi_calc = calculate_factors_from_amounts(cfi_amounts)

        fm_amounts = {k: 0.0 for k in FACTOR_KEYS}
        fm_amounts["f08"] = 30000000
        fm_amounts["f12"] = 10000000
        fm_amounts["f19"] = 10000000
        fm_calc = calculate_factors_from_amounts(fm_amounts)

        fal_amounts = {k: 0.0 for k in FACTOR_KEYS}
        fal_amounts["f09"] = 50000000
        fal_amounts["f11"] = 50000000
        fal_calc = calculate_factors_from_amounts(fal_amounts)

        sqm_amounts = {k: 0.0 for k in FACTOR_KEYS}
        sqm_amounts["f08"] = 120000000
        sqm_amounts["f10"] = 30000000
        sqm_amounts["f23"] = 22500000
        sqm_calc = calculate_factors_from_amounts(sqm_amounts)

        seed_records = [
            (
                2026, "ACN", "COPEC", 0, "2026-05-15",
                "Dividendo Definitivo N° 84 (Cert. 70 SII)", 10500, 84, 0, 1.0,
                368745318.0, "A", "Sistema", "", "Sistema",
                copec_amounts, copec_calc["factors"], copec_calc["sum_factors_8_16"],
            ),
            (
                2026, "ACN", "BSANTANDER", 0, "2026-04-22",
                "Dividendo Provisorio Ejercicio 2026", 10240, 12, 0, 1.0,
                100000000.0, "A", "Sistema", "", "Sistema",
                bsan_amounts, bsan_calc["factors"], bsan_calc["sum_factors_8_16"],
            ),
            (
                2026, "CFI", "CFI-MONEDA", 0, "2026-06-10",
                "Distribución Trimestral Cuota ISFUT", 11200, 3, 1, 1.025,
                60000000.0, "A", "Sistema", "", "Sistema",
                cfi_amounts, cfi_calc["factors"], cfi_calc["sum_factors_8_16"],
            ),
            (
                2026, "FM", "FM-BANCHILE", 0, "2026-03-30",
                "Distribución Fondo Mutuo Renta Local", 10890, 1, 0, 1.0,
                50000000.0, "A", "Sistema", "", "Sistema",
                fm_amounts, fm_calc["factors"], fm_calc["sum_factors_8_16"],
            ),
            (
                2025, "ACN", "FALABELLA", 0, "2025-05-20",
                "Dividendo Anual Ejercicio 2024", 10110, 45, 0, 1.041,
                100000000.0, "A", "Sistema", "", "Sistema",
                fal_amounts, fal_calc["factors"], fal_calc["sum_factors_8_16"],
            ),
            (
                2026, "ACN", "SQM-B", 0, "2026-05-04",
                "Dividendo Extraordinario Serie B", 10950, 2, 0, 1.0,
                150000000.0, "A", "Corredor", "CORR-BANCHILE", "Manual",
                sqm_amounts, sqm_calc["factors"], sqm_calc["sum_factors_8_16"],
            ),
        ]

        ts = now_iso()
        for rec in seed_records:
            (
                ej, mer, ins, no_ins, fp, desc, sec, div, isfut, fact_act,
                val_hist, tsoc, orig, cid, fuente, montos, factores, s816
            ) = rec
            cur.execute(
                """
                INSERT INTO calificaciones (
                    ejercicio, mercado, instrumento, no_inscrito, fecha_pago,
                    descripcion, secuencia, dividendo, isfut, factor_actualizacion,
                    valor_historico, tipo_sociedad, origen, corredor_id, fuente,
                    sum_factors_8_16, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ej, mer, ins, no_ins, fp, desc, sec, div, isfut, fact_act,
                    val_hist, tsoc, orig, cid, fuente, s816, ts, ts
                ),
            )
            cal_id = cur.lastrowid
            cur.execute(
                "INSERT INTO calificacion_montos (calificacion_id, montos_json) VALUES (?, ?)",
                (cal_id, json.dumps(montos)),
            )
            cur.execute(
                "INSERT INTO calificacion_factores (calificacion_id, factores_json, f19b) VALUES (?, ?, ?)",
                (cal_id, json.dumps(factores), 0.0),
            )
            llave = f"{mer}|{ins}|{sec}|{ej}|{cid or 'BOLSA'}"
            cur.execute(
                """
                INSERT INTO audit_logs (
                    timestamp, usuario, rol, corredor_id, accion, fuente,
                    llave_unica, calificacion_id, antes_json, despues_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    "admin.bolsa" if orig == "Sistema" else "analista.banchile",
                    "BOLSA_ADMIN" if orig == "Sistema" else "CORREDOR",
                    cid,
                    "SEED_INIT",
                    fuente,
                    llave,
                    cal_id,
                    None,
                    json.dumps({"instrumento": ins, "ejercicio": ej, "origen": orig, "sum_8_16": s816}),
                ),
            )

    conn.commit()
    conn.close()


def row_to_dict(row: sqlite3.Row, montos_json: str, factores_json: str, f19b: float, has_bolsa_base: bool = False) -> dict:
    return {
        "id": row["id"],
        "ejercicio": row["ejercicio"],
        "mercado": row["mercado"],
        "instrumento": row["instrumento"],
        "no_inscrito": bool(row["no_inscrito"]),
        "fecha_pago": row["fecha_pago"],
        "descripcion": row["descripcion"],
        "secuencia": row["secuencia"],
        "dividendo": row["dividendo"],
        "isfut": bool(row["isfut"]),
        "factor_actualizacion": row["factor_actualizacion"],
        "valor_historico": row["valor_historico"],
        "tipo_sociedad": row["tipo_sociedad"],
        "origen": row["origen"],
        "corredor_id": row["corredor_id"],
        "fuente": row["fuente"],
        "sum_factors_8_16": row["sum_factors_8_16"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "montos": json.loads(montos_json),
        "factores": json.loads(factores_json),
        "f19b": f19b,
        "has_bolsa_base": has_bolsa_base,
    }


def fetch_calificacion_by_id(conn: sqlite3.Connection, cal_id: int) -> Optional[dict]:
    row = conn.execute(
        """
        SELECT c.*, m.montos_json, f.factores_json, f.f19b
        FROM calificaciones c
        JOIN calificacion_montos m ON m.calificacion_id = c.id
        JOIN calificacion_factores f ON f.calificacion_id = c.id
        WHERE c.id = ?
        """,
        (cal_id,),
    ).fetchone()
    if not row:
        return None
    return row_to_dict(row, row["montos_json"], row["factores_json"], row["f19b"])


def query_calificaciones(
    conn: sqlite3.Connection,
    corredor_id: str,
    mercado: str = "",
    origen: str = "",
    ejercicio: str = "",
) -> list:
    """
    Consulta con precedencia local por corredor (RNF-02 / C05):
    - Si origen == 'SISTEMA': muestra solo registros oficiales de Bolsa.
    - Si origen == 'CORREDOR': muestra solo registros locales del corredor actual.
    - Si origen == '' (Todos): combina ambos dando prioridad al registro local del corredor
      cuando existe la misma llave (mercado, instrumento, secuencia, ejercicio).
    """
    sql = """
        SELECT c.*, m.montos_json, f.factores_json, f.f19b
        FROM calificaciones c
        JOIN calificacion_montos m ON m.calificacion_id = c.id
        JOIN calificacion_factores f ON f.calificacion_id = c.id
        WHERE 1=1
    """
    params = []
    if mercado:
        sql += " AND c.mercado = ?"
        params.append(mercado)
    if ejercicio:
        sql += " AND c.ejercicio = ?"
        params.append(int(ejercicio))

    origen_u = (origen or "").strip().upper()
    if origen_u == "SISTEMA":
        sql += " AND c.corredor_id = ''"
    elif origen_u == "CORREDOR":
        sql += " AND c.corredor_id = ?"
        params.append(corredor_id)
    else:
        sql += " AND (c.corredor_id = '' OR c.corredor_id = ?)"
        params.append(corredor_id)

    sql += " ORDER BY c.ejercicio DESC, c.fecha_pago DESC, c.id DESC"
    rows = conn.execute(sql, params).fetchall()

    if origen_u in ("SISTEMA", "CORREDOR"):
        return [row_to_dict(r, r["montos_json"], r["factores_json"], r["f19b"]) for r in rows]

    # Merge con precedencia local del corredor
    by_key = {}
    bolsa_keys = set()
    for r in rows:
        key = (r["mercado"], r["instrumento"], r["secuencia"], r["ejercicio"])
        if r["corredor_id"] == "":
            bolsa_keys.add(key)
        existing = by_key.get(key)
        if existing is None or (r["corredor_id"] == corredor_id and existing["corredor_id"] == ""):
            by_key[key] = r

    results = []
    for key, r in by_key.items():
        has_bolsa = key in bolsa_keys
        results.append(row_to_dict(r, r["montos_json"], r["factores_json"], r["f19b"], has_bolsa_base=has_bolsa))
    return results


def log_audit(
    conn: sqlite3.Connection,
    usuario: str,
    rol: str,
    corredor_id: str,
    accion: str,
    fuente: str,
    llave_unica: str,
    calificacion_id: Optional[int],
    antes: Optional[dict],
    despues: Optional[dict],
):
    conn.execute(
        """
        INSERT INTO audit_logs (
            timestamp, usuario, rol, corredor_id, accion, fuente,
            llave_unica, calificacion_id, antes_json, despues_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_iso(),
            usuario,
            rol,
            corredor_id or "",
            accion,
            fuente,
            llave_unica,
            calificacion_id,
            json.dumps(antes, ensure_ascii=False) if antes else None,
            json.dumps(despues, ensure_ascii=False) if despues else None,
        ),
    )
