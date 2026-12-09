/**
 * Los formularios no se cierran con un clic en el fondo oscuro: un clic que se
 * escapa haría perder todo lo cargado. En su lugar, la ventana da un pequeño
 * «rebote» para indicar que sigue abierta (se cierra con la cruz, Cancelar o
 * al guardar). Se usa como onClick del .modal-overlay de cada formulario.
 */
export function avisarClicFuera(evento) {
  if (evento.target !== evento.currentTarget) return; // clic dentro de la ventana
  const ventana = evento.currentTarget.querySelector(".modal-card");
  if (!ventana?.animate) return;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  ventana.animate(
    [{ transform: "scale(1)" }, { transform: "scale(1.012)" }, { transform: "scale(1)" }],
    { duration: 220, easing: "ease-out" }
  );
}
