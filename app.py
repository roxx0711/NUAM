"""
API REST Python/Flask + Servidor SPA para el Mantenedor de Calificaciones Tributarias (nuam).
Implementa autenticación por Token (HMAC), RBAC por corredor, cálculo SII a 8 decimales,
carga masiva CSV con previsualización/upsert, aislamiento local respecto a Bolsa y auditoría.
"""

import base64
import functools
import hashlib
import hmac
import json
import os
import time
from flask import Flask, Response, g, jsonify, render_template, request

from db import (
    fetch_calificacion_by_id,
    get_conn,
    init_db,
    log_audit,
    now_iso,
    query_calificaciones,
)
from sii_logic import (
    FACTOR_KEYS,
    MARKETS,
    SII_COLUMNS,
    build_csv_template,
    calculate_factors_from_amounts,
    normalize_market,
    parse_and_validate_csv,
    parse_date_flexible,
    to_decimal,
    validate_factors,
)

app = Flask(__name__)
SECRET_KEY = os.environ.get("NUAM_SECRET_KEY", "nuam-dev-secret-2026-sii")


def make_token(user_dict: dict) -> str:
    payload = {
        "username": user_dict["username"],
        "nombre": user_dict["nombre"],
        "rol": user_dict["rol"],
        "corredor_id": user_dict["corredor_id"] or "",
        "iat": int(time.time()),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("utf-8")
    sig = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_token(token: str) -> dict:
    if not token or "." not in token:
        raise ValueError("Token inválido o ausente")
    b64, sig = token.split(".", 1)
    expected = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Firma de token inválida")
    payload = json.loads(base64.urlsafe_b64decode(b64.encode("utf-8")).decode("utf-8"))
    return payload


def require_auth(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify({"error": "Autenticación requerida (Token Bearer ausente)"}), 401
        token = auth.split(" ", 1)[1].strip()
        try:
            g.user = verify_token(token)
        except Exception as e:
            return jsonify({"error": str(e)}), 401
        return fn(*args, **kwargs)

    return wrapper


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/meta", methods=["GET"])
def api_meta():
    conn = get_conn()
    corredores = [dict(r) for r in conn.execute("SELECT * FROM corredores ORDER BY id").fetchall()]
    usuarios = [dict(r) for r in conn.execute("SELECT * FROM usuarios ORDER BY username").fetchall()]
    conn.close()
    return jsonify(
        {
            "columns": SII_COLUMNS,
            "markets": MARKETS,
            "corredores": corredores,
            "usuarios": usuarios,
        }
    )


@app.route("/api/auth/token", methods=["POST"])
def api_auth_token():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    if not username:
        return jsonify({"error": "Debe indicar username"}), 400
    conn = get_conn()
    row = conn.execute("SELECT * FROM usuarios WHERE username = ?", (username,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "Usuario no encontrado"}), 404
    user = dict(row)
    token = make_token(user)
    return jsonify({"token": token, "user": user})


@app.route("/api/calificaciones", methods=["GET"])
@require_auth
def api_list_calificaciones():
    mercado = normalize_market(request.args.get("mercado", ""))
    origen = request.args.get("origen", "")
    ejercicio = request.args.get("ejercicio", "").strip()
    corredor_id = g.user.get("corredor_id") or ""

    conn = get_conn()
    items = query_calificaciones(
        conn,
        corredor_id=corredor_id,
        mercado=mercado,
        origen=origen,
        ejercicio=ejercicio,
    )
    conn.close()
    return jsonify({"items": items, "total": len(items)})


@app.route("/api/calificaciones/calcular", methods=["POST"])
@require_auth
def api_calcular_factores():
    data = request.get_json(silent=True) or {}
    montos = data.get("montos") or {}
    try:
        res = calculate_factors_from_amounts(montos)
        return jsonify(res)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


def _validate_basic_payload(data: dict) -> dict:
    mercado = normalize_market(data.get("mercado", ""))
    if not mercado:
        raise ValueError("Mercado inválido (use Acciones/ACN, CFI o Fondos Mutuos/FM)")
    instrumento = (data.get("instrumento") or "").strip().upper()
    if not instrumento:
        raise ValueError("Instrumento es obligatorio")
    try:
        ejercicio = int(data.get("ejercicio"))
        if ejercicio < 2000 or ejercicio > 2100:
            raise ValueError()
    except Exception:
        raise ValueError("Año / Ejercicio comercial inválido")
    try:
        secuencia = int(data.get("secuencia"))
    except Exception:
        raise ValueError("Secuencia de evento debe ser numérica")
    if secuencia <= 10000:
        raise ValueError("La secuencia del evento debe ser superior a 10.000")

    fecha_pago = parse_date_flexible(data.get("fecha_pago", ""))
    descripcion = (data.get("descripcion") or "").strip() or "Dividendo"
    dividendo = int(data.get("dividendo") or 0)
    isfut = 1 if data.get("isfut") else 0
    factor_actualizacion = float(to_decimal(data.get("factor_actualizacion", 0)))
    valor_historico = float(to_decimal(data.get("valor_historico", 0)))
    tipo_sociedad = (data.get("tipo_sociedad") or "A").strip().upper()[:1] or "A"
    no_inscrito = 1 if data.get("no_inscrito") else 0

    return {
        "ejercicio": ejercicio,
        "mercado": mercado,
        "instrumento": instrumento,
        "no_inscrito": no_inscrito,
        "fecha_pago": fecha_pago,
        "descripcion": descripcion,
        "secuencia": secuencia,
        "dividendo": dividendo,
        "isfut": isfut,
        "factor_actualizacion": factor_actualizacion,
        "valor_historico": valor_historico,
        "tipo_sociedad": tipo_sociedad,
    }


@app.route("/api/calificaciones", methods=["POST"])
@require_auth
def api_create_calificacion():
    data = request.get_json(silent=True) or {}
    try:
        basic = _validate_basic_payload(data)
        montos_raw = data.get("montos") or {}
        factores_raw = data.get("factores")

        # Limpiar montos
        montos = {k: float(to_decimal(montos_raw.get(k, 0))) for k in FACTOR_KEYS}

        if factores_raw:
            val = validate_factors(factores_raw)
            factores = val["factors"]
            f19b = factores.pop("f19b", 0.0)
            sum_8_16 = val["sum_factors_8_16"]
        else:
            calc = calculate_factors_from_amounts(montos)
            if not calc["is_valid_sum_8_16"]:
                raise ValueError(
                    f"Regla de negocio violada: suma de factores 8 al 16 ({calc['sum_factors_8_16']:.8f}) supera 1."
                )
            factores = calc["factors"]
            f19b = float(to_decimal(data.get("f19b", 0)))
            sum_8_16 = calc["sum_factors_8_16"]
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    rol = g.user.get("rol")
    corredor_id = "" if rol == "BOLSA_ADMIN" else (g.user.get("corredor_id") or "")
    origen = "Sistema" if corredor_id == "" else "Corredor"
    fuente = "Sistema" if corredor_id == "" else "Manual"
    ts = now_iso()

    conn = get_conn()
    existing = conn.execute(
        """
        SELECT id FROM calificaciones
        WHERE mercado = ? AND instrumento = ? AND secuencia = ? AND ejercicio = ? AND corredor_id = ?
        """,
        (basic["mercado"], basic["instrumento"], basic["secuencia"], basic["ejercicio"], corredor_id),
    ).fetchone()
    if existing:
        conn.close()
        return jsonify(
            {
                "error": "Ya existe una calificación con esa llave (Mercado + Instrumento + Secuencia + Ejercicio) en su ámbito."
            }
        ), 409

    cur = conn.cursor()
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
            basic["ejercicio"],
            basic["mercado"],
            basic["instrumento"],
            basic["no_inscrito"],
            basic["fecha_pago"],
            basic["descripcion"],
            basic["secuencia"],
            basic["dividendo"],
            basic["isfut"],
            basic["factor_actualizacion"],
            basic["valor_historico"],
            basic["tipo_sociedad"],
            origen,
            corredor_id,
            fuente,
            sum_8_16,
            ts,
            ts,
        ),
    )
    cal_id = cur.lastrowid
    cur.execute(
        "INSERT INTO calificacion_montos (calificacion_id, montos_json) VALUES (?, ?)",
        (cal_id, json.dumps(montos)),
    )
    cur.execute(
        "INSERT INTO calificacion_factores (calificacion_id, factores_json, f19b) VALUES (?, ?, ?)",
        (cal_id, json.dumps(factores), f19b),
    )
    created = fetch_calificacion_by_id(conn, cal_id)
    llave = f"{basic['mercado']}|{basic['instrumento']}|{basic['secuencia']}|{basic['ejercicio']}|{corredor_id or 'BOLSA'}"
    log_audit(
        conn,
        usuario=g.user["username"],
        rol=rol,
        corredor_id=corredor_id,
        accion="CREATE",
        fuente=fuente,
        llave_unica=llave,
        calificacion_id=cal_id,
        antes=None,
        despues=created,
    )
    conn.commit()
    conn.close()
    return jsonify({"item": created, "message": "Calificación registrada exitosamente."}), 201


@app.route("/api/calificaciones/<int:cal_id>", methods=["PUT"])
@require_auth
def api_update_calificacion(cal_id: int):
    data = request.get_json(silent=True) or {}
    conn = get_conn()
    target = fetch_calificacion_by_id(conn, cal_id)
    if not target:
        conn.close()
        return jsonify({"error": "Calificación no encontrada"}), 404

    rol = g.user.get("rol")
    user_corredor = g.user.get("corredor_id") or ""

    # Validar acceso si pertenece a otro corredor
    if target["corredor_id"] and target["corredor_id"] != user_corredor and rol != "BOLSA_ADMIN":
        conn.close()
        return jsonify({"error": "No autorizado para modificar registros de otro corredor"}), 403

    try:
        basic = _validate_basic_payload({**target, **data})
        montos_raw = data.get("montos") if data.get("montos") is not None else target["montos"]
        factores_raw = data.get("factores")
        montos = {k: float(to_decimal(montos_raw.get(k, 0))) for k in FACTOR_KEYS}

        if factores_raw is not None:
            val = validate_factors(factores_raw)
            factores = val["factors"]
            f19b = factores.pop("f19b", float(to_decimal(data.get("f19b", target.get("f19b", 0)))))
            sum_8_16 = val["sum_factors_8_16"]
        else:
            calc = calculate_factors_from_amounts(montos)
            if not calc["is_valid_sum_8_16"]:
                raise ValueError(
                    f"Regla de negocio violada: suma de factores 8 al 16 ({calc['sum_factors_8_16']:.8f}) supera 1."
                )
            factores = calc["factors"]
            f19b = float(to_decimal(data.get("f19b", target.get("f19b", 0))))
            sum_8_16 = calc["sum_factors_8_16"]
    except ValueError as e:
        conn.close()
        return jsonify({"error": str(e)}), 400

    ts = now_iso()

    # REGLA CRÍTICA RNF-02 / C05: Si un corredor modifica un registro de Bolsa (corredor_id == ''),
    # NO se altera el registro de Bolsa; se crea o actualiza un registro local para ese corredor.
    if target["corredor_id"] == "" and rol == "CORREDOR":
        local_row = conn.execute(
            """
            SELECT id FROM calificaciones
            WHERE mercado = ? AND instrumento = ? AND secuencia = ? AND ejercicio = ? AND corredor_id = ?
            """,
            (basic["mercado"], basic["instrumento"], basic["secuencia"], basic["ejercicio"], user_corredor),
        ).fetchone()
        if local_row:
            local_id = local_row["id"]
            antes_local = fetch_calificacion_by_id(conn, local_id)
            conn.execute(
                """
                UPDATE calificaciones SET
                    no_inscrito=?, fecha_pago=?, descripcion=?, dividendo=?, isfut=?,
                    factor_actualizacion=?, valor_historico=?, tipo_sociedad=?,
                    fuente='Manual', sum_factors_8_16=?, updated_at=?
                WHERE id=?
                """,
                (
                    basic["no_inscrito"], basic["fecha_pago"], basic["descripcion"],
                    basic["dividendo"], basic["isfut"], basic["factor_actualizacion"],
                    basic["valor_historico"], basic["tipo_sociedad"], sum_8_16, ts, local_id,
                ),
            )
            conn.execute("UPDATE calificacion_montos SET montos_json=? WHERE calificacion_id=?", (json.dumps(montos), local_id))
            conn.execute("UPDATE calificacion_factores SET factores_json=?, f19b=? WHERE calificacion_id=?", (json.dumps(factores), f19b, local_id))
            updated = fetch_calificacion_by_id(conn, local_id)
            llave = f"{basic['mercado']}|{basic['instrumento']}|{basic['secuencia']}|{basic['ejercicio']}|{user_corredor}"
            log_audit(conn, g.user["username"], rol, user_corredor, "LOCAL_OVERRIDE_UPDATE", "Manual", llave, local_id, antes_local, updated)
        else:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO calificaciones (
                    ejercicio, mercado, instrumento, no_inscrito, fecha_pago,
                    descripcion, secuencia, dividendo, isfut, factor_actualizacion,
                    valor_historico, tipo_sociedad, origen, corredor_id, fuente,
                    sum_factors_8_16, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Corredor', ?, 'Manual', ?, ?, ?)
                """,
                (
                    basic["ejercicio"], basic["mercado"], basic["instrumento"], basic["no_inscrito"],
                    basic["fecha_pago"], basic["descripcion"], basic["secuencia"], basic["dividendo"],
                    basic["isfut"], basic["factor_actualizacion"], basic["valor_historico"],
                    basic["tipo_sociedad"], user_corredor, sum_8_16, ts, ts,
                ),
            )
            local_id = cur.lastrowid
            cur.execute("INSERT INTO calificacion_montos (calificacion_id, montos_json) VALUES (?, ?)", (local_id, json.dumps(montos)))
            cur.execute("INSERT INTO calificacion_factores (calificacion_id, factores_json, f19b) VALUES (?, ?, ?)", (local_id, json.dumps(factores), f19b))
            updated = fetch_calificacion_by_id(conn, local_id)
            llave = f"{basic['mercado']}|{basic['instrumento']}|{basic['secuencia']}|{basic['ejercicio']}|{user_corredor}"
            log_audit(conn, g.user["username"], rol, user_corredor, "LOCAL_OVERRIDE_CREATE", "Manual", llave, local_id, target, updated)

        conn.commit()
        conn.close()
        return jsonify({
            "item": updated,
            "local_override": True,
            "message": "Copia local del corredor guardada sin alterar el registro oficial de Bolsa.",
        })

    # Actualización directa sobre registro propio (local del corredor o Bolsa si es admin)
    conn.execute(
        """
        UPDATE calificaciones SET
            ejercicio=?, mercado=?, instrumento=?, no_inscrito=?, fecha_pago=?,
            descripcion=?, secuencia=?, dividendo=?, isfut=?, factor_actualizacion=?,
            valor_historico=?, tipo_sociedad=?, fuente=?, sum_factors_8_16=?, updated_at=?
        WHERE id=?
        """,
        (
            basic["ejercicio"], basic["mercado"], basic["instrumento"], basic["no_inscrito"],
            basic["fecha_pago"], basic["descripcion"], basic["secuencia"], basic["dividendo"],
            basic["isfut"], basic["factor_actualizacion"], basic["valor_historico"],
            basic["tipo_sociedad"], "Sistema" if target["corredor_id"] == "" else "Manual",
            sum_8_16, ts, cal_id,
        ),
    )
    conn.execute("UPDATE calificacion_montos SET montos_json=? WHERE calificacion_id=?", (json.dumps(montos), cal_id))
    conn.execute("UPDATE calificacion_factores SET factores_json=?, f19b=? WHERE calificacion_id=?", (json.dumps(factores), f19b, cal_id))
    updated = fetch_calificacion_by_id(conn, cal_id)
    llave = f"{basic['mercado']}|{basic['instrumento']}|{basic['secuencia']}|{basic['ejercicio']}|{target['corredor_id'] or 'BOLSA'}"
    log_audit(conn, g.user["username"], rol, target["corredor_id"], "UPDATE", updated["fuente"], llave, cal_id, target, updated)
    conn.commit()
    conn.close()
    return jsonify({"item": updated, "message": "Calificación actualizada correctamente."})


@app.route("/api/calificaciones/<int:cal_id>", methods=["DELETE"])
@require_auth
def api_delete_calificacion(cal_id: int):
    conn = get_conn()
    target = fetch_calificacion_by_id(conn, cal_id)
    if not target:
        conn.close()
        return jsonify({"error": "Calificación no encontrada"}), 404

    rol = g.user.get("rol")
    user_corredor = g.user.get("corredor_id") or ""

    if target["corredor_id"] == "" and rol != "BOLSA_ADMIN":
        conn.close()
        return jsonify({
            "error": "No se puede eliminar un registro oficial de Bolsa. Sólo puede modificarlo creando una copia local para su corredor."
        }), 403

    if target["corredor_id"] and target["corredor_id"] != user_corredor and rol != "BOLSA_ADMIN":
        conn.close()
        return jsonify({"error": "No autorizado para eliminar registros de otro corredor"}), 403

    llave = f"{target['mercado']}|{target['instrumento']}|{target['secuencia']}|{target['ejercicio']}|{target['corredor_id'] or 'BOLSA'}"
    conn.execute("DELETE FROM calificaciones WHERE id = ?", (cal_id,))
    log_audit(conn, g.user["username"], rol, target["corredor_id"], "DELETE", target["fuente"], llave, cal_id, target, None)
    conn.commit()
    conn.close()
    return jsonify({"message": "Calificación eliminada correctamente."})


@app.route("/api/carga-masiva/formato", methods=["GET"])
def api_csv_formato():
    modo = request.args.get("modo", "factores").lower()
    if modo not in ("factores", "montos"):
        modo = "factores"
    csv_content = build_csv_template(modo)
    return Response(
        csv_content,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=formato_nuam_{modo}.csv"},
    )


@app.route("/api/carga-masiva/preview", methods=["POST"])
@require_auth
def api_csv_preview():
    data = request.get_json(silent=True) or {}
    csv_text = data.get("csv_text", "")
    modo = (data.get("modo") or "factores").lower()
    if modo not in ("factores", "montos"):
        return jsonify({"error": "Modo inválido (use 'factores' o 'montos')"}), 400

    try:
        parsed_rows = parse_and_validate_csv(csv_text, mode=modo)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    rol = g.user.get("rol")
    corredor_id = "" if rol == "BOLSA_ADMIN" else (g.user.get("corredor_id") or "")

    conn = get_conn()
    nuevos = 0
    actualizados = 0
    errores = 0
    preview_rows = []

    for r in parsed_rows:
        d = r["data"]
        status = "ERROR"
        if r["valid"]:
            exists = conn.execute(
                """
                SELECT id FROM calificaciones
                WHERE mercado=? AND instrumento=? AND secuencia=? AND ejercicio=? AND corredor_id=?
                """,
                (d["mercado"], d["instrumento"], d["secuencia"], d["ejercicio"], corredor_id),
            ).fetchone()
            if exists:
                status = "ACTUALIZAR"
                actualizados += 1
            else:
                status = "NUEVO"
                nuevos += 1
        else:
            errores += 1

        preview_rows.append(
            {
                "line": r["line"],
                "status": status,
                "valid": r["valid"],
                "errors": r["errors"],
                "data": d,
            }
        )

    conn.close()
    return jsonify(
        {
            "modo": modo,
            "summary": {
                "total": len(preview_rows),
                "nuevos": nuevos,
                "actualizados": actualizados,
                "errores": errores,
            },
            "rows": preview_rows,
        }
    )


@app.route("/api/carga-masiva/confirm", methods=["POST"])
@require_auth
def api_csv_confirm():
    data = request.get_json(silent=True) or {}
    csv_text = data.get("csv_text", "")
    modo = (data.get("modo") or "factores").lower()
    filename = (data.get("filename") or f"carga_{modo}.csv").strip()

    try:
        parsed_rows = parse_and_validate_csv(csv_text, mode=modo)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    valid_rows = [r for r in parsed_rows if r["valid"]]
    invalid_rows = [r for r in parsed_rows if not r["valid"]]
    if invalid_rows:
        return jsonify(
            {
                "error": f"No se puede confirmar la carga: existen {len(invalid_rows)} fila(s) con errores de formato o validación.",
                "errores": len(invalid_rows),
            }
        ), 400
    if not valid_rows:
        return jsonify({"error": "No hay filas válidas para cargar."}), 400

    rol = g.user.get("rol")
    corredor_id = "" if rol == "BOLSA_ADMIN" else (g.user.get("corredor_id") or "")
    origen = "Sistema" if corredor_id == "" else "Corredor"
    fuente = "Archivo"
    ts = now_iso()

    conn = get_conn()
    cur = conn.cursor()
    nuevos = 0
    actualizados = 0

    for r in valid_rows:
        d = r["data"]
        existing = conn.execute(
            """
            SELECT id FROM calificaciones
            WHERE mercado=? AND instrumento=? AND secuencia=? AND ejercicio=? AND corredor_id=?
            """,
            (d["mercado"], d["instrumento"], d["secuencia"], d["ejercicio"], corredor_id),
        ).fetchone()
        llave = f"{d['mercado']}|{d['instrumento']}|{d['secuencia']}|{d['ejercicio']}|{corredor_id or 'BOLSA'}"

        if existing:
            cal_id = existing["id"]
            antes = fetch_calificacion_by_id(conn, cal_id)
            cur.execute(
                """
                UPDATE calificaciones SET
                    fecha_pago=?, descripcion=?, dividendo=?, isfut=?, factor_actualizacion=?,
                    valor_historico=?, tipo_sociedad=?, fuente='Archivo', sum_factors_8_16=?, updated_at=?
                WHERE id=?
                """,
                (
                    d["fecha_pago"], d["descripcion"], d["dividendo"], 1 if d["isfut"] else 0,
                    d["factor_actualizacion"], d["valor_historico"], d["tipo_sociedad"],
                    d["sum_factors_8_16"], ts, cal_id,
                ),
            )
            cur.execute("UPDATE calificacion_montos SET montos_json=? WHERE calificacion_id=?", (json.dumps(d["montos"]), cal_id))
            cur.execute("UPDATE calificacion_factores SET factores_json=? WHERE calificacion_id=?", (json.dumps(d["factors"]), cal_id))
            despues = fetch_calificacion_by_id(conn, cal_id)
            log_audit(conn, g.user["username"], rol, corredor_id, "CSV_UPDATE", fuente, llave, cal_id, antes, despues)
            actualizados += 1
        else:
            cur.execute(
                """
                INSERT INTO calificaciones (
                    ejercicio, mercado, instrumento, no_inscrito, fecha_pago,
                    descripcion, secuencia, dividendo, isfut, factor_actualizacion,
                    valor_historico, tipo_sociedad, origen, corredor_id, fuente,
                    sum_factors_8_16, created_at, updated_at
                ) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Archivo', ?, ?, ?)
                """,
                (
                    d["ejercicio"], d["mercado"], d["instrumento"], d["fecha_pago"],
                    d["descripcion"], d["secuencia"], d["dividendo"], 1 if d["isfut"] else 0,
                    d["factor_actualizacion"], d["valor_historico"], d["tipo_sociedad"],
                    origen, corredor_id, d["sum_factors_8_16"], ts, ts,
                ),
            )
            cal_id = cur.lastrowid
            cur.execute("INSERT INTO calificacion_montos (calificacion_id, montos_json) VALUES (?, ?)", (cal_id, json.dumps(d["montos"])))
            cur.execute("INSERT INTO calificacion_factores (calificacion_id, factores_json, f19b) VALUES (?, ?, 0.0)", (cal_id, json.dumps(d["factors"])))
            despues = fetch_calificacion_by_id(conn, cal_id)
            log_audit(conn, g.user["username"], rol, corredor_id, "CSV_INSERT", fuente, llave, cal_id, None, despues)
            nuevos += 1

    resumen = {"total": len(valid_rows), "nuevos": nuevos, "actualizados": actualizados, "errores": 0}
    cur.execute(
        """
        INSERT INTO csv_batches (
            timestamp, usuario, corredor_id, modo, filename,
            total_filas, nuevos, actualizados, errores, resumen_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (ts, g.user["username"], corredor_id, modo, filename, len(valid_rows), nuevos, actualizados, json.dumps(resumen)),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Carga masiva procesada exitosamente.", "summary": resumen})


@app.route("/api/auditoria", methods=["GET"])
@require_auth
def api_auditoria():
    conn = get_conn()
    logs = [
        dict(r)
        for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 100").fetchall()
    ]
    batches = [
        dict(r)
        for r in conn.execute("SELECT * FROM csv_batches ORDER BY id DESC LIMIT 30").fetchall()
    ]
    conn.close()
    return jsonify({"logs": logs, "batches": batches})


init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port, debug=False)
