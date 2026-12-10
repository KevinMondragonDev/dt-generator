"use strict";
/* DT Studio: SPA sin dependencias. Todo el texto se inserta con textContent (sin innerHTML) -> sin XSS. */

const $ = (s) => document.querySelector(s);
const PASOS = ["Extrayendo requerimientos", "Clasificando contexto", "Tomando decisiones de arquitectura",
  "Diseñando componentes y verificando trazabilidad", "Detectando preguntas abiertas", "Redactando resumen ejecutivo"];
const TABS = [["resumen", "Resumen"], ["requerimientos", "Requerimientos"], ["arquitectura", "Arquitectura"],
  ["operacion", "Seguridad y operación"], ["infraestructura", "Infraestructura"], ["verificacion", "Verificación"], ["preguntas", "Preguntas"], ["historial", "Historial"],
  ["entrega", "Entrega final"]];
const PUERTA_TAB = { requerimientos: "requerimientos", por_confirmar: "verificacion", trazabilidad: "requerimientos",
  alertas: "verificacion", decisiones: "arquitectura", preguntas: "preguntas", controles: "operacion" };
const SEV = { alta: "chip-mal", media: "chip-aviso", baja: "chip-info" };

const st = { lista: [], filtro: "", id: null, trabajo: null, vista: null, tab: "resumen", catalogo: null };

/* ---------- utilidades DOM ---------- */
function h(tag, props, ...hijos) {
  const el = document.createElement(tag);
  for (const c of hijos.flat(Infinity)) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el[k] = v;
    else if (["value", "checked", "disabled", "selected"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  return el;
}
const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, ...hijos) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  for (const c of hijos) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return el;
}
const chip = (texto, clase = "") => h("span", { class: `chip ${clase}` }, texto);
const tarjeta = (...hijos) => h("section", { class: "tarjeta" }, ...hijos);
const fecha = (iso) => (iso || "").replace("T", " ").slice(0, 16);

function aviso(msg, tipo = "") {
  const el = h("div", { class: `aviso ${tipo}`, role: "status" }, msg);
  $("#avisos").append(el);
  setTimeout(() => el.remove(), tipo === "error" ? 7000 : 3500);
}

/* ---------- API ---------- */
async function api(metodo, ruta, cuerpo, crudo = false) {
  const headers = {};
  const clave = sessionStorage.getItem("dt-clave");
  const autor = localStorage.getItem("dt-autor");
  if (clave) headers["X-API-Key"] = clave;
  if (autor) headers["X-Usuario"] = autor;
  let body;
  if (cuerpo instanceof FormData) body = cuerpo;
  else if (cuerpo !== undefined) { body = JSON.stringify(cuerpo); headers["Content-Type"] = "application/json"; }
  const r = await fetch(ruta, { method: metodo, headers, body });
  if (!r.ok) {
    let detalle = r.statusText;
    try {
      const j = await r.json();
      detalle = typeof j.detail === "string" ? j.detail : (j.detail || []).map((e) => `${e.loc.slice(-1)}: ${e.msg}`).join("; ");
    } catch { /* respuesta sin JSON */ }
    const e = new Error(detalle || `Error ${r.status}`);
    e.status = r.status;
    throw e;
  }
  return crudo ? r : r.json();
}

function exigirAutor() {
  if (localStorage.getItem("dt-autor")) return true;
  aviso("Escribe tu nombre de revisor (arriba a la derecha): cada cambio queda registrado a tu nombre.", "error");
  $("#autor").focus();
  return false;
}

async function mutar(metodo, sub, cuerpo = {}, ok = "Guardado") {
  if (!exigirAutor()) return false;
  try {
    st.vista = await api(metodo, `/dts/${st.id}${sub}`, { ...cuerpo, version: st.vista.dt.version });
    aviso(ok, "exito");
    renderDT();
    refrescarLista();
    return true;
  } catch (e) {
    if (e.status === 409) {
      aviso("Otra persona modificó este DT. Se cargó la última versión; revisa y vuelve a intentar.", "error");
      await cargar();
    } else aviso(e.message, "error");
    return false;
  }
}

const descargar = (formato) => descargarRuta(`/dts/${st.id}/resultado.${formato}`);

/* Descarga con cabeceras (API key / autor); el nombre lo decide el servidor (Content-Disposition). */
async function descargarRuta(ruta, aviso_ = null) {
  try {
    if (aviso_) aviso(aviso_);
    const r = await api("GET", ruta, undefined, true);
    const cd = r.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename\*=UTF-8'([^;]+)/i) || cd.match(/filename="([^"]+)"/i);
    const nombre = m ? decodeURIComponent(m[1]) : ruta.split("/").pop();
    const url = URL.createObjectURL(await r.blob());
    h("a", { href: url, download: nombre }).click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  } catch (e) { aviso(e.message, "error"); }
}

function dialogo(titulo, campos, accion = "Guardar") {
  return new Promise((resolver) => {
    const d = $("#dlg");
    $("#dlg-form").replaceChildren(h("h3", {}, titulo), ...campos, h("menu", {},
      h("button", { class: "btn", value: "cancelar", formnovalidate: true }, "Cancelar"),
      h("button", { class: "btn btn-primario", value: "ok" }, accion)));
    d.returnValue = "";
    d.onclose = () => resolver(d.returnValue === "ok");
    d.showModal();
  });
}

function checksComponentes(dt, marcados = []) {
  return h("div", { class: "checks" }, dt.componentes.map((c) =>
    h("label", {}, h("input", { type: "checkbox", name: "comp", value: c.nombre, checked: marcados.includes(c.nombre) }),
      `${c.nombre} `, chip(c.tipo))));
}
const marcados = () => [...document.querySelectorAll("#dlg-form input[name=comp]:checked")].map((x) => x.value);

/* ---------- lista lateral ---------- */
async function refrescarLista() {
  try { st.lista = await api("GET", "/dts"); renderLista(); } catch (e) { if (e.status === 401) pedirClave(); }
}

function estadoChip(t) {
  if (t.estado === "completado") return t.estado_dt === "aprobado" ? chip("Aprobado", "chip-ok") : chip("En revisión", "chip-aviso");
  if (t.estado === "error") return chip("Error", "chip-mal");
  return chip(t.estado === "pendiente" ? "En cola" : "Generando…", "chip-info");
}

function renderLista() {
  const f = st.filtro.toLowerCase();
  const items = st.lista.filter((t) => t.nombre.toLowerCase().includes(f));
  $("#lista").replaceChildren(...(items.length ? items.map((t) => h("a", {
    class: `item ${t.id === st.id ? "activo" : ""}`, href: `#/dt/${t.id}`,
  }, h("div", { class: "item-nombre", title: t.nombre }, t.nombre),
    h("div", { class: "item-meta" }, estadoChip(t),
      t.confianza != null ? chip(`${t.confianza}/100`) : null,
      t.alertas_abiertas ? chip(`${t.alertas_abiertas} alertas`, "chip-aviso") : null,
      fecha(t.creado)))) : [h("div", { class: "vacio" }, st.lista.length ? "Sin resultados" : "Aún no hay DTs. Crea el primero.")]));
}

/* ---------- vista: nuevo ---------- */
function renderNuevo() {
  let archivo = null;
  const entrada = h("input", { type: "file", accept: ".md,.txt,.pdf,.docx", class: "oculto" });
  const etiqueta = h("span", { class: "tenue" }, "Markdown, texto, PDF o Word · máx. 10 MB");
  const nombre = h("input", { type: "text", maxlength: 120, placeholder: "Se toma del título del documento si lo dejas vacío" });
  const boton = h("button", { class: "btn btn-primario", disabled: true }, "Generar diseño técnico");
  const zona = h("div", { class: "zona", tabindex: 0, role: "button", "aria-label": "Seleccionar documento" },
    h("b", {}, "Arrastra aquí el documento de requerimientos"), etiqueta, h("p", { class: "tenue" }, "o haz clic para elegirlo"));
  const elegir = (f) => {
    if (!f) return;
    archivo = f;
    etiqueta.textContent = `📄 ${f.name} · ${(f.size / 1024).toFixed(0)} KB`;
    boton.disabled = false;
  };
  zona.onclick = () => entrada.click();
  zona.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); entrada.click(); } };
  zona.ondragover = (e) => { e.preventDefault(); zona.classList.add("sobre"); };
  zona.ondragleave = () => zona.classList.remove("sobre");
  zona.ondrop = (e) => { e.preventDefault(); zona.classList.remove("sobre"); elegir(e.dataTransfer.files[0]); };
  entrada.onchange = () => elegir(entrada.files[0]);
  boton.onclick = async () => {
    boton.disabled = true;
    boton.textContent = "Subiendo…";
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      if (nombre.value.trim()) fd.append("nombre", nombre.value.trim());
      const t = await api("POST", "/dts", fd);
      aviso("Documento recibido. Generando el DT…", "exito");
      location.hash = `#/dt/${t.id}`;
      refrescarLista();
    } catch (e) {
      aviso(e.message, "error");
      boton.disabled = false;
      boton.textContent = "Generar diseño técnico";
    }
  };
  $("#principal").replaceChildren(
    h("h1", {}, "Nuevo diseño técnico"),
    h("p", { class: "tenue" }, "La IA local genera un borrador; tú lo revisas y lo apruebas cuando todas las puertas de calidad pasan."),
    tarjeta(zona, entrada, h("div", { class: "fila" },
      h("label", { class: "campo" }, "Nombre de la solución (opcional)", nombre)), h("p"), boton),
    h("div", { class: "pasos-guia" },
      h("div", {}, h("b", {}, "1 · Generación"), h("p", { class: "tenue" }, "Extracción con citas, decisiones contra tu catálogo y reglas de seguridad, plataforma y deploy.")),
      h("div", {}, h("b", {}, "2 · Verificación"), h("p", { class: "tenue" }, "Todo se contrasta con el documento: lo que no tiene respaldo se marca y se excluye.")),
      h("div", {}, h("b", {}, "3 · Revisión"), h("p", { class: "tenue" }, "Confirmas decisiones, resuelves alertas y respondes preguntas. Las reglas se recalculan solas.")),
      h("div", {}, h("b", {}, "4 · Aprobación"), h("p", { class: "tenue" }, "Solo se aprueba si pasan las 7 puertas de calidad. Exporta a Word o Markdown."))));
}

/* ---------- vista: progreso ---------- */
function renderProgreso(t) {
  const m = (t.paso || "").match(/^(\d)\/6/);
  const actual = m ? Number(m[1]) - 1 : -1;
  const seg = Math.max(0, Math.round((Date.now() - new Date(t.creado).getTime()) / 1000));
  const hijos = [h("h1", {}, t.nombre)];
  if (t.estado === "error") {
    hijos.push(tarjeta(h("h2", {}, "No se pudo generar el DT"), h("p", {}, t.error),
      h("button", { class: "btn btn-primario", onclick: async () => {
        try { await api("POST", `/dts/${t.id}/reintentar`); aviso("Reintentando…"); cargar(); } catch (e) { aviso(e.message, "error"); }
      } }, "Reintentar")));
  } else {
    hijos.push(h("p", { class: "tenue" }, t.estado === "pendiente" ? "En cola: empezará en cuanto haya un worker libre."
      : `Generando con IA local · ${Math.floor(seg / 60)} min ${seg % 60} s. Puedes cerrar esta página; el trabajo continúa.`),
      h("ol", { class: "stepper" }, PASOS.map((p, i) => h("li", { class: i < actual ? "hecho" : i === actual ? "actual" : "" },
        h("span", { class: "punto" }, i < actual ? "✓" : i + 1), p))));
  }
  $("#principal").replaceChildren(...hijos);
}

/* ---------- vista: DT ---------- */
async function cargar() {
  const id = st.id;
  if (!id) return;
  try {
    const t = await api("GET", `/dts/${id}`);
    if (id !== st.id) return;
    st.trabajo = t;
    if (t.estado === "completado") {
      if (!st.catalogo) st.catalogo = await api("GET", "/catalogo");
      st.vista = await api("GET", `/dts/${id}/dt`);
      renderDT();
    } else {
      st.vista = null;
      renderProgreso(t);
    }
  } catch (e) {
    if (e.status === 401) pedirClave();
    $("#principal").replaceChildren(tarjeta(h("h2", {}, "No disponible"), h("p", {}, e.message)));
  }
}

function contadores(v) {
  const dt = v.dt;
  return {
    requerimientos: dt.sin_cubrir.length,
    arquitectura: dt.decisiones.filter((d) => !d.revisada).length,
    verificacion: dt.alertas.filter((a) => !a.resuelta && a.severidad !== "baja").length + dt.por_confirmar.length,
    preguntas: dt.preguntas.filter((p) => p.estado === "abierta").length,
  };
}

function renderDT() {
  const v = st.vista, dt = v.dt;
  const editable = dt.estado !== "aprobado";
  const cont = contadores(v);
  const conf = dt.confianza;
  const cab = h("div", { class: "dt-cab" },
    h("div", {}, h("h1", {}, dt.nombre),
      h("div", { class: "fila" }, editable ? chip("En revisión", "chip-aviso") : chip("✔ Aprobado", "chip-ok"),
        chip(`Versión ${dt.version}`), chip(`Confianza IA ${conf}/100`, conf >= 80 ? "chip-ok" : conf >= 50 ? "chip-aviso" : "chip-mal"),
        h("span", { class: "tenue" }, `Generado ${dt.fecha}`))),
    h("div", { class: "fila" },
      h("button", { class: "btn btn-peq btn-primario", onclick: () => { st.tab = "entrega"; renderDT(); } }, "📦 Entrega final"),
      ["docx", "pptx", "md"].map((f) =>
        h("button", { class: "btn btn-peq", onclick: () => descargar(f) },
          { docx: "⬇ Word", pptx: "⬇ Presentación", md: "⬇ Markdown" }[f]))));
  const tabs = h("div", { class: "tabs", role: "tablist" }, TABS.map(([k, t]) =>
    h("button", { class: `tab ${st.tab === k ? "activa" : ""}`, role: "tab", "aria-selected": String(st.tab === k),
      onclick: () => { st.tab = k; history.replaceState(null, "", `#/dt/${st.id}/${k}`); renderDT(); } },
      t, cont[k] ? h("span", { class: "contador" }, cont[k]) : null)));
  const vistaTab = { resumen: tabResumen, requerimientos: tabReqs, arquitectura: tabArq, operacion: tabOperacion,
    verificacion: tabVerificacion, preguntas: tabPreguntas, historial: tabHistorial, entrega: tabEntrega,
    infraestructura: tabInfra }[st.tab] || tabResumen;
  $("#principal").replaceChildren(cab, h("div", { class: "dt-grid" },
    h("div", {}, tabs, vistaTab(dt, editable)), panelPuertas(v, editable)));
}

function panelPuertas(v, editable) {
  const ok = v.puertas.filter((p) => p.ok).length, total = v.puertas.length;
  const pct = Math.round((ok / total) * 100);
  return h("aside", { class: "tarjeta puertas" },
    h("h3", {}, "Puertas de calidad"),
    medidor(pct),
    h("p", { class: "tenue" }, `${ok} de ${total} cumplidas`),
    v.puertas.map((p) => h("div", { class: `puerta ${p.ok ? "ok" : "no"}`, role: "button", tabindex: 0,
      onclick: () => { st.tab = PUERTA_TAB[p.clave] || "resumen"; renderDT(); } },
      h("span", { class: "ic" }, p.ok ? "✓" : "!"), h("div", {}, p.nombre, h("small", {}, p.detalle)))),
    h("p"),
    editable
      ? h("button", { class: "btn btn-ok btn-bloque", disabled: !v.aprobable, title: v.aprobable ? "" : "Resuelve las puertas en rojo",
        onclick: async () => {
          if (await dialogo("Aprobar diseño técnico", [h("p", {}, "El DT quedará bloqueado y registrado como aprobado por ",
            h("b", {}, localStorage.getItem("dt-autor") || "—"), ". ¿Continuar?")], "Aprobar")
            && await mutar("POST", "/aprobar", {}, "DT aprobado ✔ Ya puedes descargar el paquete de entrega")) {
            st.tab = "entrega";
            renderDT();
          }
        } }, v.aprobable ? "Aprobar DT" : "Aprobar (bloqueado)")
      : h("button", { class: "btn btn-bloque", onclick: async () => {
        if (await dialogo("Reabrir DT", [h("p", {}, "Volverá a estado 'en revisión' y se podrá editar. Queda registrado en el historial.")], "Reabrir"))
          mutar("POST", "/reabrir", {}, "DT reabierto");
      } }, "Reabrir para editar"));
}

/* medidor: el ancho se fija por CSSOM (permitido por la CSP; los atributos style en línea no) */
function medidor(pct) {
  const barra = h("div");
  barra.style.width = `${pct}%`;
  return h("div", { class: `medidor ${pct < 50 ? "bajo" : pct < 100 ? "medio" : ""}` }, barra);
}

/* ---------- pestañas ---------- */
function tabResumen(dt) {
  const seg = dt.reglas.listas.seguridad || [];
  return h("div", {},
    h("div", { class: "rejilla" },
      h("div", { class: "kpi" }, h("b", {}, dt.requerimientos.length), h("span", {}, "Requerimientos verificados")),
      h("div", { class: "kpi" }, h("b", {}, dt.componentes.length), h("span", {}, "Componentes")),
      h("div", { class: "kpi" }, h("b", {}, seg.length), h("span", {}, "Controles de seguridad")),
      h("div", { class: "kpi" }, h("b", {}, dt.alertas.filter((a) => !a.resuelta).length), h("span", {}, "Alertas abiertas"))),
    h("p"),
    tarjeta(h("h2", {}, "Resumen ejecutivo"), h("p", {}, dt.resumen)),
    tarjeta(h("h2", {}, "Alcance"),
      [["Actores", dt.alcance.actores], ["Entidades", dt.alcance.entidades], ["Integraciones externas", dt.alcance.integraciones]]
        .map(([t, xs]) => h("div", {}, h("h4", {}, t), h("div", { class: "fila" }, xs.length ? xs.map((x) => chip(x)) : "—"), h("p")))));
}

function tabReqs(dt, editable) {
  const filas = dt.requerimientos.map((r) => {
    const comps = dt.trazabilidad[r.id] || [];
    return h("tr", { class: comps.length ? "" : "sin" },
      h("td", {}, h("b", {}, r.id)),
      h("td", {}, chip(r.tipo === "funcional" ? "Funcional" : "No funcional", r.tipo === "funcional" ? "chip-info" : "")),
      h("td", {}, r.descripcion, r.origen === "arquitecto" ? [" ", chip("agregado por arquitectura", "chip-aviso")] : null),
      h("td", {}, comps.length ? h("div", { class: "fila" }, comps.map((c) => chip(c))) : chip("SIN CUBRIR", "chip-mal")),
      h("td", {}, editable ? h("button", { class: "btn btn-peq", onclick: async () => {
        if (await dialogo(`Cobertura de ${r.id}`, [h("p", { class: "tenue" }, r.descripcion), checksComponentes(dt, comps)])) {
          const sel = marcados();
          if (!sel.length) return aviso("Elige al menos un componente", "error");
          mutar("PUT", `/requerimientos/${r.id}/cobertura`, { componentes: sel }, `Cobertura de ${r.id} actualizada`);
        }
      } }, "Editar") : null));
  });
  return tarjeta(h("div", { class: "fila entre" }, h("h2", {}, "Requerimientos y trazabilidad"),
    dt.sin_cubrir.length ? chip(`${dt.sin_cubrir.length} sin cubrir`, "chip-mal") : chip("Cobertura 100%", "chip-ok")),
  h("table", {}, h("thead", {}, h("tr", {}, ["ID", "Tipo", "Descripción", "Componentes", ""].map((x) => h("th", {}, x)))),
    h("tbody", {}, filas)));
}

function tabArq(dt, editable) {
  const c = dt.contexto;
  const ctx = {
    pii: h("input", { type: "checkbox", checked: c.contiene_pii, disabled: !editable }),
    fin: h("input", { type: "checkbox", checked: c.datos_financieros, disabled: !editable }),
    exp: h("select", { disabled: !editable }, ["internet", "interna"].map((o) => h("option", { value: o, selected: o === c.exposicion }, o))),
    cri: h("select", { disabled: !editable }, ["alta", "media", "baja"].map((o) => h("option", { value: o, selected: o === c.criticidad }, o))),
    usu: h("input", { type: "number", min: 0, value: String(c.usuarios_concurrentes), disabled: !editable }),
  };
  const guardarCtx = h("button", { class: "btn btn-primario btn-peq", onclick: () => {
    const cambios = {};
    if (ctx.pii.checked !== c.contiene_pii) cambios.contiene_pii = ctx.pii.checked;
    if (ctx.fin.checked !== c.datos_financieros) cambios.datos_financieros = ctx.fin.checked;
    if (ctx.exp.value !== c.exposicion) cambios.exposicion = ctx.exp.value;
    if (ctx.cri.value !== c.criticidad) cambios.criticidad = ctx.cri.value;
    const u = Number(ctx.usu.value);
    if (!Number.isInteger(u) || u < 0) return aviso("Usuarios concurrentes debe ser un entero ≥ 0", "error");
    if (u !== c.usuarios_concurrentes) cambios.usuarios_concurrentes = u;
    if (!Object.keys(cambios).length) return aviso("No hay cambios");
    mutar("PATCH", "/contexto", cambios, "Contexto actualizado: seguridad, plataforma y deploy recalculados");
  } }, "Guardar contexto");

  const pendientes = dt.decisiones.filter((d) => !d.revisada).length;
  const adrs = dt.decisiones.map((d, i) => {
    const def = (st.catalogo || []).find((x) => x.clave === d.clave);
    const opciones = def ? Object.entries(def.opciones) : [[d.opcion, ""]];
    const desc = h("p", { class: "tenue" }, def?.opciones[d.opcion] || "");
    const sel = h("select", { disabled: !editable, onchange: () => { desc.textContent = def?.opciones[sel.value] || ""; } },
      opciones.map(([k]) => h("option", { value: k, selected: k === d.opcion }, k)));
    const just = h("textarea", { disabled: !editable, maxlength: 1000 }, d.justificacion);
    return h("div", { class: `adr ${d.revisada ? "revisada" : "pendiente"}` },
      h("div", { class: "fila entre" }, h("h3", {}, `ADR-${i + 1}: ${d.pregunta}`),
        d.origen === "arquitecto" ? chip("Arquitecto", "chip-info") : d.revisada ? chip("IA · confirmada", "chip-ok") : chip("IA · pendiente", "chip-aviso")),
      h("label", { class: "campo" }, "Decisión", sel), desc,
      h("label", { class: "campo" }, "Justificación", just),
      editable ? h("div", { class: "fila" },
        h("button", { class: "btn btn-peq btn-primario", onclick: () => {
          if (sel.value === d.opcion && just.value.trim() === d.justificacion) return aviso("No hay cambios");
          mutar("PUT", `/decisiones/${d.clave}`, { opcion: sel.value, justificacion: just.value }, "Decisión guardada; reglas recalculadas");
        } }, "Guardar cambio"),
        d.revisada ? null : h("button", { class: "btn btn-peq", onclick: () => mutar("POST", `/decisiones/${d.clave}/confirmar`, {}, "Decisión confirmada") }, "Confirmar sin cambios"))
        : null);
  });

  return h("div", {},
    tarjeta(h("div", { class: "fila entre" }, h("h2", {}, "Clasificación de la solución"), editable ? guardarCtx : null),
      h("p", { class: "tenue" }, "Cambiar la clasificación recalcula automáticamente los controles de seguridad, plataforma y deploy."),
      h("div", { class: "rejilla" },
        h("label", { class: "interruptor" }, ctx.pii, "Datos personales (PII)"),
        h("label", { class: "interruptor" }, ctx.fin, "Datos financieros"),
        h("label", { class: "campo" }, "Exposición", ctx.exp),
        h("label", { class: "campo" }, "Criticidad", ctx.cri),
        h("label", { class: "campo" }, "Usuarios concurrentes", ctx.usu)),
      c.justificacion ? h("p", { class: "tenue" }, c.justificacion) : null),
    h("div", { class: "fila entre" }, h("h2", {}, "Decisiones de arquitectura (ADR)"),
      editable && pendientes ? h("button", { class: "btn btn-peq", onclick: () => mutar("POST", "/decisiones/confirmar-todas", {}, "Decisiones confirmadas") },
        `Confirmar las ${pendientes} pendientes`) : null),
    adrs,
    tarjeta(h("h2", {}, "Diagrama de componentes"), diagramaSVG(dt)),
    tarjeta(h("h2", {}, "Componentes"), h("table", {},
      h("thead", {}, h("tr", {}, ["Componente", "Tipo", "Responsabilidad", "Cubre"].map((x) => h("th", {}, x)))),
      h("tbody", {}, dt.componentes.map((x) => h("tr", {}, h("td", {}, h("b", {}, x.nombre)), h("td", {}, chip(x.tipo)),
        h("td", {}, x.responsabilidad), h("td", {}, h("div", { class: "fila" }, x.cubre.map((r) => chip(r))))))))));
}

function tabOperacion(dt) {
  const L = dt.reglas.listas, V = dt.reglas.valores;
  const val = (k, d = "Por definir") => (V[k] ? V[k].valor : d);
  const lista = (xs) => h("ul", {}, (xs || []).map((x) => h("li", {}, x.valor, " ", h("span", { class: "tenue" }, `(${x.regla})`))));
  return h("div", {},
    tarjeta(h("h2", {}, "Seguridad"), h("p", { class: "tenue" }, "Controles definidos por reglas deterministas (policy-as-code), no por la IA."),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Control"), h("th", {}, "Regla que lo exige"))),
        h("tbody", {}, (L.seguridad || []).map((x) => h("tr", {}, h("td", {}, x.valor), h("td", {}, chip(x.regla))))))),
    h("div", { class: "rejilla" },
      tarjeta(h("h2", {}, "Plataforma"), h("p", {}, h("b", {}, val("plataforma_base"))), lista(L.plataforma)),
      tarjeta(h("h2", {}, "Deploy y ambientes"),
        h("p", {}, "Estrategia: ", chip(val("estrategia_deploy"), "chip-info")),
        h("div", { class: "pipeline" }, (val("ambientes", []) || []).map((a) => chip(a))), lista(L.deploy)),
      tarjeta(h("h2", {}, "Observabilidad y continuidad"),
        h("p", {}, "RTO ", chip(val("rto", "—")), " · RPO ", chip(val("rpo", "—"))), lista(L.observabilidad))),
    tarjeta(h("h4", {}, "Reglas aplicadas"), h("div", { class: "fila" }, dt.reglas.aplicadas.map((r) => chip(r)))));
}

function tabVerificacion(dt, editable) {
  const porConfirmar = dt.por_confirmar.map((texto, i) => h("div", { class: "alerta abierta" },
    h("p", {}, h("b", {}, "«", texto, "»")),
    h("p", { class: "tenue" }, "La IA lo propuso pero no encontró respaldo textual en el documento. No forma parte del diseño hasta que lo confirmes."),
    editable ? h("div", { class: "fila" },
      h("button", { class: "btn btn-peq btn-primario", onclick: async () => {
        const tipo = h("select", { name: "tipo" }, h("option", { value: "funcional" }, "Funcional"), h("option", { value: "no_funcional" }, "No funcional"));
        if (await dialogo("Incluir requerimiento", [h("p", {}, texto), h("label", { class: "campo" }, "Tipo", tipo),
          h("label", { class: "campo" }, "Componentes que lo implementan"), checksComponentes(dt)], "Incluir")) {
          const sel = marcados();
          if (!sel.length) return aviso("Elige al menos un componente", "error");
          mutar("POST", `/por-confirmar/${i}`, { accion: "incluir", tipo: tipo.value, componentes: sel }, "Requerimiento incluido");
        }
      } }, "Incluir…"),
      h("button", { class: "btn btn-peq", onclick: () => mutar("POST", `/por-confirmar/${i}`, { accion: "descartar" }, "Descartado") }, "Descartar"))
      : null));
  const alertas = dt.alertas.map((a, i) => {
    const nota = h("textarea", { placeholder: "¿Cómo se verificó o corrigió? (obligatorio)", maxlength: 1000 });
    return h("div", { class: `alerta ${a.resuelta ? "cerrada" : "abierta"}` },
      h("div", { class: "fila" }, chip(a.severidad, SEV[a.severidad]), chip(a.tipo), a.resuelta ? chip("Resuelta", "chip-ok") : null),
      h("p", {}, a.mensaje),
      a.resuelta ? h("p", { class: "tenue" }, "✔ ", a.nota)
        : editable ? h("div", {}, nota, h("p"), h("button", { class: "btn btn-peq btn-primario", onclick: () => {
          if (!nota.value.trim()) return aviso("Escribe cómo se resolvió", "error");
          mutar("POST", `/alertas/${i}/resolver`, { nota: nota.value }, "Alerta resuelta");
        } }, "Marcar como resuelta")) : null);
  });
  return h("div", {},
    tarjeta(h("h2", {}, "Índice de confianza de la generación"),
      h("p", {}, h("b", {}, `${dt.confianza}/100`), " · Resume cuánto tuvo que corregirse o descartarse automáticamente. Las alertas media/alta deben resolverse para aprobar.")),
    dt.por_confirmar.length ? h("div", {}, h("h2", {}, `Requerimientos sin respaldo (${dt.por_confirmar.length})`), porConfirmar) : null,
    h("h2", {}, `Alertas de verificación (${dt.alertas.length})`),
    alertas.length ? alertas : tarjeta(h("p", {}, "Sin alertas: todo lo generado está respaldado por el documento.")));
}

function tabPreguntas(dt, editable) {
  return h("div", {}, h("p", { class: "tenue" }, "Responde cada pregunta o difiérela explícitamente (queda registrada como pendiente de negocio)."),
    dt.preguntas.map((p, i) => {
      const resp = h("textarea", { maxlength: 2000, placeholder: "Respuesta de negocio…", disabled: !editable }, p.respuesta);
      return h("div", { class: `alerta ${p.estado === "abierta" ? "abierta" : "cerrada"}` },
        h("div", { class: "fila entre" }, h("b", {}, `${i + 1}. ${p.texto}`),
          chip(p.estado, p.estado === "respondida" ? "chip-ok" : p.estado === "diferida" ? "chip-info" : "chip-aviso")),
        h("p"), resp, h("p"),
        editable ? h("div", { class: "fila" },
          h("button", { class: "btn btn-peq btn-primario", onclick: () => {
            if (!resp.value.trim()) return aviso("Escribe la respuesta o difiérela", "error");
            mutar("POST", `/preguntas/${i}`, { respuesta: resp.value, diferir: false }, "Pregunta respondida");
          } }, "Responder"),
          h("button", { class: "btn btn-peq", onclick: () => mutar("POST", `/preguntas/${i}`, { respuesta: resp.value, diferir: true }, "Pregunta diferida") }, "Diferir"))
          : null);
    }));
}

function tabHistorial(dt) {
  return h("div", {},
    tarjeta(h("h2", {}, "Historial de cambios"), h("ul", { class: "timeline" }, [...dt.historial].reverse().map((x) =>
      h("li", {}, h("b", {}, `v${x.version} · ${x.accion}`), h("div", { class: "tenue" }, `${x.autor} · ${fecha(x.fecha)}`))))),
    tarjeta(h("h2", {}, "Llamadas al modelo"), h("p", { class: "tenue" }, "Descarga la auditoría completa (prompts y respuestas) con el botón ⬇ Auditoría."),
      h("table", {}, h("thead", {}, h("tr", {}, ["Tarea", "Modelo", "Intentos", "Segundos", "Estado"].map((x) => h("th", {}, x)))),
        h("tbody", {}, dt.traza_llm.map((t) => h("tr", {}, h("td", {}, t.tarea), h("td", {}, t.modelo),
          h("td", {}, t.intentos > 1 ? chip(t.intentos, "chip-aviso") : t.intentos), h("td", {}, t.segundos),
          h("td", {}, t.estado === "ok" ? chip("ok", "chip-ok") : chip("fallo", "chip-mal"))))))));
}

/* ---------- infraestructura: nube o centro de datos, red, workspaces ---------- */
const tieneInfra = (dt) => !!(dt.infraestructura && dt.infraestructura.ambientes && dt.infraestructura.ambientes.length);
const NIVEL = { publica: "Pública", aplicacion: "Aplicación", datos: "Datos", endpoints: "Endpoints privados" };
const tablaSimple = (enc, filas, mono = []) => h("div", { class: "tabla-scroll" }, h("table", {},
  h("thead", {}, h("tr", {}, enc.map((e) => h("th", {}, e)))),
  h("tbody", {}, filas.map((f) => h("tr", {}, f.map((x, i) => h("td", mono.includes(i) ? { class: "mono" } : {}, x)))))));

function tabInfra(dt, editable) {
  if (!tieneInfra(dt)) {
    return tarjeta(h("h2", {}, "Infraestructura"), h("p", { class: "tenue" },
      "Este DT no tiene plan de infraestructura (se generó antes de esta función o falta conocimiento/infraestructura.yaml). ",
      "Cualquier cambio en Arquitectura lo recalcula."));
  }
  const P = dt.infraestructura, lz = P.landing_zone, par = P.parametros, fij = P.parametros_fijados || {};
  const prov = dt.decisiones.find((d) => d.clave === "proveedor_nube");
  const ent = {
    bloque: h("input", { type: "text", value: fij.bloque || "", placeholder: par.bloque, maxlength: 18, disabled: !editable, class: "mono" }),
    region: h("input", { type: "text", value: fij.region || "", placeholder: par.region, maxlength: 60, disabled: !editable }),
    region_dr: h("input", { type: "text", value: fij.region_dr || "", placeholder: par.region_dr || "—", maxlength: 60, disabled: !editable }),
  };
  const guardar = () => {
    const b = ent.bloque.value.trim();
    if (b && !/^\d{1,3}(\.\d{1,3}){3}\/\d{1,2}$/.test(b)) { aviso("El bloque debe tener formato CIDR, p. ej. 10.70.0.0/17", "error"); return; }
    mutar("PATCH", "/infraestructura", { bloque: b, region: ent.region.value.trim(), region_dr: ent.region_dr.value.trim() },
      "Infraestructura recalculada: subredes, workspaces y Terraform actualizados");
  };
  const ambSel = h("select", {}, P.ambientes.map((a) => h("option", { value: a.nombre, selected: a.produccion }, a.nombre)));
  const zonaSub = h("div");
  const pintarSub = () => {
    const a = P.ambientes.find((x) => x.nombre === ambSel.value) || P.ambientes[0];
    zonaSub.replaceChildren(
      h("p", { class: "tenue" }, `${P.red_nombre} `, h("b", { class: "mono" }, a.cidr), ` · ${a.zonas.length} zona(s) · región ${a.region} · `,
        `${lz.unidad}: `, h("b", {}, a.unidad)),
      tablaSimple(["Nivel", "Zona", "CIDR", "Uso"], a.subredes.map((s) => [NIVEL[s.nivel] || s.nivel, s.zona, s.cidr, s.uso]), [2]),
      h("p", { class: "tenue" }, "Dimensionamiento inicial: ", `cómputo ${a.dimensionamiento.computo}; base de datos ${a.dimensionamiento.base_datos}; respaldo ${a.dimensionamiento.respaldo}.`));
  };
  ambSel.addEventListener("change", pintarSub);
  pintarSub();
  const img = h("img", { alt: "Diagrama de red de producción", class: "previa" });
  cargarPrevia(img, "infraestructura");
  const r = P.recuperacion;

  return h("div", {},
    tarjeta(h("div", { class: "fila entre" }, h("div", {},
      h("h2", {}, P.proveedor_nombre),
      h("p", { class: "tenue" }, `${lz.herramienta} · una ${lz.unidad.toLowerCase()} por ambiente, agrupadas por ${lz.agrupacion.toLowerCase()}.`,
        prov ? ` Origen: ${prov.justificacion}` : "")),
      editable ? h("button", { class: "btn btn-peq", onclick: () => { st.tab = "arquitectura"; renderDT(); } }, "Cambiar proveedor (ADR)") : null),
      h("div", { class: "rejilla" },
        h("label", { class: "campo" }, "Bloque de red asignado (IPAM)", ent.bloque,
          h("small", { class: P.bloque_confirmado ? "tenue" : "aviso-texto" },
            P.bloque_confirmado ? "Fijado por arquitectura" : `Propuesto ${par.bloque} (derivado del nombre): confírmalo con redes`)),
        h("label", { class: "campo" }, "Región principal", ent.region),
        h("label", { class: "campo" }, "Región de recuperación (DR)", ent.region_dr,
          h("small", { class: "tenue" }, dt.contexto.criticidad === "alta" ? "Criticidad alta: se planifica DR en otra región" : "Solo aplica con criticidad alta"))),
      editable ? h("div", { class: "fila" }, h("button", { class: "btn btn-primario btn-peq", onclick: guardar }, "Guardar y recalcular"),
        h("small", { class: "tenue" }, "Vacío = usar el valor propuesto. Se valida que el bloque sea privado y alcance para todos los ambientes.")) : null),
    tarjeta(h("h2", {}, "Red de producción"),
      h("button", { class: "previa-marco", title: "Ver en grande", onclick: () => ampliar(img.src, "Red de producción") }, img)),
    tarjeta(h("h2", {}, `${lz.unidad} y workspaces por ambiente`),
      tablaSimple(["Ambiente", lz.unidad, lz.agrupacion, "Workspace Terraform", "Estado remoto", "Red (CIDR)"],
        P.ambientes.map((a) => [a.nombre, a.unidad, a.agrupacion, a.workspace, a.estado, a.cidr]), [1, 3, 4, 5])),
    tarjeta(h("div", { class: "fila entre" }, h("h2", {}, "Subredes"), h("label", { class: "fila" }, "Ambiente ", ambSel)), zonaSub),
    tarjeta(h("h2", {}, "Servicios administrados"),
      tablaSimple(["Capacidad", "Servicio", "Por qué"], P.servicios.map((s) => [s.capacidad, s.servicio, s.motivo]))),
    tarjeta(h("h2", {}, "Reglas de red"), h("p", { class: "tenue" }, `${P.firewall}. Todo lo no listado se deniega.`),
      tablaSimple(["Origen", "Destino", "Puerto", "Motivo"], P.flujos.map((f) => [f.origen, f.destino, f.puerto, f.motivo]), [2])),
    h("div", { class: "rejilla" },
      tarjeta(h("h2", {}, "Conectividad externa"), P.conectividad.length
        ? tablaSimple(["Sistema", "Vía", "Seguridad"], P.conectividad.map((c) => [c.sistema, c.via, c.seguridad]))
        : h("p", { class: "tenue" }, "Sin integraciones externas.")),
      tarjeta(h("h2", {}, "Recuperación ante desastres"),
        h("p", {}, chip(r.estrategia, "chip-info")), h("p", {}, `Región principal ${r.region_principal} · DR ${r.region_dr}`),
        h("p", {}, "RTO ", chip(r.rto), " · RPO ", chip(r.rpo)), h("p", { class: "tenue" }, r.detalle))),
    tarjeta(h("h2", {}, "Infraestructura como código"),
      h("p", { class: "tenue" }, `${P.iac.herramienta}: un workspace y un estado remoto por ambiente. El paquete de entrega incluye `,
        h("code", {}, "06_Infraestructura/terraform"), " con backend.tf y terraform.tfvars por ambiente (sin secretos)."),
      h("pre", { class: "codigo" }, P.iac.estructura.join("\n")),
      h("p", {}, "Etiquetas obligatorias: ", Object.entries(P.etiquetas).map(([k, v]) => chip(`${k}=${v}`)))));
}

/* ---------- entrega final: revisión de todo + paquete para presentar ---------- */
const DIAGRAMAS = [["contexto", "Contexto (C4 nivel 1)", "Quién usa la solución y con qué sistemas se integra"],
  ["componentes", "Componentes", "Frontends, servicios, datos e integraciones"],
  ["despliegue", "Despliegue", "Pipeline CI/CD, ambientes y estrategia de salida a producción"],
  ["infraestructura", "Red de producción", "Subredes, servicios administrados, salida a internet y enlaces privados"]];
const vistasPrevias = new Map(); // "id:version:clave" -> URL blob (se reutiliza mientras no cambie la versión)

function aprobacion(dt) {
  if (dt.estado !== "aprobado") return null;
  return [...dt.historial].reverse().find((x) => String(x.accion).toUpperCase().includes("APROBADO")) || {};
}

function tabEntrega(dt) {
  const v = st.vista, ap = aprobacion(dt);
  const pendientes = v.puertas.filter((p) => !p.ok);
  const L = dt.reglas.listas, V = dt.reglas.valores, val = (k) => (V[k] ? V[k].valor : null);
  const cuenta = (estado) => dt.preguntas.filter((p) => p.estado === estado).length;
  const ia = dt.decisiones.filter((d) => d.origen !== "arquitecto").length;

  const estado = ap
    ? tarjeta(h("div", { class: "fila" }, h("span", { class: "sello ok" }, "✔"), h("div", {},
      h("h2", {}, "Listo para presentar"),
      h("p", {}, `Aprobado por `, h("b", {}, ap.autor || "—"), ` el ${fecha(ap.fecha)} · versión ${dt.version}. `,
        "Los archivos llevan esta versión y un manifiesto SHA-256 para comprobar que no se alteraron."))))
    : tarjeta(h("div", { class: "fila" }, h("span", { class: "sello aviso" }, "!"), h("div", {},
      h("h2", {}, `Borrador: faltan ${pendientes.length} de ${v.puertas.length} puertas`),
      h("p", {}, "Puedes descargar todo para revisarlo, pero cada archivo saldrá marcado como BORRADOR. ",
        "Aprueba el DT para generar la versión final."),
      h("div", { class: "fila" }, pendientes.map((p) => h("button", { class: "btn btn-peq",
        onclick: () => { st.tab = PUERTA_TAB[p.clave] || "resumen"; renderDT(); } }, `Resolver: ${p.nombre}`))))));

  // Revisión final: todo lo que contiene el DT en una lista verificable, con acceso directo a cada sección
  const fila = (ok, titulo, detalle, tab) => h("div", { class: `revision-fila ${ok ? "ok" : "no"}`, role: "button", tabindex: 0,
    onclick: () => { st.tab = tab; renderDT(); }, onkeydown: (e) => { if (e.key === "Enter") { st.tab = tab; renderDT(); } } },
  h("span", { class: "ic" }, ok ? "✓" : "!"), h("div", {}, h("b", {}, titulo), h("small", {}, detalle)), h("span", { class: "ir" }, "›"));
  const p = Object.fromEntries(v.puertas.map((x) => [x.clave, x.ok]));
  const revision = tarjeta(h("h2", {}, "Revisión final"),
    h("p", { class: "tenue" }, "Repasa cada punto antes de presentar. Haz clic en uno para ir a su sección."),
    fila(p.requerimientos && p.por_confirmar, `Requerimientos: ${dt.requerimientos.length} verificados contra el documento`,
      `${dt.requerimientos.filter((r) => r.origen === "arquitecto").length} agregados por arquitectura · ${dt.por_confirmar.length} dudosos sin resolver`, "requerimientos"),
    fila(p.trazabilidad, `Trazabilidad: ${dt.requerimientos.length - dt.sin_cubrir.length}/${dt.requerimientos.length} cubiertos`,
      dt.sin_cubrir.length ? `Sin cubrir: ${dt.sin_cubrir.join(", ")}` : `${dt.componentes.length} componentes`, "requerimientos"),
    fila(p.decisiones, `Decisiones de arquitectura: ${dt.decisiones.filter((d) => d.revisada).length}/${dt.decisiones.length} revisadas`,
      dt.decisiones.map((d) => `${d.clave.replace(/_/g, " ")}: ${d.opcion.replace(/_/g, " ")}`).join(" · ") + ` (${dt.decisiones.length - ia} cambiadas por arquitectura)`, "arquitectura"),
    fila(p.controles, `Seguridad: ${(L.seguridad || []).length} controles obligatorios`,
      `Plataforma: ${val("plataforma_base") || "—"} · Deploy: ${val("estrategia_deploy") || "—"} · RTO/RPO: ${val("rto") || "—"}/${val("rpo") || "—"}`, "operacion"),
    fila(tieneInfra(dt) && !!(dt.infraestructura.bloque_confirmado), tieneInfra(dt)
      ? `Infraestructura: ${dt.infraestructura.proveedor_nombre} · ${dt.infraestructura.ambientes.length} ambientes`
      : "Infraestructura sin plan",
    tieneInfra(dt) ? `Red ${dt.infraestructura.parametros.bloque}${dt.infraestructura.bloque_confirmado ? " (IPAM)" : " — propuesta, confírmala en el IPAM"} · región ${dt.infraestructura.parametros.region}`
      : "Define el proveedor en Arquitectura", "infraestructura"),
    fila(p.alertas, `Verificación: ${dt.alertas.filter((a) => a.resuelta).length}/${dt.alertas.length} alertas resueltas`,
      `Índice de confianza de la IA: ${dt.confianza}/100`, "verificacion"),
    fila(p.preguntas, `Preguntas de negocio: ${cuenta("respondida")} respondidas · ${cuenta("diferida")} diferidas · ${cuenta("abierta")} abiertas`,
      cuenta("diferida") ? "Las diferidas se listan como pendientes en la presentación y en el LEEME" : "Nada pendiente con negocio", "preguntas"),
    fila(!!ap, ap ? `Aprobado por ${ap.autor || "—"}` : "Aprobación pendiente", ap ? fecha(ap.fecha) : "Se habilita cuando pasan todas las puertas", "historial"));

  // Diagramas con vista previa y descargas
  const diagramas = tarjeta(h("h2", {}, "Diagramas"),
    h("p", { class: "tenue" }, "Generados por código desde el DT: siempre coinciden con lo aprobado. SVG para editar o escalar, PNG para documentos, Mermaid para wikis."),
    h("div", { class: "galeria" }, DIAGRAMAS.filter(([k]) => k !== "infraestructura" || tieneInfra(dt)).map(([clave, titulo, desc]) => {
      const img = h("img", { alt: `Diagrama de ${titulo}`, class: "previa" });
      cargarPrevia(img, clave);
      return h("figure", { class: "diagrama-tarjeta" },
        h("button", { class: "previa-marco", title: "Ver en grande", onclick: () => ampliar(img.src, titulo) }, img),
        h("figcaption", {}, h("b", {}, titulo), h("small", { class: "tenue" }, desc),
          h("div", { class: "fila" }, ["svg", "png", "mmd"].map((f) => h("button", { class: "btn btn-peq",
            onclick: () => descargarRuta(`/dts/${st.id}/diagramas/${clave}.${f}?descargar=true`) },
          f === "mmd" ? "Mermaid" : f.toUpperCase())))));
    })));

  // Entregables
  const entregable = (icono, titulo, desc, accion, primario = false) => h("div", { class: `entregable ${primario ? "principal" : ""}` },
    h("span", { class: "icono" }, icono), h("div", {}, h("b", {}, titulo), h("small", { class: "tenue" }, desc)),
    h("button", { class: `btn ${primario ? "btn-primario" : ""}`, onclick: accion }, "Descargar"));
  const entregables = tarjeta(h("h2", {}, "Entregables"),
    entregable("📦", "Paquete de entrega completo (.zip)",
      "Todo lo de abajo organizado en carpetas + informe de revisión final (LEEME) + manifiesto SHA-256 + trazabilidad en Excel (CSV) + auditoría de la IA",
      () => descargarRuta(`/dts/${st.id}/paquete.zip`, "Preparando el paquete…"), true),
    entregable("📊", "Presentación ejecutiva (PowerPoint)", "14 diapositivas: alcance, contexto, decisiones, arquitectura, seguridad, despliegue, infraestructura, calidad y pendientes",
      () => descargarRuta(`/dts/${st.id}/resultado.pptx`, "Generando la presentación…")),
    entregable("📄", "Diseño técnico (Word)", "Documento completo con diagramas, para circular y firmar", () => descargar("docx")),
    entregable("📝", "Diseño técnico (Markdown)", "Para el repositorio o la wiki; diagramas en Mermaid", () => descargar("md")),
    entregable("🧾", "Datos y auditoría (JSON / JSONL)", "DT estructurado y cada llamada a la IA (prompts y respuestas)",
      () => { descargar("json"); descargar("jsonl"); }));

  return h("div", {}, estado, revision, diagramas, entregables);
}

async function cargarPrevia(img, clave) {
  const k = `${st.id}:${st.vista.dt.version}:${clave}`;
  if (!vistasPrevias.has(k)) {
    try {
      const r = await api("GET", `/dts/${st.id}/diagramas/${clave}.svg`, undefined, true);
      vistasPrevias.set(k, URL.createObjectURL(await r.blob()));
    } catch (e) { img.alt = `No se pudo cargar: ${e.message}`; return; }
  }
  img.src = vistasPrevias.get(k);
}

function ampliar(src, titulo) {
  if (!src) return;
  const d = $("#dlg");
  d.classList.add("dlg-ancho");
  $("#dlg-form").replaceChildren(h("h3", {}, titulo), h("div", { class: "ampliado" }, h("img", { src, alt: titulo })),
    h("menu", {}, h("button", { class: "btn btn-primario", value: "ok" }, "Cerrar")));
  d.onclose = () => d.classList.remove("dlg-ancho");
  d.showModal();
}

/* ---------- diagrama SVG (a partir del Mermaid generado por el dominio) ---------- */
function diagramaSVG(dt) {
  const nid = (x) => x.replace(/[^\p{L}\p{N}_]/gu, "_");
  const tipos = Object.fromEntries(dt.componentes.map((c) => [nid(c.nombre), c.tipo]));
  const nodos = new Map(), aristas = [];
  for (const linea of dt.diagrama.split("\n").slice(1)) {
    const t = linea.trim();
    const a = t.match(/^(\S+)\s+(-->|-\.->)\s+(\S+)$/);
    if (a) { aristas.push([a[1], a[3], a[2] !== "-->"]); continue; }
    const n = t.match(/^([^\s[({]+)[[({]+.*?"(.*)"/u);
    if (n) nodos.set(n[1], n[2].replace(/^👤\s*/u, ""));
  }
  const COLS = ["Actores", "Frontend", "Backend / procesos", "Datos y mensajería", "Integraciones", "Externos"];
  const COLORES = ["#eef2ff", "#e8f3ff", "#e9f7ef", "#fff4e0", "#f3ecff", "#f4f6fa"];
  const col = (id) => id.startsWith("act_") ? 0 : id.startsWith("ext_") ? 5
    : ({ frontend: 1, backend: 2, batch: 2, otro: 2, base_datos: 3, cola_mensajes: 3, integracion: 4 })[tipos[id]] ?? 2;
  const filas = COLS.map(() => 0), pos = new Map();
  const W = 150, H = 40, GX = 32, GY = 18;
  for (const [id] of nodos) {
    const c = col(id);
    pos.set(id, { x: 16 + c * (W + GX), y: 34 + filas[c] * (H + GY), c });
    filas[c]++;
  }
  const alto = 34 + Math.max(1, ...filas) * (H + GY) + 10, ancho = 16 + COLS.length * (W + GX);
  const svg = s("svg", { viewBox: `0 0 ${ancho} ${alto}`, width: ancho, height: alto, role: "img", "aria-label": "Diagrama de componentes" },
    s("defs", {}, s("marker", { id: "flecha", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" },
      s("path", { d: "M0,0 L10,5 L0,10 z", fill: "#8a93a8" }))));
  COLS.forEach((t, i) => svg.append(s("text", { x: 16 + i * (W + GX), y: 18, class: "col" }, t)));
  for (const [a, b, punteada] of aristas) {
    const p = pos.get(a), q = pos.get(b);
    if (!p || !q) continue;
    const x1 = p.x + W, y1 = p.y + H / 2, x2 = q.x, y2 = q.y + H / 2, dx = Math.max(30, (x2 - x1) / 2);
    svg.append(s("path", { d: `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`, fill: "none", stroke: "#8a93a8",
      "stroke-width": 1.3, "stroke-dasharray": punteada ? "5 4" : "none", "marker-end": "url(#flecha)" }));
  }
  for (const [id, etiqueta] of nodos) {
    const p = pos.get(id);
    const texto = etiqueta.length > 22 ? `${etiqueta.slice(0, 21)}…` : etiqueta;
    svg.append(s("g", {}, s("title", {}, etiqueta),
      s("rect", { x: p.x, y: p.y, width: W, height: H, rx: p.c === 0 ? 20 : 8, fill: COLORES[p.c], stroke: "#c3cbe0" }),
      s("text", { x: p.x + W / 2, y: p.y + H / 2 + 4, "text-anchor": "middle" }, texto)));
  }
  return h("div", { class: "diagrama" }, svg);
}

/* ---------- navegación y arranque ---------- */
function ruta() {
  const m = location.hash.match(/^#\/dt\/([0-9a-f]{32})(?:\/(\w+))?/);
  if (m) {
    if (m[1] !== st.id) { st.vista = null; st.tab = "resumen"; }
    st.id = m[1];
    if (m[2] && TABS.some(([k]) => k === m[2])) st.tab = m[2];
    cargar();
  } else {
    st.id = null;
    renderNuevo();
  }
  renderLista();
}

function pedirClave() {
  const d = $("#dlg-clave");
  if (!d.open) { $("#clave").value = sessionStorage.getItem("dt-clave") || ""; d.showModal(); }
}

async function iniciar() {
  const autor = $("#autor");
  autor.value = localStorage.getItem("dt-autor") || "";
  autor.onchange = () => {
    const limpio = autor.value.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^\w.@-]/g, "").slice(0, 80);
    autor.value = limpio;
    if (limpio) localStorage.setItem("dt-autor", limpio); else localStorage.removeItem("dt-autor");
  };
  $("#btn-clave").onclick = pedirClave;
  $("#dlg-clave").onclose = () => {
    if ($("#dlg-clave").returnValue === "ok") { sessionStorage.setItem("dt-clave", $("#clave").value); refrescarLista(); ruta(); }
  };
  $("#btn-nuevo").onclick = () => { location.hash = "#/nuevo"; };
  $("#filtro").oninput = (e) => { st.filtro = e.target.value; renderLista(); };
  window.onhashchange = ruta;
  try {
    const s0 = await api("GET", "/salud");
    $("#sistema").textContent = `${s0.llm} · ${s0.modelos.decision} · RAG ${s0.recuperador}`;
  } catch { $("#sistema").textContent = "Sin conexión"; }
  await refrescarLista();
  ruta();
  setInterval(async () => {
    await refrescarLista();
    if (st.id && st.trabajo && !["completado", "error"].includes(st.trabajo.estado)) cargar();
  }, 2000);
}

iniciar();
