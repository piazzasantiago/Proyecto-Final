import { useEffect, useState, useMemo } from "react";
import { listLotes, deleteLote, iniciarProduccion, vaciarLote } from "../api/lotes";
import { listGalpones } from "../api/galpones";
import { listLotesPendientes } from "../api/compras";
import LoteFormModal from "../components/LoteFormModal";
import useAtajoAlta from "../components/useAtajoAlta";
import { useAuth } from "../context/AuthContext";
import { useDialogo } from "../components/Dialogo";
import { traerTodas } from "../api/paginado";
import AuditoriaBoton from "../components/AuditoriaBoton";
import { EsqueletoTablero } from "../components/Esqueleto";
import AyudaSeccion from "../components/AyudaSeccion";

import CerrarDetalle from "../components/CerrarDetalle";
const ESTADO_TRANSICION = "T";
const ESTADO_PRODUCCION = "P";
const ESTADO_FINALIZADO = "F";

const BADGE = {
  T: "badge-gold",
  P: "badge-green",
  F: "badge-gray",
};

function formatFecha(iso) {
  if (!iso) return "—";
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
}

/** Fecha local en formato AAAA-MM-DD (sin pasar por UTC, que corre el día a la noche). */
function fechaISO(d) {
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

/** Rango por defecto de la fecha de ingreso de los lotes: el último año. */
// Cuántos lotes muestra cada columna del tablero antes del botón «Ver más».
const POR_COLUMNA = 4;

function rangoPorDefecto() {
  const hoy = new Date();
  const desde = new Date(hoy);
  desde.setFullYear(hoy.getFullYear() - 1);
  return { desde: fechaISO(desde), hasta: fechaISO(hoy) };
}

function formatGalpon(lote) {
  const id = lote.galpon?.id_galpon;
  const nombre = lote.galpon?.galpon || "";
  return id ? `G-${String(id).padStart(2, "0")} · ${nombre}` : nombre;
}

/** Calcula qué semana del plan de transición es la "semana actual". */
function semanaActual(lote) {
  if (!lote.plan_transicion?.fecha_inicio) return null;
  const inicio = new Date(lote.plan_transicion.fecha_inicio);
  const hoy = new Date();
  const dias = Math.floor((hoy - inicio) / (1000 * 60 * 60 * 24));
  const semana = Math.floor(dias / 7) + 1;
  return semana >= 1 && semana <= 4 ? semana : null;
}

export default function LotesPage() {
  const { confirmar, avisar } = useDialogo();
  const { esAdministrador } = useAuth();

  const [lotes, setLotes] = useState([]);
  const [galpones, setGalpones] = useState([]);
  // Lotes comprados (compras finalizadas) que esperan ser asignados a un galpón.
  const [lotesPendientes, setLotesPendientes] = useState([]);
  // Para no mostrar «No hay lotes esperando…» antes de que llegue la respuesta.
  const [pendientesCargados, setPendientesCargados] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [galponFilter, setGalponFilter] = useState("");
  // Los lotes se acotan por su fecha de ingreso (por defecto, el último año).
  const [fechaDesde, setFechaDesde] = useState(() => rangoPorDefecto().desde);
  const [fechaHasta, setFechaHasta] = useState(() => rangoPorDefecto().hasta);
  // Galpones activos y sin lote en curso: los únicos que pueden recibir un lote nuevo.
  const [galponesLibres, setGalponesLibres] = useState([]);
  const [modalMode, setModalMode] = useState(null); // null | "create" | "edit"
  // Lotes visibles por columna del tablero (si no figura, se muestran POR_COLUMNA).
  const [mostrar, setMostrar] = useState({});
  // Atajos del panel principal: abrir los lotes con el código de un lote buscado.
  // Atajo desde una alerta del panel: además del código del lote, limpia el
  // rango de fechas, porque un lote que entró hace más de un año queda fuera
  // del rango por defecto y la búsqueda no encontraría nada.
  useAtajoAlta(null, {
    search: setSearch,
    fechaDesde: setFechaDesde,
    fechaHasta: setFechaHasta,
  });

  async function fetchLotes() {
    setLoading(true);
    setError(null);
    try {
      const params = {};
      if (search) params.search = search;
      if (galponFilter) params.id_galpon = galponFilter;
      if (fechaDesde) params.fecha_desde = fechaDesde;
      if (fechaHasta) params.fecha_hasta = fechaHasta;
      // Se traen todos los lotes del rango (la API pagina de a 16) y cada
      // columna del tablero decide cuántos mostrar.
      const lista = await traerTodas(listLotes, params);
      setLotes(lista);
      // Si el lote seleccionado ya no está en la lista (p. ej. por el rango), se elige el primero.
      setSelectedId((actual) =>
        lista.some((l) => l.id_lote === actual) ? actual : lista[0]?.id_lote ?? null
      );
    } catch {
      setError("No se pudo conectar con el servidor. ¿Está corriendo el backend en el puerto 8000?");
    } finally {
      setLoading(false);
    }
  }

  async function fetchGalponesLibres() {
    try {
      setGalponesLibres(await traerTodas(listGalpones, { estado: "A", libre: "true" }));
    } catch {
      setGalponesLibres([]);
    }
  }

  async function fetchLotesPendientes() {
    try {
      const data = await listLotesPendientes();
      setLotesPendientes(data.results ?? data);
    } catch {
      setLotesPendientes([]);
    } finally {
      setPendientesCargados(true);
    }
  }

  useEffect(() => {
    setMostrar({});
    fetchLotes();
    traerTodas(listGalpones, { estado: "A" })
      .then(setGalpones)
      .catch(() => setGalpones([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, galponFilter, fechaDesde, fechaHasta]);

  useEffect(() => {
    fetchLotesPendientes();
    fetchGalponesLibres();
  }, []);

  const selected = useMemo(
    () => lotes.find((l) => l.id_lote === selectedId) || null,
    [lotes, selectedId]
  );

  const porEstado = useMemo(() => ({
    [ESTADO_TRANSICION]: lotes.filter((l) => l.estado === ESTADO_TRANSICION),
    [ESTADO_PRODUCCION]: lotes.filter((l) => l.estado === ESTADO_PRODUCCION),
    [ESTADO_FINALIZADO]: lotes.filter((l) => l.estado === ESTADO_FINALIZADO),
  }), [lotes]);

  async function handleCreate(data) {
    setModalMode(null);
    await fetchLotes();
    await fetchLotesPendientes();
    await fetchGalponesLibres();
  }

  async function handleUpdate(data) {
    setModalMode(null);
    await fetchLotes();
  }

  async function handleDelete() {
    if (!selected) return;
    if (!(await confirmar({ titulo: "Eliminar lote", mensaje: `¿Eliminar el lote "${selected.codigo}"? Esta acción no se puede deshacer.`, confirmarTexto: "Eliminar", peligro: true }))) return;
    await deleteLote(selected.id_lote);
    setSelectedId(null);
    await fetchLotes();
    // Si el lote venía de una compra, vuelve a quedar pendiente de asignar.
    await fetchLotesPendientes();
    await fetchGalponesLibres();
  }

  async function handleIniciarProduccion() {
    if (!selected) return;
    if (!(await confirmar({ titulo: "Iniciar producción", mensaje: `¿Iniciar producción para el lote ${selected.codigo}? El plan de transición quedará finalizado.`, confirmarTexto: "Iniciar producción", peligro: false }))) return;
    try {
      await iniciarProduccion(selected.id_lote);
      await fetchLotes();
    } catch (err) {
      await avisar({ titulo: "No se pudo iniciar la producción", mensaje: err.message });
    }
  }

  async function handleVaciar() {
    if (!selected) return;
    if (!(await confirmar({ titulo: "Vaciado sanitario", mensaje: `¿Confirmar vaciado sanitario para el lote ${selected.codigo}? El lote pasará a estado Finalizado.`, confirmarTexto: "Confirmar vaciado", peligro: true }))) return;
    try {
      await vaciarLote(selected.id_lote);
      await fetchLotes();
      // El galpón vaciado queda libre para recibir otro lote.
      await fetchGalponesLibres();
    } catch (err) {
      await avisar({ titulo: "No se pudo realizar el vaciado", mensaje: err.message });
    }
  }

  /**
   * Las tarjetas de una columna del tablero: las primeras POR_COLUMNA y un
   * botón «Ver más» que suma otras tantas. Si el lote seleccionado quedaría
   * oculto, la columna se estira hasta mostrarlo.
   */
  function renderColumna(key) {
    const todos = porEstado[key];
    const pedidos = mostrar[key] ?? POR_COLUMNA;
    const indiceSeleccionado = todos.findIndex((l) => l.id_lote === selectedId);
    const limite = Math.max(pedidos, indiceSeleccionado + 1);
    const restantes = todos.length - limite;
    return (
      <>
        {todos.slice(0, limite).map(renderLoteCard)}
        {restantes > 0 && (
          <button
            type="button"
            className="kanban-ver-mas"
            onClick={() => setMostrar((m) => ({ ...m, [key]: limite + POR_COLUMNA }))}
          >
            Ver más <span>({restantes})</span>
          </button>
        )}
        {restantes <= 0 && pedidos > POR_COLUMNA && (
          <button
            type="button"
            className="kanban-ver-mas"
            onClick={() => setMostrar((m) => ({ ...m, [key]: POR_COLUMNA }))}
          >
            Ver menos
          </button>
        )}
      </>
    );
  }

  function renderLoteCard(lote) {
    const isSel = lote.id_lote === selectedId;
    return (
      <div
        data-tutorial-fila=""
        key={lote.id_lote}
        className={`lote-card${isSel ? " card-selected" : ""}`}
        onClick={() => setSelectedId(lote.id_lote)}
      >
        <div className="lc-top">
          <div>
            <div className="lc-code">{lote.codigo}</div>
            <div className="lc-galpon">{formatGalpon(lote)}</div>
          </div>
          <span className={`badge ${BADGE[lote.estado]}`}>{lote.estado_display}</span>
        </div>
        <div className="gc-stats">
          <div className="gc-stat"><i className="fa-solid fa-kiwi-bird"></i> {lote.cantidad_actual?.toLocaleString("es-AR")} aves</div>
          <div className="gc-stat"><i className="fa-solid fa-calendar"></i> Ingreso {formatFecha(lote.fecha_ingreso)}</div>
          {lote.estado === ESTADO_FINALIZADO
            ? <div className="gc-stat"><i className="fa-solid fa-shower"></i> Vaciado {formatFecha(lote.fecha_vaciado)}</div>
            : <div className="gc-stat"><i className="fa-solid fa-hourglass-half"></i> {lote.edad_semanas} semanas</div>
          }
        </div>
      </div>
    );
  }

  /**
   * Rango de la etapa de Transición. Las 4 semanas son solo un tope: la etapa
   * termina cuando empieza la producción (a mano o sola al cumplirse el tope),
   * así que mientras dura se muestra "En curso" y no una fecha de fin estimada.
   */
  function subTransicion(lote) {
    const inicio = lote.plan_transicion?.fecha_inicio ?? lote.fecha_ingreso;
    if (lote.estado === ESTADO_TRANSICION) return `${formatFecha(inicio)} – En curso`;
    const fin = lote.fecha_inicio_produccion || lote.fecha_vaciado;
    return fin ? `${formatFecha(inicio)} – ${formatFecha(fin)}` : formatFecha(inicio);
  }

  /** Rango de la etapa de Producción: desde que se inició hasta el vaciado sanitario. */
  function subProduccion(lote) {
    const inicio = lote.fecha_inicio_produccion;
    if (lote.estado === ESTADO_PRODUCCION) {
      return inicio ? `${formatFecha(inicio)} – En curso` : "En curso";
    }
    if (lote.estado === ESTADO_FINALIZADO) {
      return inicio ? `${formatFecha(inicio)} – ${formatFecha(lote.fecha_vaciado)}` : "—";
    }
    return "Pendiente";
  }

  function renderStepper(lote) {
    const estado = lote.estado;

    const steps = [
      { label: "Ingreso", sub: formatFecha(lote.fecha_ingreso), done: true, current: false },
      {
        label: "Transición",
        sub: subTransicion(lote),
        done: estado === ESTADO_PRODUCCION || estado === ESTADO_FINALIZADO,
        current: estado === ESTADO_TRANSICION,
      },
      {
        label: "Producción",
        sub: subProduccion(lote),
        done: estado === ESTADO_FINALIZADO,
        current: estado === ESTADO_PRODUCCION,
      },
      {
        label: "Vaciado sanitario",
        sub: lote.fecha_vaciado ? formatFecha(lote.fecha_vaciado) : "Pendiente",
        done: estado === ESTADO_FINALIZADO,
        current: false,
      },
    ];

    return (
      <div className="stepper">
        {steps.map((s, i) => (
          <div key={i} className={`step${s.done ? " done" : ""}${s.current ? " current" : ""}`}>
            <div className="step-line"></div>
            <div className="step-circle">
              {s.done ? <i className="fa-solid fa-check"></i> : i + 1}
            </div>
            <div className="step-label">{s.label}</div>
            <div className="step-sub">{s.sub}</div>
          </div>
        ))}
      </div>
    );
  }

  function renderPlanTable(lote) {
    const plan = lote.plan_transicion;
    if (!plan) return null;
    const actual = lote.estado === ESTADO_TRANSICION ? semanaActual(lote) : null;
    const semanas = [1, 2, 3, 4];
    return (
      <table className="plan-table">
        <thead>
          <tr>
            <th>Semana</th>
            <th>Agua (L)</th>
            <th>Alimento (kg)</th>
            <th>Luz (hs)</th>
          </tr>
        </thead>
        <tbody>
          {semanas.map((s) => (
            <tr key={s} className={actual === s ? "week-current" : ""}>
              <td>{s}{actual === s ? " ★" : ""}</td>
              <td>{Number(plan[`agua_semana${s}`]).toFixed(2)}</td>
              <td>{Number(plan[`alimento_semana${s}`]).toFixed(2)}</td>
              <td>{Number(plan[`horas_luz_semana${s}`]).toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }

  return (
    <div className="page active" id="page-lotes">
      <div className="page-header">
        <div>
          <div className="page-titulo"><h1>Lotes de gallinas</h1><AyudaSeccion seccion="lotes" /></div>
          <div className="desc">Seguimiento del ciclo de vida productivo de cada lote, desde su ingreso hasta el vaciado sanitario.</div>
        </div>
        {esAdministrador && (
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", justifyContent: "flex-end" }}>
            {lotesPendientes.length > 0 && (
              <div role="alert" className="aviso-lotes aviso-lotes-pendientes">
                <i className="fa-solid fa-triangle-exclamation"></i>
                {lotesPendientes.length === 1
                  ? "Hay 1 lote esperando ser asignado a un galpón"
                  : `Hay ${lotesPendientes.length} lotes esperando ser asignados a un galpón`}
              </div>
            )}
            {pendientesCargados && lotesPendientes.length === 0 && (
              <div
                className="aviso-lotes aviso-lotes-vacio"
                title="Para cargar un lote nuevo, primero registrá y finalizá una compra de lotes en Compras."
              >
                <i className="fa-solid fa-circle-info"></i>
                No hay lotes esperando ser asignados a un galpón
              </div>
            )}
            <button
              className="btn btn-green"
              data-tutorial="sec-nuevo"
              onClick={() => setModalMode("create")}
              disabled={lotesPendientes.length === 0}
              title={
                lotesPendientes.length === 0
                  ? "No hay lotes comprados para asignar. Registrá y finalizá una compra de lotes."
                  : undefined
              }
              style={lotesPendientes.length === 0 ? { opacity: 0.55, cursor: "not-allowed" } : undefined}
            >
              <i className="fa-solid fa-plus"></i><span className="btn-txt">Nuevo lote</span>
            </button>
          </div>
        )}
      </div>

      <div className="toolbar" data-tutorial="sec-filtros">
        <div className="search-box">
          <i className="fa-solid fa-magnifying-glass"></i>
          <input
            type="text"
            placeholder="Buscar por código de lote..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 14 }}
          title="Se muestran los lotes cuya fecha de ingreso (cuando se asignaron a un galpón) cae dentro del rango.">
          <span style={{ color: "var(--gray-500)" }}>Ingreso desde</span>
          <input
            type="date"
            className="filter-date"
            value={fechaDesde}
            max={fechaHasta || undefined}
            onChange={(e) => setFechaDesde(e.target.value)}
          />
        </label>
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 14 }}>
          <span style={{ color: "var(--gray-500)" }}>hasta</span>
          <input
            type="date"
            className="filter-date"
            value={fechaHasta}
            min={fechaDesde || undefined}
            onChange={(e) => setFechaHasta(e.target.value)}
          />
        </label>
        {(fechaDesde !== rangoPorDefecto().desde || fechaHasta !== rangoPorDefecto().hasta) && (
          <button
            type="button"
            className="btn btn-outline"
            onClick={() => {
              const r = rangoPorDefecto();
              setFechaDesde(r.desde);
              setFechaHasta(r.hasta);
            }}
          >
            Último año
          </button>
        )}
        <select
          className="select-filter"
          value={galponFilter}
          onChange={(e) => setGalponFilter(e.target.value)}
        >
          <option value="">Galpón: Todos</option>
          {galpones.map((g) => (
            <option key={g.id_galpon} value={g.id_galpon}>
              G-{String(g.id_galpon).padStart(2, "0")} · {g.galpon}
            </option>
          ))}
        </select>
      </div>

      {error && <div className="banner banner-error">{error}</div>}
      {loading && <EsqueletoTablero texto="Cargando lotes..." />}

      {!loading && !error && (
        <div className="page-body-split">
          {/* ---- Kanban ---- */}
          <div className="kanban-cols" data-tutorial="sec-lista">
            {[
              { key: ESTADO_TRANSICION, label: "Transición" },
              { key: ESTADO_PRODUCCION, label: "Producción" },
              { key: ESTADO_FINALIZADO, label: "Finalizado" },
            ].map(({ key, label }) => (
              <div key={key} className="kanban-col">
                <div className="kanban-col-head">
                  <span>{label}</span>
                  <span className="kanban-count">{porEstado[key].length}</span>
                </div>
                {porEstado[key].length === 0 && (
                  <div className="empty-state" style={{ padding: "20px 10px", fontSize: 13 }}>Sin lotes</div>
                )}
                {renderColumna(key)}
              </div>
            ))}
          </div>

          {/* ---- Panel de detalle ---- */}
          {selected ? (
            <div key={selectedId} className="detail-panel" data-tutorial="sec-detalle">
              <CerrarDetalle />
              <div className="detail-head">
                <div>
                  <h3>{selected.codigo}</h3>
                  <div className="sub">{formatGalpon(selected)}</div>
                </div>
                <span className={`badge ${BADGE[selected.estado]}`}>{selected.estado_display}</span>
                <AuditoriaBoton auditoria={selected.auditoria} conFinalizacion />
              </div>

              <div className="detail-body">
                {/* Stepper de ciclo de vida */}
                {renderStepper(selected)}

                <div className="detail-sec-title" style={{ marginTop: 14 }}>Datos del lote</div>
                {selected.compra && (
                  <div className="detail-row"><span>Compra</span><span>{selected.compra.nro_comprobante} · {selected.compra.proveedor}</span></div>
                )}
                <div className="detail-row"><span>Cantidad inicial</span><span>{selected.cantidad_inicial?.toLocaleString("es-AR")}</span></div>
                <div className="detail-row"><span>Cantidad actual</span><span>{selected.cantidad_actual?.toLocaleString("es-AR")}</span></div>
                <div className="detail-row"><span>Fecha de ingreso</span><span>{formatFecha(selected.fecha_ingreso)}</span></div>
                <div className="detail-row"><span>Fecha de inicio de producción</span><span>{formatFecha(selected.fecha_inicio_produccion)}</span></div>
                <div className="detail-row"><span>Fecha de vaciado</span><span>{formatFecha(selected.fecha_vaciado)}</span></div>
                {selected.observaciones && (
                  <div className="detail-row" style={{ borderBottom: "none", alignItems: "flex-start", flexDirection: "column", gap: 4 }}>
                    <span>Observaciones</span>
                    <span style={{ fontWeight: 500, color: "var(--gray-700)", textAlign: "left" }}>{selected.observaciones}</span>
                  </div>
                )}

                <div className="detail-sec-title">Indicadores</div>
                <div className="detail-row"><span>Edad del lote</span><span>{selected.edad_semanas} semanas</span></div>
                <div className="detail-row"><span>% Postura actual</span><span>—</span></div>

                <div className="detail-sec-title">
                  Plan de transición
                  {selected.plan_transicion && (
                    <span style={{ fontWeight: 400, textTransform: "none", fontSize: 12, marginLeft: 6 }}>
                      ({subTransicion(selected)})
                    </span>
                  )}
                </div>
                {renderPlanTable(selected)}
              </div>

              {esAdministrador && (
                <div className="detail-actions" style={{ flexWrap: "wrap" }} data-tutorial="sec-acciones">
                  <button className="btn btn-outline" onClick={() => setModalMode("edit")}>
                    <i className="fa-solid fa-pen"></i> Editar
                  </button>
                  {selected.estado === ESTADO_TRANSICION && (
                    <button className="btn btn-outline btn-success-ghost" onClick={handleIniciarProduccion}>
                      <i className="fa-solid fa-play"></i> Iniciar producción
                    </button>
                  )}
                  {selected.estado !== ESTADO_FINALIZADO && (
                    <button className="btn btn-outline btn-warning-ghost" onClick={handleVaciar}>
                      <i className="fa-solid fa-shower"></i> Vaciado sanitario
                    </button>
                  )}
                  <button className="btn btn-outline btn-danger-ghost" onClick={handleDelete}>
                    <i className="fa-solid fa-trash"></i> Eliminar
                  </button>
                </div>
              )}
            </div>
          ) : (
            !loading && lotes.length === 0 && (
              <div className="detail-panel" style={{ padding: 24 }}>
                <div className="empty-state">
                  {esAdministrador
                    ? "No hay lotes registrados todavía. Comprá un lote en Compras y asignalo a un galpón con \"Nuevo lote\"."
                    : "No hay lotes disponibles para tu usuario."}
                </div>
              </div>
            )
          )}
        </div>
      )}

      {modalMode === "create" && (
        <LoteFormModal
          galpones={galponesLibres}
          lotesPendientes={lotesPendientes}
          onClose={() => setModalMode(null)}
          onSubmit={handleCreate}
          onCreated={(id) => setSelectedId(id)}
        />
      )}
      {modalMode === "edit" && selected && (
        <LoteFormModal
          galpones={galpones}
          initialData={selected}
          onClose={() => setModalMode(null)}
          onSubmit={handleUpdate}
        />
      )}
    </div>
  );
}
