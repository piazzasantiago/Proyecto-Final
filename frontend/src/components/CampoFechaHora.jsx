import { useEffect, useRef, useState } from "react";

/**
 * Fecha y hora en dos campos, en lugar de un único <input type="datetime-local">.
 *
 * Con el campo único, el calendario del navegador queda abierto después de
 * elegir el día o "Hoy" (espera la hora) y había que hacer clic afuera para
 * cerrarlo. Separados:
 *   - Fecha: el navegador cierra el calendario al elegir un día o "Hoy".
 *   - Hora: se cierra al elegir los minutos (o a. m. / p. m.); elegir solo la
 *     hora lo deja abierto para completar los minutos.
 *
 * Por fuera funciona igual que el campo anterior: recibe y devuelve el valor
 * como "AAAA-MM-DDTHH:mm" (vacío mientras falte la fecha o la hora), con los
 * mismos name, onChange, onInvalid, max y required.
 */
export default function CampoFechaHora({ name, value, onChange, onInvalid, max, required }) {
  const [fecha, setFecha] = useState(() => (value || "").slice(0, 10));
  const [hora, setHora] = useState(() => (value || "").slice(11, 16));
  const refFecha = useRef(null);
  const refHora = useRef(null);
  const ultimaTecla = useRef(0);

  // Si el formulario cambia el valor desde afuera (por ejemplo, al editar otro registro).
  useEffect(() => {
    const combinado = fecha && hora ? `${fecha}T${hora}` : "";
    if ((value || "") !== combinado) {
      setFecha((value || "").slice(0, 10));
      setHora((value || "").slice(11, 16));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  // El formulario recibe un evento con la forma del de siempre (name, value y
  // setCustomValidity), así no hace falta cambiar su handleChange.
  function avisar(nuevaFecha, nuevaHora) {
    const valor = nuevaFecha && nuevaHora ? `${nuevaFecha}T${nuevaHora}` : "";
    onChange({
      target: {
        name,
        value: valor,
        setCustomValidity: (mensaje) => {
          refFecha.current?.setCustomValidity(mensaje);
          refHora.current?.setCustomValidity(mensaje);
        },
      },
    });
  }

  function cambiarFecha(e) {
    setFecha(e.target.value);
    avisar(e.target.value, hora);
  }

  function cambiarHora(e) {
    const anterior = hora;
    const nueva = e.target.value;
    setHora(nueva);
    avisar(fecha, nueva);
    // Si el cambio vino del teclado, no se cierra nada: se está escribiendo.
    if (Date.now() - ultimaTecla.current < 150) return;
    const [hAnt, mAnt] = (anterior || ":").split(":");
    const [hNue, mNue] = (nueva || ":").split(":");
    // Si la hora estaba vacía, el primer clic completa hora y minutos de una vez:
    // el selector queda abierto para que se puedan elegir los minutos.
    if (!anterior) return;
    const cambioMinutos = mAnt !== mNue;
    const cambioAmPm = hAnt && hNue && Math.abs(Number(hNue) - Number(hAnt)) === 12;
    if (nueva && (cambioMinutos || cambioAmPm)) e.target.blur(); // cierra el selector
  }

  // Tope: la fecha no puede pasar de hoy y, si es hoy, la hora no puede ser futura.
  const maxFecha = max ? max.slice(0, 10) : undefined;
  const maxHora = max && fecha === maxFecha ? max.slice(11, 16) : undefined;

  return (
    <div className="campo-fecha-hora">
      <input
        ref={refFecha}
        name={`${name}-fecha`}
        type="date"
        aria-label="Fecha"
        value={fecha}
        onChange={cambiarFecha}
        onInvalid={onInvalid}
        max={maxFecha}
        required={required}
      />
      <input
        ref={refHora}
        name={`${name}-hora`}
        type="time"
        aria-label="Hora"
        value={hora}
        onChange={cambiarHora}
        onKeyDown={() => { ultimaTecla.current = Date.now(); }}
        onInvalid={onInvalid}
        max={maxHora}
        required={required}
      />
    </div>
  );
}
