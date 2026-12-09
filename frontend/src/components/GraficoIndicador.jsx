import { useLayoutEffect, useRef, useState } from "react";

// Gráfica de línea simple en SVG (sin librerías): la serie real y, opcionalmente,
// una línea constante con el valor objetivo que carga el usuario.
//
// Se dibuja al ancho real del contenedor (no se estira una imagen fija), así que
// los textos quedan siempre del mismo tamaño. El eje vertical se ajusta al rango
// de los datos para que se vean las variaciones, y al pasar el mouse (o tocar)
// se muestra el valor del día.

const ANGOSTO = 500; // por debajo de este ancho (celular) el gráfico es más bajo y con menos marcas

const nf = new Intl.NumberFormat("es-AR", { maximumFractionDigits: 2 });

function etiquetaFecha(iso) {
  const [, m, d] = iso.split("-");
  return `${d}/${m}`;
}

/** Marcas "redondas" del eje vertical que cubren [min, max]. */
function escala(min, max) {
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const margen = (max - min) * 0.12;
  const bajo = min - margen;
  const alto = max + margen;
  const bruto = (alto - bajo) / 4;
  const potencia = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 2.5, 5, 10].map((f) => f * potencia).find((p) => p >= bruto);
  let desde = Math.floor(bajo / paso) * paso;
  if (desde < 0 && min >= 0) desde = 0; // un indicador que no puede ser negativo no muestra el eje por debajo de 0
  const hasta = Math.ceil(alto / paso) * paso;
  const marcas = [];
  for (let v = desde; v <= hasta + paso / 2; v += paso) marcas.push(Number(v.toFixed(6)));
  return { desde, hasta, marcas };
}

export default function GraficoIndicador(props) {
  const caja = useRef(null);
  const [ancho, setAncho] = useState(760);

  useLayoutEffect(() => {
    const el = caja.current;
    if (!el) return undefined;
    const medir = () => setAncho(Math.max(240, Math.round(el.clientWidth)));
    medir();
    const observador = new ResizeObserver(medir);
    observador.observe(el);
    return () => observador.disconnect();
  }, []);

  return (
    <div ref={caja} className="grafico-indicador">
      <Grafico {...props} W={ancho} />
    </div>
  );
}

function Grafico({ serie, objetivo, unidad, W }) {
  const [activo, setActivo] = useState(null);
  const angosto = W < ANGOSTO;
  const H = angosto ? 220 : 280;
  const M = { izq: angosto ? 38 : 46, der: 12, arriba: 14, abajo: 30 };
  const valores = serie.map((p) => p.valor).filter((v) => v !== null);
  const hayObjetivo = objetivo !== null && objetivo !== undefined && !Number.isNaN(objetivo);

  if (valores.length === 0) {
    return (
      <div className="empty-state" style={{ padding: 32 }}>
        No hay datos del indicador en el período elegido.
      </div>
    );
  }

  const conObjetivo = hayObjetivo ? [...valores, objetivo] : valores;
  const { desde, hasta, marcas } = escala(Math.min(...conObjetivo), Math.max(...conObjetivo));

  const ancho = W - M.izq - M.der;
  const alto = H - M.arriba - M.abajo;
  const x = (i) => M.izq + (serie.length <= 1 ? ancho / 2 : (i / (serie.length - 1)) * ancho);
  const y = (v) => M.arriba + alto - ((v - desde) / (hasta - desde)) * alto;

  // La línea se corta en los días sin dato (por ejemplo, sin recolección).
  let trazo = "";
  let abierto = false;
  serie.forEach((p, i) => {
    if (p.valor === null) {
      abierto = false;
      return;
    }
    trazo += `${abierto ? "L" : "M"}${x(i).toFixed(1)},${y(p.valor).toFixed(1)} `;
    abierto = true;
  });

  // Fechas del eje horizontal: más o menos una cada 90 px.
  const cuantas = Math.max(2, Math.floor(ancho / 90));
  const paso = Math.max(1, Math.ceil(serie.length / cuantas));
  const ultimo = serie.reduce((u, p, i) => (p.valor === null ? u : i), -1);
  const sufijo = unidad === "%" ? " %" : unidad ? ` ${unidad}` : "";

  // El punto más cercano al mouse (o al dedo).
  const elegir = (evento) => {
    const svg = evento.currentTarget.ownerSVGElement ?? evento.currentTarget;
    const caja = svg.getBoundingClientRect();
    const px = ((evento.clientX - caja.left) / caja.width) * W;
    let mejor = null;
    serie.forEach((p, i) => {
      if (p.valor === null) return;
      if (mejor === null || Math.abs(x(i) - px) < Math.abs(x(mejor) - px)) mejor = i;
    });
    setActivo(mejor);
  };

  const punto = activo !== null ? serie[activo] : null;
  const anchoGlobo = 112;
  const globoX = punto ? Math.min(Math.max(x(activo) - anchoGlobo / 2, M.izq), W - M.der - anchoGlobo) : 0;

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      width={W}
      height={H}
      role="img"
      aria-label="Gráfica del indicador a lo largo del período"
      className="grafico-svg"
    >
      {marcas.map((v) => (
        <g key={v}>
          <line x1={M.izq} x2={W - M.der} y1={y(v)} y2={y(v)} className="grafico-grilla" />
          {/* Si el objetivo cae muy cerca de esta marca, se muestra solo el objetivo. */}
          {!(hayObjetivo && Math.abs(y(v) - y(objetivo)) < 12) && (
            <text x={M.izq - 10} y={y(v) + 4} textAnchor="end" className="grafico-eje">
              {nf.format(v)}
            </text>
          )}
        </g>
      ))}

      {serie.map((p, i) =>
        (i % paso === 0 && serie.length - 1 - i >= paso * 0.75) || i === serie.length - 1 ? (
          <text
            key={p.fecha}
            x={x(i)}
            y={H - 8}
            textAnchor={i === 0 ? "start" : i === serie.length - 1 ? "end" : "middle"}
            className="grafico-eje"
          >
            {etiquetaFecha(p.fecha)}
          </text>
        ) : null
      )}

      {hayObjetivo && (
        <g>
          <line x1={M.izq} x2={W - M.der} y1={y(objetivo)} y2={y(objetivo)} className="grafico-objetivo" />
          {/* El valor del objetivo va en el eje, en dorado, para no taparse con la línea. */}
          <text x={M.izq - 10} y={y(objetivo) + 4} textAnchor="end" className="grafico-objetivo-texto">
            {nf.format(objetivo)}
          </text>
        </g>
      )}

      <path d={trazo} className="grafico-linea" />

      {/* Último valor, para que se lea dónde terminó el período sin tener que buscarlo. */}
      {ultimo >= 0 && activo === null && (
        <circle cx={x(ultimo)} cy={y(serie[ultimo].valor)} r="4" className="grafico-punto" />
      )}

      {punto && (
        <g pointerEvents="none">
          <line x1={x(activo)} x2={x(activo)} y1={M.arriba} y2={M.arriba + alto} className="grafico-guia" />
          <circle cx={x(activo)} cy={y(punto.valor)} r="4.5" className="grafico-punto" />
          <g transform={`translate(${globoX}, ${M.arriba})`}>
            <rect width={anchoGlobo} height="42" rx="8" className="grafico-globo" />
            <text x="12" y="17" className="grafico-globo-fecha">{etiquetaFecha(punto.fecha)}</text>
            <text x="12" y="34" className="grafico-globo-valor">{nf.format(punto.valor)}{sufijo}</text>
          </g>
        </g>
      )}

      {/* Zona invisible que recibe el mouse o el dedo. */}
      <rect
        x={M.izq}
        y={M.arriba}
        width={ancho}
        height={alto}
        fill="transparent"
        onPointerMove={elegir}
        onPointerDown={elegir}
        onPointerLeave={() => setActivo(null)}
      />
    </svg>
  );
}
