/**
 * Ícono de los productos: un huevo genérico, del color de la cáscara. Se usa
 * igual para todos los productos (el catálogo admite cualquier producto, así
 * que el dibujo no cambia según el tipo o el tamaño). Los colores salen de
 * --huevo-cascara y --huevo-borde en index.css; el tamaño lo da quien lo usa.
 */
export default function IconoHuevo({ className = "" }) {
  return (
    <svg className={`icono-huevo ${className}`.trim()} viewBox="0 0 14 18" aria-hidden="true" focusable="false">
      <path d="M7 .8C3.6.8.9 6.3.9 10.6c0 3.8 2.7 6.6 6.1 6.6s6.1-2.8 6.1-6.6C13.1 6.3 10.4.8 7 .8z" />
    </svg>
  );
}
