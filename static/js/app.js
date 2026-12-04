/* SPA Frontend — Mantenedor de Calificaciones Tributarias (nuam) */

const state = {
  token: null,
  user: null,
  meta: { columns: [], markets: {}, corredores: [], usuarios: [] },
  items: [],
  selectedId: null,
  editingId: null,
  csvText: "",
  csvFilename: "",
  csvPreview: null,
};

const $ = (id) => document.getElementById(id);

function showAlert(elId, msg, type = "error") {
  const el = $(elId);
  el.textContent = msg;
  el.className = `alert alert-${type}`;
}

function hideAlert(elId) {
  const el = $(elId);
  el.className = "alert hidden";
  el.textContent = "";
}

function formatDateCL(iso) {
  if (!iso || !iso.includes("-")) return iso || "";
  const [y, m, d] = iso.split("-");
  return `${d}-${m}-${y}`;
}

async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  if (options.body && typeof options.body === "object") {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.body);
  }
  const resp = await fetch(url, { ...options, headers });
  const isJson = (resp.headers.get("content-type") || "").includes("application/json");
  const data = isJson ? await resp.json() : await resp.text();
  if (!resp.ok) {
    throw new Error(data.error || `Error HTTP ${resp.status}`);
  }
  return data;
}

async function loginAs(username) {
  const data = await apiFetch("/api/auth/token", {
    method: "POST",
    body: { username },
  });
  state.token = data.token;
  state.user = data.user;
  const badge = $("activeScopeBadge");
  if (data.user.rol === "BOLSA_ADMIN") {
    badge.textContent = "Ámbito: Bolsa Oficial (Sistema)";
  } else {
    badge.textContent = `Ámbito Local: ${data.user.corredor_id}`;
  }
}

function renderSiiFields() {
  const montosWrap = $("montosFieldsContainer");
  const factoresWrap = $("factoresFieldsContainer");
  montosWrap.innerHTML = "";
  factoresWrap.innerHTML = "";

  state.meta.columns.forEach((col) => {
    const mDiv = document.createElement("div");
    mDiv.className = "sii-field-item";
    mDiv.innerHTML = `
      <label for="m_${col.key}"><span class="col-num">${col.col}</span>${col.name}</label>
      <input id="m_${col.key}" data-sii-key="${col.key}" type="number" step="1" min="0" value="0" />
    `;
    montosWrap.appendChild(mDiv);

    const fDiv = document.createElement("div");
    fDiv.className = "sii-field-item";
    fDiv.innerHTML = `
      <label for="f_${col.key}"><span class="col-num">${col.col}</span>${col.name}</label>
      <input id="f_${col.key}" data-factor-key="${col.key}" type="number" step="0.00000001" min="0" max="1" value="0.00000000" />
    `;
    factoresWrap.appendChild(fDiv);
  });

  factoresWrap.querySelectorAll("input[data-factor-key]").forEach((inp) => {
    inp.addEventListener("input", updateSum816Display);
  });
}

function getMontosPayload() {
  const obj = {};
  document.querySelectorAll("#montosFieldsContainer input[data-sii-key]").forEach((inp) => {
    obj[inp.dataset.siiKey] = Number(inp.value || 0);
  });
  return obj;
}

function setMontosInputs(montos = {}) {
  document.querySelectorAll("#montosFieldsContainer input[data-sii-key]").forEach((inp) => {
    inp.value = montos[inp.dataset.siiKey] ?? 0;
  });
}

function getFactoresPayload() {
  const obj = {};
  document.querySelectorAll("#factoresFieldsContainer input[data-factor-key]").forEach((inp) => {
    obj[inp.dataset.factorKey] = Number(inp.value || 0);
  });
  obj.f19b = Number($("f19bInput").value || 0);
  return obj;
}

function setFactoresInputs(factores = {}, f19b = 0) {
  document.querySelectorAll("#factoresFieldsContainer input[data-factor-key]").forEach((inp) => {
    const val = Number(factores[inp.dataset.factorKey] ?? 0);
    inp.value = val.toFixed(8);
  });
  $("f19bInput").value = Number(f19b || 0).toFixed(8);
  updateSum816Display();
}

function updateSum816Display() {
  let sum = 0;
  for (let i = 8; i <= 16; i++) {
    const key = `f${String(i).padStart(2, "0")}`;
    const el = $(`f_${key}`);
    if (el) sum += Number(el.value || 0);
  }
  $("sum816Value").textContent = sum.toFixed(8);
  const banner = $("sum816Banner");
  if (sum > 1.00000001) {
    banner.className = "sum-banner sum-bad";
  } else {
    banner.className = "sum-banner sum-ok";
  }
  return sum;
}

async function loadGrid() {
  hideAlert("globalAlert");
  const params = new URLSearchParams();
  const mercado = $("filterMercado").value;
  const origen = $("filterOrigen").value;
  const ejercicio = $("filterEjercicio").value;
  if (mercado) params.set("mercado", mercado);
  if (origen) params.set("origen", origen);
  if (ejercicio) params.set("ejercicio", ejercicio);

  try {
    const data = await apiFetch(`/api/calificaciones?${params.toString()}`);
    state.items = data.items || [];
    state.selectedId = null;
    updateFooterButtons();
    renderGrid();
  } catch (err) {
    showAlert("globalAlert", err.message, "error");
  }
}

function updateFooterButtons() {
  const hasSel = state.selectedId !== null;
  $("btnModificar").disabled = !hasSel;
  $("btnEliminar").disabled = !hasSel;
}

function renderGrid() {
  const tbody = $("gridBody");
  if (!state.items.length) {
    tbody.innerHTML = `<tr><td colspan="14" class="empty-cell">No se encontraron calificaciones para los filtros aplicados.</td></tr>`;
    return;
  }
  tbody.innerHTML = "";

  state.items.forEach((item) => {
    const tr = document.createElement("tr");
    if (item.id === state.selectedId) tr.classList.add("selected-row");

    const fuenteBadge =
      item.fuente === "Archivo"
        ? "badge-archivo"
        : item.fuente === "Manual"
        ? "badge-manual"
        : "badge-sistema";

    const origenLabel =
      item.origen === "Corredor"
        ? `<span class="badge badge-corredor">${item.corredor_id}${item.has_bolsa_base ? " · Local" : ""}</span>`
        : `<span class="badge badge-sistema">Bolsa / Sistema</span>`;

    tr.innerHTML = `
      <td class="col-sel">
        <input type="radio" name="rowSelect" ${item.id === state.selectedId ? "checked" : ""} />
      </td>
      <td>${item.ejercicio}</td>
      <td><strong>${item.mercado}</strong></td>
      <td><strong>${item.instrumento}</strong>${item.no_inscrito ? ' <span class="badge badge-actualizar">No insc.</span>' : ""}</td>
      <td class="mono">${formatDateCL(item.fecha_pago)}</td>
      <td>${item.descripcion}</td>
      <td class="mono">${item.secuencia}</td>
      <td>${item.isfut ? "Sí" : "No"}</td>
      <td>${origenLabel}</td>
      <td class="mono">${Number(item.factor_actualizacion || 0).toFixed(4)}</td>
      <td>
        <button class="btn btn-sm btn-outline btn-ver-factores" data-id="${item.id}" type="button">
          Ver 8–37
        </button>
      </td>
      <td class="mono">${Number(item.sum_factors_8_16 || 0).toFixed(8)}</td>
      <td><span class="badge ${fuenteBadge}">${item.fuente}</span></td>
      <td class="mono">${item.updated_at}</td>
    `;

    tr.addEventListener("click", (e) => {
      if (e.target.closest(".btn-ver-factores")) return;
      state.selectedId = item.id;
      updateFooterButtons();
      renderGrid();
    });

    tr.querySelector(".btn-ver-factores").addEventListener("click", () => openDetalleFactores(item));
    tbody.appendChild(tr);
  });
}

function openDetalleFactores(item) {
  $("modalDetTitle").textContent = `Factores 8–37 · ${item.instrumento} (${item.mercado} ${item.ejercicio})`;
  let rowsHtml = `
    <table class="data-grid">
      <thead><tr><th>Col</th><th>Concepto SII</th><th>Monto ($)</th><th>Factor</th></tr></thead>
      <tbody>
  `;
  state.meta.columns.forEach((c) => {
    const m = Number((item.montos || {})[c.key] || 0).toLocaleString("es-CL");
    const f = Number((item.factores || {})[c.key] || 0).toFixed(8);
    rowsHtml += `<tr><td class="mono"><strong>${c.col}</strong></td><td>${c.name}</td><td class="mono">${m}</td><td class="mono"><strong>${f}</strong></td></tr>`;
  });
  rowsHtml += `</tbody></table>`;
  $("detalleFactoresContent").innerHTML = rowsHtml;
  openModal("modalDetalleFactores");
}

function openModal(id) {
  $(id).classList.remove("hidden");
}
function closeModal(id) {
  $(id).classList.add("hidden");
}

function switchTab(tabId) {
  document.querySelectorAll("#modalCalificacion .tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabId);
  });
  document.querySelectorAll("#modalCalificacion .tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === tabId);
  });
}

function openIngresoModal() {
  state.editingId = null;
  hideAlert("modalCalAlert");
  $("modalCalTitle").textContent = "Ingreso de Calificación Tributaria";

  // Precargar mercado y año según filtro (RF-03)
  $("fMercado").value = $("filterMercado").value || "ACN";
  $("fEjercicio").value = $("filterEjercicio").value || "2026";
  $("fInstrumento").value = "";
  $("fSecuencia").value = "10500";
  $("fDividendo").value = "0";
  $("fFechaPago").value = "2026-05-15";
  $("fValorHistorico").value = "0";
  $("fFactorAct").value = "0";
  $("fTipoSociedad").value = "A";
  $("fDescripcion").value = "";
  $("fIsfut").checked = false;
  $("fNoInscrito").checked = false;

  setMontosInputs({});
  setFactoresInputs({}, 0);
  switchTab("tabBasicos");
  openModal("modalCalificacion");
}

function openModificarModal() {
  const item = state.items.find((x) => x.id === state.selectedId);
  if (!item) return;
  state.editingId = item.id;
  hideAlert("modalCalAlert");
  $("modalCalTitle").textContent = `Modificar Calificación · ${item.instrumento} (${item.origen})`;

  $("fMercado").value = item.mercado;
  $("fEjercicio").value = item.ejercicio;
  $("fInstrumento").value = item.instrumento;
  $("fSecuencia").value = item.secuencia;
  $("fDividendo").value = item.dividendo;
  $("fFechaPago").value = item.fecha_pago;
  $("fValorHistorico").value = item.valor_historico;
  $("fFactorAct").value = item.factor_actualizacion;
  $("fTipoSociedad").value = item.tipo_sociedad || "A";
  $("fDescripcion").value = item.descripcion;
  $("fIsfut").checked = Boolean(item.isfut);
  $("fNoInscrito").checked = Boolean(item.no_inscrito);

  setMontosInputs(item.montos || {});
  setFactoresInputs(item.factores || {}, item.f19b || 0);
  switchTab("tabBasicos");
  openModal("modalCalificacion");
}

function getBasicPayload() {
  return {
    mercado: $("fMercado").value,
    ejercicio: Number($("fEjercicio").value),
    instrumento: $("fInstrumento").value.trim().toUpperCase(),
    secuencia: Number($("fSecuencia").value),
    dividendo: Number($("fDividendo").value || 0),
    fecha_pago: $("fFechaPago").value,
    valor_historico: Number($("fValorHistorico").value || 0),
    factor_actualizacion: Number($("fFactorAct").value || 0),
    tipo_sociedad: $("fTipoSociedad").value,
    descripcion: $("fDescripcion").value.trim(),
    isfut: $("fIsfut").checked,
    no_inscrito: $("fNoInscrito").checked,
  };
}

async function handleCalcularFactores() {
  hideAlert("modalCalAlert");
  try {
    const montos = getMontosPayload();
    const res = await apiFetch("/api/calificaciones/calcular", {
      method: "POST",
      body: { montos },
    });
    setFactoresInputs(res.factors, $("f19bInput").value);
    switchTab("tabFactores");
    if (!res.is_valid_sum_8_16) {
      showAlert(
        "modalCalAlert",
        `Atención: La suma de factores 8 al 16 es ${res.sum_factors_8_16.toFixed(8)} (> 1). Debe corregir antes de grabar.`,
        "error"
      );
    } else {
      showAlert(
        "modalCalAlert",
        `Factores calculados a 8 decimales. Suma 8–16 = ${res.sum_factors_8_16.toFixed(8)} (Válido <= 1).`,
        "success"
      );
    }
  } catch (err) {
    showAlert("modalCalAlert", err.message, "error");
  }
}

async function handleSaveCalificacion(useFactoresTab) {
  hideAlert("modalCalAlert");
  try {
    const payload = {
      ...getBasicPayload(),
      montos: getMontosPayload(),
    };
    if (useFactoresTab) {
      payload.factores = getFactoresPayload();
    }

    let res;
    if (state.editingId) {
      res = await apiFetch(`/api/calificaciones/${state.editingId}`, {
        method: "PUT",
        body: payload,
      });
    } else {
      res = await apiFetch("/api/calificaciones", {
        method: "POST",
        body: payload,
      });
    }

    closeModal("modalCalificacion");
    await loadGrid();
    showAlert("globalAlert", res.message || "Operación completada.", "success");
  } catch (err) {
    showAlert("modalCalAlert", err.message, "error");
  }
}

async function handleDeleteSelected() {
  const item = state.items.find((x) => x.id === state.selectedId);
  if (!item) return;
  if (!confirm(`¿Eliminar la calificación ${item.instrumento} (Secuencia ${item.secuencia})?`)) return;

  hideAlert("globalAlert");
  try {
    const res = await apiFetch(`/api/calificaciones/${item.id}`, { method: "DELETE" });
    await loadGrid();
    showAlert("globalAlert", res.message, "success");
  } catch (err) {
    showAlert("globalAlert", err.message, "error");
  }
}

// Carga masiva CSV
function resetCsvModal() {
  state.csvText = "";
  state.csvFilename = "";
  state.csvPreview = null;
  $("csvFileInput").value = "";
  $("csvPreviewBody").innerHTML = `<tr><td colspan="10" class="empty-cell">Previsualización (vacía hasta cargar un archivo CSV)</td></tr>`;
  $("csvCountNuevos").textContent = "-";
  $("csvCountAct").textContent = "-";
  $("csvCountErr").textContent = "-";
  $("btnConfirmarCsv").disabled = true;
  hideAlert("csvAlert");
}

function getCsvModo() {
  return document.querySelector('input[name="csvModo"]:checked').value;
}

async function handleCsvFileSelected(file) {
  if (!file) return;
  hideAlert("csvAlert");
  state.csvFilename = file.name;
  state.csvText = await file.text();
  await runCsvPreview();
}

async function runCsvPreview() {
  if (!state.csvText) return;
  hideAlert("csvAlert");
  try {
    const res = await apiFetch("/api/carga-masiva/preview", {
      method: "POST",
      body: { csv_text: state.csvText, modo: getCsvModo() },
    });
    state.csvPreview = res;
    const s = res.summary;
    $("csvCountNuevos").textContent = s.nuevos;
    $("csvCountAct").textContent = s.actualizados;
    $("csvCountErr").textContent = s.errores;

    const tbody = $("csvPreviewBody");
    tbody.innerHTML = "";
    res.rows.forEach((r) => {
      const d = r.data;
      const badgeClass =
        r.status === "NUEVO"
          ? "badge-nuevo"
          : r.status === "ACTUALIZAR"
          ? "badge-actualizar"
          : "badge-error";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono">${r.line}</td>
        <td><span class="badge ${badgeClass}">${r.status}</span></td>
        <td>${d.ejercicio}</td>
        <td>${d.mercado}</td>
        <td><strong>${d.instrumento}</strong></td>
        <td class="mono">${formatDateCL(d.fecha_pago)}</td>
        <td>${d.descripcion}</td>
        <td class="mono">${d.secuencia}</td>
        <td class="mono">${Number(d.sum_factors_8_16 || 0).toFixed(8)}</td>
        <td>${r.valid ? "OK" : r.errors.join("; ")}</td>
      `;
      tbody.appendChild(tr);
    });

    if (s.errores > 0) {
      $("btnConfirmarCsv").disabled = true;
      showAlert("csvAlert", `Se detectaron ${s.errores} fila(s) con errores. Corrija el CSV antes de confirmar.`, "error");
    } else if (s.total > 0) {
      $("btnConfirmarCsv").disabled = false;
      showAlert("csvAlert", `Previsualización válida: ${s.nuevos} nuevo(s), ${s.actualizados} actualización(es).`, "success");
    }
  } catch (err) {
    $("btnConfirmarCsv").disabled = true;
    showAlert("csvAlert", err.message, "error");
  }
}

async function handleCsvConfirm() {
  if (!state.csvText) return;
  try {
    const res = await apiFetch("/api/carga-masiva/confirm", {
      method: "POST",
      body: {
        csv_text: state.csvText,
        modo: getCsvModo(),
        filename: state.csvFilename || "carga.csv",
      },
    });
    closeModal("modalCargaMasiva");
    await loadGrid();
    showAlert(
      "globalAlert",
      `${res.message} (Nuevos: ${res.summary.nuevos}, Actualizados: ${res.summary.actualizados})`,
      "success"
    );
  } catch (err) {
    showAlert("csvAlert", err.message, "error");
  }
}

async function openAuditoriaModal() {
  try {
    const data = await apiFetch("/api/auditoria");
    const tbody = $("auditBody");
    tbody.innerHTML = "";
    (data.logs || []).forEach((log) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono">${log.timestamp}</td>
        <td>${log.usuario}</td>
        <td>${log.rol}${log.corredor_id ? ` (${log.corredor_id})` : ""}</td>
        <td><span class="badge badge-manual">${log.accion}</span></td>
        <td>${log.fuente}</td>
        <td class="mono">${log.llave_unica}</td>
      `;
      tbody.appendChild(tr);
    });
    openModal("modalAuditoria");
  } catch (err) {
    showAlert("globalAlert", err.message, "error");
  }
}

async function bootstrap() {
  state.meta = await apiFetch("/api/meta");
  const switcher = $("userSwitcher");
  state.meta.usuarios.forEach((u) => {
    const opt = document.createElement("option");
    opt.value = u.username;
    opt.textContent = `${u.nombre} [${u.rol}]`;
    switcher.appendChild(opt);
  });

  renderSiiFields();
  await loginAs(switcher.value);
  await loadGrid();

  switcher.addEventListener("change", async () => {
    await loginAs(switcher.value);
    await loadGrid();
  });

  $("btnBuscar").addEventListener("click", loadGrid);
  $("btnLimpiar").addEventListener("click", () => {
    $("filterMercado").value = "";
    $("filterOrigen").value = "";
    $("filterEjercicio").value = "";
    loadGrid();
  });

  $("btnIngresar").addEventListener("click", openIngresoModal);
  $("btnModificar").addEventListener("click", openModificarModal);
  $("btnEliminar").addEventListener("click", handleDeleteSelected);

  $("btnBasicosOk").addEventListener("click", () => switchTab("tabMontos"));
  $("btnCalcularFactores").addEventListener("click", handleCalcularFactores);
  $("btnGrabarDesdeMontos").addEventListener("click", () => handleSaveCalificacion(false));
  $("btnGrabarFactores").addEventListener("click", () => handleSaveCalificacion(true));

  $("btnCargarEjemploSII").addEventListener("click", () => {
    setMontosInputs({
      f08: 192770580,
      f09: 64161878,
      f11: 111812860,
      f25: 71298705,
      f30: 15837333,
    });
    $("fValorHistorico").value = "368745318";
  });
  $("btnLimpiarMontos").addEventListener("click", () => setMontosInputs({}));

  document.querySelectorAll("#modalCalificacion .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("btnCargaMasiva").addEventListener("click", () => {
    resetCsvModal();
    openModal("modalCargaMasiva");
  });
  $("btnFormatoCsv").addEventListener("click", () => {
    window.location.href = `/api/carga-masiva/formato?modo=${getCsvModo()}`;
  });
  $("csvFileInput").addEventListener("change", (e) => handleCsvFileSelected(e.target.files[0]));
  document.querySelectorAll('input[name="csvModo"]').forEach((r) => {
    r.addEventListener("change", () => {
      if (state.csvText) runCsvPreview();
    });
  });
  $("btnConfirmarCsv").addEventListener("click", handleCsvConfirm);

  $("btnAuditoria").addEventListener("click", openAuditoriaModal);

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });
}

bootstrap();
