# nuam — Mantenedor de Calificaciones Tributarias

Aplicación web desarrollada a medida para la gestión integral de calificaciones tributarias (DJ 1948 / Certificado N° 70 y DJ 1949 / Certificado N° 44), siguiendo los mockups, historias de usuario y reglas de negocio del proyecto **nuam**.

## Arquitectura implementada

- **Presentación (SPA Web):** `templates/index.html`, `static/css/styles.css`, `static/js/app.js`
- **Negocio (API REST Python / Flask):** `app.py`, `sii_logic.py`
  - Autenticación por Token HMAC Bearer y control de acceso por rol/corredor (RBAC).
  - Motor de cálculo automático SII a 8 decimales (`monto / suma(col 8..19)`).
  - Validación de regla de negocio: `suma(factores 8..16) <= 1`.
  - Carga masiva CSV (`montos` y `factores`) con descarga de formato oficial, previsualización fila a fila, conteo de Nuevos/Actualizados/Errores y upsert por llave única (`Mercado + Instrumento + Secuencia + Ejercicio + Corredor`).
- **Persistencia:** `db.py` (SQLite relacional + tablas documentales de auditoría y lotes CSV).
  - Aislamiento local: las modificaciones de un corredor nunca alteran los registros oficiales de Bolsa.

## Ejecución local

```powershell
.\.venv\Scripts\python.exe app.py
```

Luego abrir en el navegador: `http://127.0.0.1:5000`

## Pruebas automatizadas (C01–C05 y Seguridad API)

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
