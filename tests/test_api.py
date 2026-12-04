"""
Pruebas automatizadas del Plan de Pruebas (C01-C05, CRUD, Seguridad RBAC/Token).
"""

import os
import tempfile
import pytest

from db import init_db, get_conn
from app import app


@pytest.fixture()
def client():
    fd, tmp_db = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    import db as db_mod
    db_mod.DB_PATH = tmp_db
    init_db(tmp_db)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c
    if os.path.exists(tmp_db):
        os.remove(tmp_db)


def get_auth_headers(client, username="analista.banchile"):
    resp = client.post("/api/auth/token", json={"username": username})
    assert resp.status_code == 200
    token = resp.get_json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_security_requires_token(client):
    """Seguridad API: peticiones sin token deben ser rechazadas con 401."""
    resp = client.get("/api/calificaciones")
    assert resp.status_code == 401


def test_c01_calculo_valido_sii_8_decimales(client):
    """C01: Cálculo válido de factores a 8 decimales desde 29 montos (Cert. 70 SII)."""
    headers = get_auth_headers(client)
    resp = client.post(
        "/api/calificaciones/calcular",
        headers=headers,
        json={
            "montos": {
                "f08": 192770580,
                "f09": 64161878,
                "f11": 111812860,
                "f25": 71298705,
                "f30": 15837333,
            }
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["factors"]["f08"] == 0.52277431
    assert data["factors"]["f09"] == 0.17400052
    assert data["factors"]["f11"] == 0.30322517
    assert data["factors"]["f25"] == 0.19335488
    assert data["factors"]["f30"] == 0.04294924
    assert data["sum_factors_8_16"] <= 1.00000001
    assert data["is_valid_sum_8_16"] is True


def test_c02_bloqueo_suma_mayor_a_1(client):
    """C02: El servidor bloquea el guardado si la suma de factores 8-16 supera 1."""
    headers = get_auth_headers(client)
    resp = client.post(
        "/api/calificaciones",
        headers=headers,
        json={
            "ejercicio": 2026,
            "mercado": "ACN",
            "instrumento": "TEST-C02",
            "fecha_pago": "2026-05-15",
            "descripcion": "Prueba C02",
            "secuencia": 15000,
            "factores": {
                "f08": 0.60000000,
                "f09": 0.50000000,
            },
        },
    )
    assert resp.status_code == 400
    assert "superar 1" in resp.get_json()["error"]


def test_c03_csv_con_errores_bloqueado(client):
    """C03: CSV con errores de fecha o secuencia <= 10000 es rechazado en preview y confirm."""
    headers = get_auth_headers(client)
    bad_csv = (
        "ejercicio,mercado,instrumento,fecha_pago,descripcion,secuencia,col_8\n"
        "2026,ACN,ENELCHILE,fecha-mala,Dividendo,500,0.5\n"
    )
    prev = client.post(
        "/api/carga-masiva/preview",
        headers=headers,
        json={"csv_text": bad_csv, "modo": "factores"},
    )
    assert prev.status_code == 200
    assert prev.get_json()["summary"]["errores"] == 1

    conf = client.post(
        "/api/carga-masiva/confirm",
        headers=headers,
        json={"csv_text": bad_csv, "modo": "factores"},
    )
    assert conf.status_code == 400


def test_c04_csv_upsert_por_llave_y_auditoria(client):
    """C04: CSV carga nuevo registro y luego actualiza el mismo registro por llave única."""
    headers = get_auth_headers(client)
    csv_1 = (
        "ejercicio,mercado,instrumento,fecha_pago,descripcion,secuencia,col_8,col_11\n"
        "2026,ACN,VAPORES,20-05-2026,Dividendo 1,12345,0.70000000,0.30000000\n"
    )
    r1 = client.post("/api/carga-masiva/confirm", headers=headers, json={"csv_text": csv_1, "modo": "factores"})
    assert r1.status_code == 200
    assert r1.get_json()["summary"]["nuevos"] == 1

    csv_2 = (
        "ejercicio,mercado,instrumento,fecha_pago,descripcion,secuencia,col_8,col_11\n"
        "2026,ACN,VAPORES,20-05-2026,Dividendo 1 Actualizado,12345,0.80000000,0.20000000\n"
    )
    p2 = client.post("/api/carga-masiva/preview", headers=headers, json={"csv_text": csv_2, "modo": "factores"})
    assert p2.get_json()["summary"]["actualizados"] == 1

    r2 = client.post("/api/carga-masiva/confirm", headers=headers, json={"csv_text": csv_2, "modo": "factores"})
    assert r2.status_code == 200
    assert r2.get_json()["summary"]["actualizados"] == 1


def test_c05_preservacion_registro_bolsa(client):
    """C05: Edición local de un corredor sobre registro de Bolsa no altera el registro original de Bolsa."""
    h_banchile = get_auth_headers(client, "analista.banchile")
    h_larrain = get_auth_headers(client, "analista.larrain")

    # Obtener COPEC de Bolsa
    lista = client.get("/api/calificaciones?mercado=ACN&origen=SISTEMA", headers=h_banchile).get_json()["items"]
    copec_bolsa = next(x for x in lista if x["instrumento"] == "COPEC")
    orig_desc = copec_bolsa["descripcion"]

    # Banchile modifica COPEC -> debe crear copia local sin tocar Bolsa
    upd = client.put(
        f"/api/calificaciones/{copec_bolsa['id']}",
        headers=h_banchile,
        json={"descripcion": "Copia local Banchile", "factores": {"f08": 1.0}},
    )
    assert upd.status_code == 200
    assert upd.get_json()["local_override"] is True

    # Verificar que Bolsa sigue intacto
    bolsa_after = client.get("/api/calificaciones?mercado=ACN&origen=SISTEMA", headers=h_larrain).get_json()["items"]
    copec_after = next(x for x in bolsa_after if x["instrumento"] == "COPEC")
    assert copec_after["descripcion"] == orig_desc
    assert copec_after["origen"] == "Sistema"
