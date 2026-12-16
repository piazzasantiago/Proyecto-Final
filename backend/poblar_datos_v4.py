"""
Carga TRES AÑOS de datos en la base de AviGest (versión para la defensa).

Es igual a poblar_datos_v3.py, con dos diferencias:

  * Los galpones se numeran con dos dígitos ("Galpón 01" ... "Galpón 14"),
    para que en las listas y los menús desplegables, que ordenan por nombre,
    aparezcan en orden (01, 02, ..., 09, 10, 11) y no como 1, 10, 11, 2...
  * Los productos son solo los huevos Nº1, Nº2 y Nº3, que son los que
    contempla el informe (el sistema admite cualquier producto).

Igual que el v3, es el hermano mayor de poblar_datos_v2.py. Usa la misma idea (simular la
granja día por día y recién después escribir todo en una transacción), pero
con un historial mucho más largo y con la granja cambiando en el tiempo, como
pasaría en la realidad:

  * Varios ciclos de lotes por galpón (ingreso → transición → producción →
    vaciado sanitario → galpón vacío unas semanas → lote nuevo).
  * Personal que entra y se va: operarios que se dieron de baja hace tiempo
    pero que figuran en los registros viejos, y operarios que entraron hace
    pocos meses y solo aparecen en los registros recientes.
  * Proveedores que se reemplazan (por ejemplo, el maíz se compraba a un molino
    que hoy está inactivo) y materias primas que dejaron de usarse o que se
    sumaron a la ración más tarde.
  * Precios que suben mes a mes (inflación), así los informes de compras tienen
    sentido a lo largo de los tres años.
  * Más mortandad en verano y alertas históricas ya resueltas que salen de los
    propios datos simulados (no se inventan): si un lote tuvo un día con la
    postura por debajo del 70 %, la alerta resuelta está en esa fecha.
  * La auditoría de cada registro completa: quién y cuándo lo creó, lo editó y
    lo finalizó, con las fechas reales de cada registro (no la fecha en que se
    corrió el script).

Uso (desde la carpeta backend, con el entorno virtual activo):

    py poblar_datos_v4.py                  # carga los datos (si la base está vacía)
    py poblar_datos_v4.py --limpiar        # borra los datos de negocio y los vuelve a cargar
    py poblar_datos_v4.py --limpiar --si   # igual, sin pedir confirmación
    py poblar_datos_v4.py --dias 730       # historial más corto (por defecto 1095 días = 3 años)
    py poblar_datos_v4.py --semilla 7      # otra variante de los mismos datos

Qué genera (todo relativo a la fecha de hoy, así que siempre queda "reciente"):

  * 24 usuarios: 3 administradores (1 dado de baja), 4 de consulta,
    15 operarios activos y 2 operarios dados de baja.
  * 14 galpones (2 inactivos y 1 activo pero vacío) con sus operarios.
  * 3 productos (huevos Nº1, Nº2 y Nº3) y 27 materias primas (1 inactiva).
  * 22 proveedores (2 inactivos, con compras en el historial).
  * Alrededor de 40 lotes a lo largo de los tres años, cada uno con su compra y
    su plan de transición, más compras de lotes todavía sin asignar.
  * Tres años de recolecciones diarias, entradas a galpones, descartes de galpón
    y de stock, salidas de huevos y compras periódicas a cada proveedor.
  * Las cuatro alertas activas en el panel (postura baja, mortandad alta,
    transición por vencer y sin recolecciones) y el historial de alertas
    resueltas de los tres años.
  * Registros PENDIENTES recientes en todas las secciones y varias materias
    primas por debajo del stock mínimo.

Las cantidades se calculan simulando el stock día por día, así que el stock de
productos y de materias primas nunca queda negativo y se respetan las reglas
del sistema (un solo lote activo por galpón, lotes que salen de una compra
finalizada, solo los registros finalizados mueven el stock).

Los usuarios que ya existen no se borran ni se modifican (ni con --limpiar).
La única excepción: a los usuarios de prueba (email @avigest.test) se les
ajustan las fechas de alta y de baja de la auditoría al historial nuevo, para
que no figuren cargando registros de antes de existir o después de su baja.
"""

import argparse
import datetime as dt
import os
import random
import sys
from collections import defaultdict
from decimal import Decimal

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from alertas.generacion import generar_alertas  # noqa: E402
from alertas.models import Alerta, TipoAlerta  # noqa: E402
from compras.models import Compra, LineaCompra  # noqa: E402
from descartes.models import Descarte, LineaDescarte  # noqa: E402
from entradas.models import Entrada, LineaEntrada  # noqa: E402
from galpones.models import Galpon, UsuarioDelGalpon  # noqa: E402
from lotes.models import Lote, PlanTransicion  # noqa: E402
from materias_primas.models import MateriaPrima  # noqa: E402
from productos.models import Producto  # noqa: E402
from proveedores.models import Proveedor  # noqa: E402
from recolecciones.models import LineaRecoleccion, Recoleccion  # noqa: E402
from salidas.models import LineaSalida, Salida  # noqa: E402
from usuarios.models import Usuario  # noqa: E402

PASSWORD = "AviGest2026!"
DIAS_TRANSICION = 28
DIAS_POR_DEFECTO = 1095

# Inflación mensual con la que se "desinflan" los precios de hoy hacia atrás.
INFLACION_MENSUAL = 0.025

# Umbrales de las alertas (los mismos que alertas/reglas.py).
POSTURA_MINIMA = 70.0
MORTANDAD_SEMANAL_MAXIMA = 1.0
DIAS_SIN_RECOLECCION = 3
DIAS_AVISO_TRANSICION = 3

HOY = timezone.localdate()
AHORA = timezone.localtime()

A = Usuario.ROL_ADMINISTRADOR
C = Usuario.ROL_CONSULTA
O = Usuario.ROL_OPERARIO


def dia(n):
    """Fecha de hace n días."""
    return HOY - dt.timedelta(days=n)


def momento(fecha, hora, minuto=0):
    """
    Fecha y hora (con zona horaria) de un día. Si cae en el futuro (por ejemplo,
    un registro de hoy a una hora que todavía no llegó) se lo adelanta a un rato
    antes de ahora.
    """
    naive = dt.datetime.combine(fecha, dt.time(hora, minuto))
    valor = timezone.make_aware(naive)
    return min(valor, AHORA - dt.timedelta(minutes=20))


def despues(valor, minutos):
    """Un momento `minutos` después de `valor`, sin pasarse de ahora."""
    return min(valor + dt.timedelta(minutes=minutos), AHORA - dt.timedelta(minutes=5))


def dec(valor, lugares=2):
    return Decimal(str(round(valor, lugares))).quantize(Decimal(10) ** -lugares)


def redondear_arriba(valor, paso):
    """El múltiplo de `paso` inmediatamente superior (así se compra por bolsa)."""
    if paso <= 0:
        return valor
    return int(-(-valor // paso) * paso)


def factor_precio(fecha):
    """Cuánto valía hace tiempo lo que hoy vale 1 (inflación compuesta mensual)."""
    meses = (HOY - fecha).days / 30.4
    return (1 + INFLACION_MENSUAL) ** (-meses)


def vigente(desde, hasta, d):
    """True si la fecha d cae en [hace `desde` días, hace `hasta` días)."""
    return (desde is None or d >= dia(desde)) and (hasta is None or d < dia(hasta))


# ---------------------------------------------------------------------------
# Datos base
# ---------------------------------------------------------------------------

# usuario, nombre, apellido, dni, rol, estado, alta (hace cuántos días; None =
# desde antes del historial), baja (hace cuántos días; None = sigue activo)
USUARIOS = [
    ("admin.granja", "Hernán", "Villagra", "90000020", A, "A", None, None),
    ("admin.demo", "Mariana", "Rojas", "90000001", A, "A", 820, None),
    ("admin.anterior", "Raúl", "Toledo", "90000021", A, "I", None, 790),
    ("consulta.demo", "Lucía", "Benítez", "90000002", C, "A", None, None),
    ("consulta.tutor", "Enzo", "Carrizo", "90000011", C, "A", 200, None),
    ("consulta.contable", "Graciela", "Paz", "90000022", C, "A", None, None),
    ("consulta.veterinario", "Martín", "Ávila", "90000023", C, "A", 540, None),
    ("operario1", "Juan", "Pérez", "90000003", O, "A", None, None),
    ("operario2", "Marta", "Gómez", "90000004", O, "A", None, None),
    ("operario3", "Diego", "Ledesma", "90000005", O, "A", None, None),
    ("operario4", "Sofía", "Juárez", "90000006", O, "A", None, None),
    ("operario5", "Ramiro", "Sosa", "90000007", O, "A", None, None),
    ("operario6", "Carla", "Medina", "90000008", O, "A", None, None),
    ("operario7", "Nicolás", "Herrera", "90000009", O, "A", None, None),
    ("operario8", "Valeria", "Ruiz", "90000024", O, "A", None, None),
    ("operario9", "Federico", "Luna", "90000025", O, "A", None, None),
    ("operario10", "Agustina", "Romero", "90000026", O, "A", 620, None),
    ("operario11", "Matías", "Correa", "90000027", O, "A", 390, None),
    ("operario12", "Daniela", "Ibáñez", "90000028", O, "A", 300, None),
    ("operario13", "Gonzalo", "Aráoz", "90000029", O, "A", 210, None),
    ("operario14", "Florencia", "Moreno", "90000030", O, "A", 150, None),
    ("operario15", "Tomás", "Gutiérrez", "90000031", O, "A", 75, None),
    ("operario.baja", "Pablo", "Quiroga", "90000010", O, "I", None, 400),
    ("operario.baja2", "Silvia", "Robles", "90000032", O, "I", None, 560),
]

# clave, nombre, latitud, longitud, superficie, capacidad, estado, descripción,
# operarios actuales, operarios anteriores [(usuario, hasta hace cuántos días)],
# construido hace (None = desde antes del historial), inactivo desde hace
GALPONES = [
    ("G1", "Galpón 01", "-26.808120", "-65.217340", "620.000000", 4000, "A",
     "Galpón de postura con comederos automáticos.",
     ["operario1", "operario4"], [], None, None),
    ("G2", "Galpón 02", "-26.808410", "-65.216910", "780.000000", 5000, "A",
     "Galpón de postura, el más grande de la granja.",
     ["operario1", "operario2"], [], None, None),
    ("G3", "Galpón 03", "-26.808730", "-65.216480", "700.000000", 4500, "A",
     "Galpón de postura con ventilación cruzada.",
     ["operario2", "operario8"], [], None, None),
    ("G4", "Galpón 04", "-26.809010", "-65.216050", "450.000000", 3200, "A",
     "Galpón de recría y transición, con calefacción a gas.",
     ["operario3", "operario12"], [("operario.baja", 400)], None, None),
    ("G5", "Galpón 05", "-26.809290", "-65.215630", "600.000000", 4000, "A",
     "Galpón de postura, el más alejado del acceso.",
     ["operario3", "operario5"], [("operario.baja", 400)], None, None),
    ("G6", "Galpón 06", "-26.809580", "-65.215200", "660.000000", 4200, "A",
     "Galpón de postura reformado el año pasado.",
     ["operario4", "operario9"], [], None, None),
    ("G7", "Galpón 07", "-26.809860", "-65.214770", "500.000000", 3500, "A",
     "Galpón de recría, con piso de cemento alisado.",
     ["operario5", "operario6"], [], None, None),
    ("G8", "Galpón 08", "-26.810140", "-65.214340", "720.000000", 4600, "A",
     "Galpón de postura con nidales metálicos.",
     ["operario6", "operario10"], [("operario.baja2", 560)], None, None),
    ("G9", "Galpón 09", "-26.810420", "-65.213910", "540.000000", 3600, "A",
     "Galpón de postura con cortinas automáticas.",
     ["operario7", "operario11"], [], None, None),
    ("G10", "Galpón 10", "-26.810700", "-65.213480", "480.000000", 3000, "A",
     "Galpón vacío, desinfectado y listo para recibir un lote.",
     ["operario7", "operario13"], [], None, None),
    ("G11", "Galpón 11", "-26.810980", "-65.213050", "380.000000", 2500, "I",
     "Galpón antiguo fuera de servicio por refacciones.",
     [], [("operario.baja2", 560)], None, 600),
    ("G12", "Galpón 12", "-26.811260", "-65.212620", "300.000000", 2000, "I",
     "Depósito reconvertido; sin habilitación para aves.",
     [], [], None, 900),
    ("G13", "Galpón 13", "-26.811540", "-65.212190", "640.000000", 4200, "A",
     "Galpón de postura con bebederos de niple.",
     ["operario9", "operario14"], [("operario.baja", 400)], None, None),
    ("G14", "Galpón 14", "-26.811820", "-65.211760", "760.000000", 4800, "A",
     "Galpón nuevo, construido hace dos años.",
     ["operario8", "operario15"], [("operario.baja2", 560)], 700, None),
]

# Lote actual de cada galpón activo. `ingreso` es "hace cuántos días";
# `postura` es la postura de referencia en el pico (None = al azar).
# `pausa`: días del final sin recolecciones; `brote`: (días, bajas totales).
ACTUALES = {
    "G1": dict(ingreso=54, postura=0.93, obs="Pollitas de recría propia. Empezaron a poner hace poco."),
    "G2": dict(ingreso=104, postura=0.92, obs="Lote nuevo del galpón más grande."),
    "G3": dict(ingreso=352, postura=0.76,
               obs="Lote veterano de bajo rendimiento: la postura ya no levanta "
                   "y se está evaluando el vaciado."),
    "G4": dict(ingreso=190, postura=0.91, obs="Lote en producción, alojado en el galpón de recría."),
    "G5": dict(ingreso=306, postura=0.90, pausa=8,
               obs="El operario a cargo estuvo de licencia y quedaron recolecciones sin cargar; "
                   "hoy volvió y cargó la del día, que falta finalizar."),
    "G6": dict(ingreso=248, postura=0.92, obs="Lote en plena producción."),
    "G7": dict(ingreso=26, postura=0.0, obs="En las últimas semanas del plan de transición."),
    "G8": dict(ingreso=124, postura=0.93, brote=(5, 70),
               obs="Brote respiratorio esta semana; se está tratando con el veterinario."),
    "G9": dict(ingreso=12, postura=0.0, obs="Recién ingresado. En plan de transición."),
    "G13": dict(ingreso=420, postura=0.89, obs="Lote en su último tramo de producción."),
    "G14": dict(ingreso=160, postura=0.92, obs="Segundo lote del galpón nuevo."),
}
# Galpones sin lote hoy: hace cuántos días se vació el último.
ULTIMO_VACIADO = {"G10": 30, "G11": 610}

# Proveedores de pollitas, con el día (hace cuántos) desde el que se les compra.
PROVEEDORES_LOTES = [("P2", None), ("P6", None), ("P14", 640)]
PRECIO_POLLITA_HOY = 9800

# Lotes ya comprados y todavía sin asignar a un galpón: (aves, proveedor, días atrás, estado)
LOTES_COMPRADOS = [
    (3000, "P2", 4, Compra.ESTADO_FINALIZADA),
    (2600, "P14", 9, Compra.ESTADO_FINALIZADA),
    (2000, "P6", 1, Compra.ESTADO_PENDIENTE),
]

OBS_LOTES_CERRADOS = [
    "Ciclo cerrado sin novedades.",
    "Ciclo cerrado. El galpón se desinfectó antes del lote nuevo.",
    "Ciclo cerrado. Buen cierre de postura.",
    "Ciclo cerrado antes de lo previsto por caída de postura.",
    "Ciclo cerrado. Vaciado sanitario completo.",
    "Lote de buen rendimiento.",
]

# clave, nombre, descripción, estado, stock_inicial, proporción de la recolección
PRODUCTOS = [
    ("N1", "Huevo Nº1", "Huevo grande, 60 g o más.", "A", 900, 0.49),
    ("N2", "Huevo Nº2", "Huevo mediano, entre 50 y 60 g.", "A", 700, 0.36),
    ("N3", "Huevo Nº3", "Huevo chico, menos de 50 g.", "A", 400, 0.15),
]

# clave, nombre, descripción, unidad, estado, precio de hoy, paso de compra,
# en uso desde hace (None = desde antes), en uso hasta hace (None = sigue)
MATERIAS_PRIMAS = [
    ("BAL", "Balanceado postura", "Alimento balanceado para gallinas en producción.", "kg", "A", 540, 50, None, None),
    ("REC", "Balanceado recría", "Alimento para pollitas en transición.", "kg", "A", 590, 50, None, None),
    ("INI", "Balanceado iniciador", "Alimento de las primeras semanas de vida.", "kg", "A", 640, 50, None, None),
    ("MAI", "Maíz molido", "Maíz molido para complementar la ración.", "kg", "A", 320, 50, None, None),
    ("SOJ", "Soja peleteada", "Fuente de proteína de la ración.", "kg", "A", 690, 25, None, None),
    ("AFR", "Afrechillo de trigo", "Aporta fibra a la ración.", "kg", "A", 280, 50, None, None),
    ("CON", "Calcio (conchilla)", "Aporte de calcio para la calidad de la cáscara.", "kg", "A", 190, 25, None, None),
    ("FOS", "Fosfato bicálcico", "Mineral para el desarrollo óseo.", "kg", "A", 850, 25, None, None),
    ("SAL", "Sal gruesa", "Complemento mineral de la ración.", "kg", "A", 120, 25, None, None),
    ("CAL", "Cal viva", "Para desinfección de pisos y fosas.", "kg", "A", 160, 25, None, None),
    ("CAS", "Cáscara de arroz", "Cama para los galpones.", "kg", "A", 85, 100, None, None),
    ("VIR", "Viruta de madera", "Cama alternativa para la recría.", "kg", "A", 110, 100, None, None),
    ("VIT", "Vitaminas y minerales", "Premezcla vitamínica para el alimento.", "kg", "A", 4200, 1, None, None),
    ("MET", "Metionina", "Aminoácido que se suma a la ración de postura.", "kg", "A", 5200, 25, 680, None),
    ("ADS", "Adsorbente de micotoxinas", "Aditivo que protege a las aves de las toxinas del grano.", "kg", "A", 3100, 25, 680, None),
    ("DES", "Desinfectante (Virkon)", "Desinfectante de uso general.", "kg", "A", 18500, 1, None, None),
    ("DET", "Detergente alcalino", "Limpieza de comederos y bebederos.", "l", "A", 7600, 5, None, None),
    ("VAC", "Vacuna Newcastle", "Vacuna contra la enfermedad de Newcastle.", "dosis", "A", 95, 500, None, None),
    ("VBR", "Vacuna Bronquitis", "Vacuna contra la bronquitis infecciosa.", "dosis", "A", 110, 500, None, None),
    ("VGU", "Vacuna Gumboro", "Vacuna contra la enfermedad de Gumboro.", "dosis", "A", 125, 500, None, None),
    ("ANT", "Antiparasitario", "Tratamiento antiparasitario del plantel.", "dosis", "A", 140, 250, None, None),
    ("ROD", "Cebo rodenticida", "Control de roedores en galpones y depósito.", "kg", "A", 9800, 1, None, None),
    ("INS", "Insecticida para moscas", "Control de moscas en los meses de calor.", "l", "A", 14500, 1, None, None),
    ("GAS", "Gas envasado (10 kg)", "Garrafas para la calefacción de la recría.", "unid.", "A", 28000, 1, None, None),
    ("MAP", "Maples de cartón (30 huevos)", "Maples para el armado de cajones.", "unid.", "A", 180, 500, None, None),
    ("CAJ", "Cajones de cartón", "Cajones para la venta por mayor.", "unid.", "A", 950, 100, None, None),
    ("HAR", "Harina de pescado", "Se dejó de usar en la ración.", "kg", "I", 980, 25, None, 520),
]

# Qué proveedor abastece cada materia prima y desde/hasta cuándo (hace cuántos días).
SUMINISTRO = {
    "BAL": [("P1", None, None)],
    "REC": [("P1", None, None)],
    "INI": [("P1", None, None)],
    "MAI": [("P7", None, 560), ("P16", 560, None)],
    "SOJ": [("P8", None, None)],
    "AFR": [("P8", None, None)],
    "CON": [("P3", None, None)],
    "FOS": [("P3", None, None)],
    "SAL": [("P12", None, 700), ("P3", 700, None)],
    "CAL": [("P12", None, 700), ("P3", 700, None)],
    "CAS": [("P9", None, None)],
    "VIR": [("P18", None, None)],
    "VIT": [("P3", None, 680), ("P13", 680, None)],
    "MET": [("P13", 680, None)],
    "ADS": [("P13", 680, None)],
    "DES": [("P4", None, 470), ("P17", 470, None)],
    "DET": [("P4", None, 470), ("P17", 470, None)],
    "VAC": [("P4", None, None)],
    "VBR": [("P20", None, None)],
    "VGU": [("P20", None, None)],
    "ANT": [("P4", None, None)],
    "ROD": [("P15", None, 300), ("P21", 300, None)],
    "INS": [("P15", None, 300), ("P21", 300, None)],
    "GAS": [("P5", None, None)],
    "MAP": [("P10", None, None)],
    "CAJ": [("P10", None, 380), ("P19", 380, None)],
    "HAR": [("P1", None, 520)],
}

# clave, nombre, CUIT (sin dígito verificador), dirección, email, teléfono,
# estado, ciclo de pedido (días; 0 = no compra materias primas), alta (hace
# cuántos días; None = desde antes), inactivo desde hace
PROVEEDORES = [
    ("P1", "Alimentos del Norte S.R.L.", "3071234567", "Ruta 9 km 1308, San Miguel de Tucumán",
     "ventas@alimentosdelnorte.com.ar", "3814551020", "A", 14, None, None),
    ("P2", "Granja Los Sauces S.A.", "3069876543", "Ruta 38 km 12, Famaillá, Tucumán",
     "comercial@granjalossauces.com.ar", "3863420011", "A", 0, None, None),
    ("P3", "Agropecuaria Tucumán S.A.", "3070112233", "Av. Belgrano 1450, San Miguel de Tucumán",
     "pedidos@agrotucuman.com.ar", "3814220987", "A", 21, None, None),
    ("P4", "Veterinaria Del Sur", "3065544332", "Alberdi 322, Concepción, Tucumán",
     "info@veterinariadelsur.com.ar", "3865431234", "A", 28, None, None),
    ("P5", "Gas del Valle S.R.L.", "3072223335", "Av. Mate de Luna 2100, San Miguel de Tucumán",
     "garrafas@gasdelvalle.com.ar", "3814300555", "A", 28, None, None),
    ("P6", "Avícola La Pampa S.A.", "3061239874", "Ruta 34 km 880, Rafaela, Santa Fe",
     "ventas@avicolalapampa.com.ar", "3492445566", "A", 0, None, None),
    ("P7", "Molino Viejo S.R.L.", "3068887776", "San Martín 95, Monteros, Tucumán",
     "contacto@molinoviejo.com.ar", "3863415500", "I", 14, None, 555),
    ("P8", "Oleaginosas del Centro S.A.", "3064455667", "Ruta 157 km 4, Cruz Alta, Tucumán",
     "ventas@oleaginosasdelcentro.com.ar", "3814778899", "A", 21, None, None),
    ("P9", "Arrocera del Este S.R.L.", "3063332221", "Ruta 302 km 9, Banda del Río Salí, Tucumán",
     "administracion@arroceradeleste.com.ar", "3814661122", "A", 35, None, None),
    ("P10", "Envases Norte S.A.", "3067778889", "Parque Industrial, Lules, Tucumán",
     "pedidos@envasesnorte.com.ar", "3814990011", "A", 28, None, None),
    ("P11", "Transporte Avícola Díaz", "3062221119", "Lavalle 780, Tafí Viejo, Tucumán",
     "logistica@transportediaz.com.ar", "3815112233", "A", 0, None, None),
    ("P12", "Insumos Rurales del Norte", "3066665554", "Ruta 9 km 1290, Tucumán",
     "ventas@insumosrurales.com.ar", "3814334455", "I", 30, None, 695),
    ("P13", "Nutrición Animal del NOA S.A.", "3071122334", "Av. Circunvalación 3200, San Miguel de Tucumán",
     "ventas@nutricionnoa.com.ar", "3814225566", "A", 28, 700, None),
    ("P14", "Cabaña Avícola San Javier S.R.L.", "3069988776", "Ruta 340 km 18, Yerba Buena, Tucumán",
     "pollitas@cabanasanjavier.com.ar", "3814887766", "A", 0, 650, None),
    ("P15", "Agroveterinaria Tafí S.R.L.", "3063344556", "Av. Leandro N. Alem 410, Tafí Viejo, Tucumán",
     "agroveterinaria.tafi@gmail.com", "3815443322", "A", 30, None, None),
    ("P16", "Cereales Monteros S.A.", "3070998877", "Ruta 38 km 46, Monteros, Tucumán",
     "comercial@cerealesmonteros.com.ar", "3863441122", "A", 14, 575, None),
    ("P17", "Química Industrial Lules S.A.", "3065566778", "Parque Industrial Lules, lote 14, Tucumán",
     "ventas@quimicalules.com.ar", "3814998877", "A", 30, 480, None),
    ("P18", "Maderera El Cadillal", "3062233445", "Ruta 347 km 7, El Cadillal, Tucumán",
     "maderera.elcadillal@gmail.com", "3815776655", "A", 45, None, None),
    ("P19", "Papelera del Tucumán S.A.", "3068899001", "Av. Roca 2600, San Miguel de Tucumán",
     "pedidos@papeleratucuman.com.ar", "3814112244", "A", 28, 400, None),
    ("P20", "Laboratorio Biovet S.A.", "3067788990", "Av. Independencia 1800, San Miguel de Tucumán",
     "ventas@biovet.com.ar", "3814665544", "A", 30, None, None),
    ("P21", "Control de Plagas Aconquija", "3064433221", "Av. Aconquija 1550, Yerba Buena, Tucumán",
     "contacto@plagasaconquija.com.ar", "3815223344", "A", 60, 310, None),
    ("P22", "Fletes y Logística Yerba Buena", "3061122339", "Av. Perón 1900, Yerba Buena, Tucumán",
     "fletes.yb@gmail.com", "3815998811", "A", 0, 200, None),
]

# Plan de transición de referencia (agua L, alimento kg, horas de luz por semana)
PLAN = {
    "agua": [4.20, 4.80, 5.50, 6.10],
    "alimento": [18.00, 21.50, 25.00, 28.50],
    "luz": [10.00, 12.00, 14.00, 16.00],
}

MOTIVOS_MUERTE = [
    "Muerte natural", "Enfermedad respiratoria", "Aplastamiento en el nidal",
    "Prolapso", "Muerte súbita", "Descarte por bajo peso", "Picaje",
]

OBS_SALIDA = [
    "", "", "", "Retiró el camión de reparto.", "Entrega a mayorista.",
    "Pedido del supermercado del centro.", "Venta a distribuidor de Famaillá.",
    "Entrega a la cadena de almacenes de Yerba Buena.",
]


def cuit_completo(base10):
    """Agrega el dígito verificador al CUIT (misma regla que usa el sistema)."""
    pesos = [5, 4, 3, 2, 7, 6, 5, 4, 3, 2]
    suma = sum(int(d) * p for d, p in zip(base10, pesos))
    v = 11 - suma % 11
    v = 0 if v == 11 else 9 if v == 10 else v
    return f"{base10}{v}"


def es_verano(d):
    return d.month in (12, 1, 2)


# ---------------------------------------------------------------------------
# Personal: quién estaba en la granja cada día
# ---------------------------------------------------------------------------

class Personal:
    def __init__(self):
        self.alta = {}
        self.baja = {}
        for usuario, _n, _a, _dni, rol, _e, alta, baja in USUARIOS:
            # Sin fecha de alta: estaba desde antes de todo el historial.
            self.alta[usuario] = dia(alta) if alta is not None else dt.date.min
            self.baja[usuario] = dia(baja) if baja is not None else None
        self.rol = {u[0]: u[4] for u in USUARIOS}
        self.galpon = {
            g[0]: (g[8], [(u, dia(h)) for u, h in g[9]]) for g in GALPONES
        }

    def activo(self, usuario, d):
        return self.alta[usuario] <= d and (self.baja[usuario] is None or d < self.baja[usuario])

    def admin(self, d, salt=0):
        admins = [u for u, r in self.rol.items() if r == A and self.activo(u, d)]
        return admins[(d.toordinal() + salt) % len(admins)]

    def responsable(self, galpon, d):
        """El operario que cargó un registro del galpón ese día."""
        actuales, anteriores = self.galpon[galpon]
        candidatos = [u for u in actuales if self.activo(u, d)]
        candidatos += [u for u, hasta in anteriores if d < hasta and self.activo(u, d)]
        if not candidatos:
            return self.admin(d)
        return candidatos[d.toordinal() % len(candidatos)]

    def de_salida(self, d, i):
        quienes = [u for u in ("operario1", "operario2", "operario6") if self.activo(u, d)]
        quienes.append(self.admin(d))
        return quienes[i % len(quienes)]


# ---------------------------------------------------------------------------
# Limpieza
# ---------------------------------------------------------------------------

def limpiar():
    """Borra los datos de negocio. Los usuarios y los tipos de alerta no se tocan."""
    for modelo in (
        Alerta, Descarte, Entrada, Salida, Recoleccion, Compra, Lote,
        Galpon, Producto, MateriaPrima, Proveedor,
    ):
        modelo.objects.all().delete()


def hay_datos():
    return any(
        m.objects.exists()
        for m in (Galpon, Lote, Producto, MateriaPrima, Proveedor, Compra, Recoleccion)
    )


# ---------------------------------------------------------------------------
# Simulación (todo en memoria; después se escribe)
# ---------------------------------------------------------------------------

class Plan:
    """Todos los registros que se van a crear, calculados antes de tocar la base."""

    def __init__(self, dias, semilla):
        self.rnd = random.Random(semilla)
        self.dias = dias
        self.inicio = dia(dias)
        self.personal = Personal()

        self.productos_activos = [p[0] for p in PRODUCTOS if p[3] == "A"]
        self.proporciones = {p[0]: p[5] for p in PRODUCTOS}
        self.unidades = {m[0]: m[3] for m in MATERIAS_PRIMAS}
        self.pasos = {m[0]: m[6] for m in MATERIAS_PRIMAS}
        self.precios = {m[0]: m[5] for m in MATERIAS_PRIMAS}
        self.uso_mp = {m[0]: (m[7], m[8]) for m in MATERIAS_PRIMAS}

        self.lotes = self.armar_lotes()
        # Fecha en que "arranca" la granja en el sistema: un poco antes del
        # ingreso del lote más viejo (que puede ser anterior al historial).
        self.origen = min(l["ingreso"] for l in self.lotes) - dt.timedelta(days=45)
        self.galpones_con_lotes = sorted(
            {l["galpon"] for l in self.lotes}, key=lambda g: int(g[1:])
        )

        self.descartes = []
        self.recolecciones = []
        self.entradas = []
        self.salidas = []
        self.compras_mp = []
        self.alertas_historicas = []
        self.demanda = defaultdict(lambda: defaultdict(float))

    # -- 0. ciclos de lotes ---------------------------------------------------

    def armar_lotes(self):
        """
        Cada galpón activo tiene su lote actual; hacia atrás se arman los ciclos
        anteriores (lote de 12 a 15 meses + 3 a 6 semanas de galpón vacío) hasta
        cubrir todo el historial.
        """
        r = self.rnd
        lotes = []
        for g in GALPONES:
            clave, construido = g[0], g[10]
            limite = construido if construido is not None else 10 ** 6
            if clave in ACTUALES:
                a = ACTUALES[clave]
                lotes.append(dict(galpon=clave, ingreso=a["ingreso"], vaciado=None,
                                  postura=a["postura"], obs=a["obs"], pausa=a.get("pausa", 0),
                                  brote=a.get("brote"), actual=True))
                proximo = a["ingreso"]
                vaciado = proximo + r.randint(21, 42)
            elif clave in ULTIMO_VACIADO:
                vaciado = ULTIMO_VACIADO[clave]
            else:
                continue
            while True:
                ingreso = vaciado + r.randint(370, 470)
                if ingreso > limite:
                    break
                lotes.append(dict(galpon=clave, ingreso=ingreso, vaciado=vaciado,
                                  postura=round(r.uniform(0.85, 0.93), 3),
                                  obs=r.choice(OBS_LOTES_CERRADOS), pausa=0, brote=None,
                                  actual=False))
                if ingreso >= self.dias:
                    break
                vaciado = ingreso + r.randint(21, 42)

        lotes.sort(key=lambda l: -l["ingreso"])
        resultado = []
        for n, l in enumerate(lotes, start=1):
            ingreso = dia(l["ingreso"])
            vaciado = dia(l["vaciado"]) if l["vaciado"] is not None else None
            dur = ((vaciado or HOY) - ingreso).days
            # Algunos lotes viejos tuvieron un brote o días sin recolecciones
            # cargadas: de ahí salen las alertas históricas.
            brote_hist = None
            pausa_hist = None
            if not l["actual"] and dur > 120:
                if r.random() < 0.35:
                    desde = ingreso + dt.timedelta(days=r.randint(60, dur - 30))
                    brote_hist = (desde, r.randint(4, 6), r.uniform(0.013, 0.022))
                if r.random() < 0.30:
                    desde = ingreso + dt.timedelta(days=r.randint(45, dur - 20))
                    pausa_hist = (desde, desde + dt.timedelta(days=r.randint(4, 6)))
            resultado.append(dict(
                clave=f"L{n:03d}", galpon=l["galpon"], ingreso=ingreso, vaciado=vaciado,
                aves=r.randrange(2600, 4400, 100) if not l["actual"] else None,
                postura=l["postura"], obs=l["obs"], pausa=l["pausa"], brote=l["brote"],
                brote_hist=brote_hist, pausa_hist=pausa_hist, actual=l["actual"],
                muertes={}, postura_registrada={},
            ))
        # Los lotes actuales con un tamaño razonable para su galpón.
        capacidad = {g[0]: g[5] for g in GALPONES}
        for l in resultado:
            if l["aves"] is None:
                l["aves"] = int(capacidad[l["galpon"]] * r.uniform(0.78, 0.9) // 100 * 100)
            l["aves"] = min(l["aves"], capacidad[l["galpon"]])
        return resultado

    # -- utilidades ---------------------------------------------------------

    def fase(self, lote, d):
        """None si el lote no está activo ese día; 'T' transición; 'P' producción."""
        if d < lote["ingreso"]:
            return None
        if lote["vaciado"] is not None and d >= lote["vaciado"]:
            return None
        if (d - lote["ingreso"]).days < DIAS_TRANSICION:
            return "T"
        return "P"

    def lote_en(self, galpon, d):
        for lote in self.lotes_por_galpon[galpon]:
            if self.fase(lote, d):
                return lote
        return None

    def vivas(self, lote, d):
        muertas = sum(c for f, c in lote["muertes"].items() if f <= d)
        return max(lote["aves"] - muertas, 1)

    def postura_del_dia(self, lote, d):
        """
        Curva de postura: sube durante las tres primeras semanas de producción,
        se sostiene unos meses y después cae de a poco, como en la realidad.
        """
        dias_prod = (d - lote["ingreso"]).days - DIAS_TRANSICION
        rampa = 0.62 + 0.38 * (dias_prod / 21) if dias_prod < 21 else 1.0
        caida = max(0.0, (dias_prod - 150) / 1400)
        valor = lote["postura"] * rampa * (1 - caida) + self.rnd.gauss(0, 0.012)
        return max(0.40, min(0.97, valor))

    def sin_cargar(self, lote, d):
        """True si ese día nadie cargó la recolección del lote."""
        if lote["pausa"] and d > HOY - dt.timedelta(days=lote["pausa"]):
            return True
        p = lote["pausa_hist"]
        return bool(p and p[0] <= d < p[1])

    def precio(self, mp, d):
        return round(self.precios[mp] * factor_precio(d) * self.rnd.uniform(0.98, 1.02), 2)

    # -- 1. descartes de galpón (muertes de gallinas, huevos rotos) ---------

    def generar_descartes_galpon(self):
        r = self.rnd
        menores = self.productos_activos[-2:]
        for lote in self.lotes:
            d = max(self.inicio, lote["ingreso"]) + dt.timedelta(days=r.randint(0, 2))
            fin = HOY if lote["vaciado"] is None else lote["vaciado"] - dt.timedelta(days=1)
            while d <= fin:
                fase = self.fase(lote, d)
                if fase:
                    base = r.randint(3, 9) if fase == "T" else r.randint(1, 5)
                    if es_verano(d):
                        base = int(round(base * 1.4))
                    cantidad = max(1, base)
                    motivo = ("Golpe de calor" if es_verano(d) and r.random() < 0.5
                              else r.choice(MOTIVOS_MUERTE))
                    estado = (
                        Descarte.ESTADO_PENDIENTE
                        if d >= HOY - dt.timedelta(days=1)
                        else Descarte.ESTADO_FINALIZADO
                    )
                    lineas = [dict(lote=lote["clave"], cantidad=cantidad, motivo=motivo)]
                    if fase == "P" and r.random() < 0.35:
                        lineas.append(dict(
                            producto=r.choice(menores), cantidad=r.randint(20, 110),
                            motivo="Huevos rotos encontrados en el nidal",
                        ))
                    if r.random() < 0.05:
                        lineas.append(dict(
                            mp=r.choice(["CAS", "VIR"]), cantidad=r.choice([30, 40, 60]),
                            motivo="Cama húmeda que hubo que retirar",
                        ))
                    self.descartes.append(dict(
                        categoria=Descarte.CATEGORIA_GALPON, galpon=lote["galpon"], fecha=d,
                        hora=(16, r.randint(0, 40)), estado=estado, lineas=lineas, obs="",
                    ))
                    if estado == Descarte.ESTADO_FINALIZADO:
                        self._muerte(lote, d, cantidad)
                d += dt.timedelta(days=r.randint(3, 6))

            # Brote de hoy (lote actual): varias bajas seguidas en los últimos días.
            if lote["brote"]:
                desde, total = lote["brote"]
                por_dia = max(1, total // desde)
                for i in range(desde):
                    f = dia(desde - i)
                    if self.fase(lote, f) is None or f >= HOY - dt.timedelta(days=1):
                        continue
                    self._descarte_brote(lote, f, por_dia + r.randint(-3, 3),
                                         "Brote respiratorio: se aisló el galpón y se avisó al veterinario.")
            # Brote histórico.
            if lote["brote_hist"] and lote["brote_hist"][0] >= self.inicio:
                desde, n_dias, proporcion = lote["brote_hist"]
                por_dia = max(2, int(lote["aves"] * proporcion / n_dias))
                for i in range(n_dias):
                    f = desde + dt.timedelta(days=i)
                    if self.fase(lote, f) is None or f >= HOY - dt.timedelta(days=1):
                        continue
                    self._descarte_brote(lote, f, por_dia + r.randint(-2, 2),
                                         "Brote respiratorio; tratado con el veterinario.")

    def _muerte(self, lote, d, cantidad):
        lote["muertes"][d] = lote["muertes"].get(d, 0) + cantidad

    def _descarte_brote(self, lote, f, cantidad, obs):
        self.descartes.append(dict(
            categoria=Descarte.CATEGORIA_GALPON, galpon=lote["galpon"], fecha=f,
            hora=(17, 30), estado=Descarte.ESTADO_FINALIZADO,
            lineas=[dict(lote=lote["clave"], cantidad=cantidad, motivo="Enfermedad respiratoria")],
            obs=obs,
        ))
        self._muerte(lote, f, cantidad)

    # -- 2. recolecciones -----------------------------------------------------

    def generar_recolecciones(self):
        r = self.rnd
        activos = self.productos_activos
        d = self.inicio
        while d <= HOY:
            for galpon in self.galpones_con_lotes:
                lote = self.lote_en(galpon, d)
                if not lote or self.fase(lote, d) != "P" or self.sin_cargar(lote, d):
                    continue
                vivas = self.vivas(lote, d)
                total = int(round(vivas * self.postura_del_dia(lote, d)))
                cant = {}
                restante = total
                for clave in activos[:-1]:
                    n = int(round(total * max(0.0, self.proporciones[clave] + r.gauss(0, 0.012))))
                    cant[clave] = max(n, 0)
                    restante -= cant[clave]
                cant[activos[-1]] = max(restante, 0)
                estado = Recoleccion.ESTADO_PENDIENTE if d == HOY else Recoleccion.ESTADO_FINALIZADA
                self.recolecciones.append(dict(
                    galpon=galpon, lote=lote["clave"], fecha=d, hora=(11, r.randint(0, 40)),
                    estado=estado, cantidades=cant,
                    obs="" if r.random() > 0.06 else r.choice([
                        "Recolección parcial por lluvia.",
                        "Se recolectó más tarde por corte de luz.",
                        "Se encontraron varios huevos en el piso.",
                    ]),
                ))
                if d < HOY:
                    lote["postura_registrada"][d] = sum(cant.values()) / vivas * 100
            d += dt.timedelta(days=1)

        # Hoy ya están finalizadas las recolecciones de todos los galpones, así
        # el gráfico de producción de la semana no muestra una caída que no es
        # real (solo cuenta las finalizadas). La única pendiente es la del
        # galpón cuyo operario estuvo de licencia: volvió y cargó la de hoy,
        # que falta finalizar. Como ese galpón no tiene recolecciones
        # finalizadas en toda la semana, la curva queda pareja y la alerta de
        # "sin recolecciones" se mantiene.
        for rec in self.recolecciones:
            if rec["fecha"] == HOY:
                rec["estado"] = Recoleccion.ESTADO_FINALIZADA
        for lote in self.lotes:
            if lote["pausa"] and self.fase(lote, HOY) == "P":
                vivas = self.vivas(lote, HOY)
                total = int(round(vivas * self.postura_del_dia(lote, HOY)))
                cant = {k: int(round(total * self.proporciones[k])) for k in activos[:-1]}
                cant[activos[-1]] = max(total - sum(cant.values()), 0)
                self.recolecciones.append(dict(
                    galpon=lote["galpon"], lote=lote["clave"], fecha=HOY, hora=(11, 50),
                    estado=Recoleccion.ESTADO_PENDIENTE, cantidades=cant,
                    obs="Cargada al volver de la licencia; falta controlar los maples.",
                ))

    # -- 3. entradas de materias primas a galpones ---------------------------

    def en_uso(self, mp, d):
        desde, hasta = self.uso_mp[mp]
        return vigente(desde, hasta, d)

    def generar_entradas(self):
        r = self.rnd
        d = self.inicio
        while d <= HOY:
            dias_desde_inicio = (d - self.inicio).days
            for idx, galpon in enumerate(self.galpones_con_lotes):
                lote = self.lote_en(galpon, d)
                if not lote:
                    continue
                fase = self.fase(lote, d)
                aves = self.vivas(lote, d)
                edad = (d - lote["ingreso"]).days
                lineas = {}
                if dias_desde_inicio % 2 == idx % 2:
                    if fase == "P":
                        lineas["BAL"] = aves * 0.23
                        lineas["MAI"] = aves * 0.06
                        lineas["SOJ"] = aves * 0.02
                        lineas["CON"] = aves * 0.012
                        lineas["AFR"] = aves * 0.01
                        lineas["HAR"] = aves * 0.004
                        lineas["MET"] = aves * 0.0006
                        lineas["ADS"] = aves * 0.0005
                    elif edad < 14:
                        lineas["INI"] = aves * 0.09
                    else:
                        lineas["REC"] = aves * 0.16
                        lineas["MAI"] = aves * 0.03
                if d.weekday() == 0:
                    lineas["DES"] = 2.0
                    lineas["DET"] = 5.0
                if d == lote["ingreso"]:
                    lineas["CAS"] = r.choice([180, 200, 240])
                    lineas["VIR"] = r.choice([100, 120])
                    lineas["DES"] = lineas.get("DES", 0) + 3.0
                if edad in (10, 30):
                    lineas["VAC"] = aves
                if edad in (14, 24):
                    lineas["VGU"] = aves
                if edad in (18, 45):
                    lineas["VBR"] = aves
                if edad in (60, 180, 300):
                    lineas["ANT"] = aves
                if dias_desde_inicio % 30 == (idx * 3) % 30:
                    lineas["CAL"] = 25.0
                    lineas["VIT"] = 3.0 if fase == "P" else 1.5
                    lineas["FOS"] = 25.0
                    lineas["SAL"] = 25.0
                if dias_desde_inicio % 30 == (idx * 3 + 15) % 30:
                    lineas["ROD"] = 2.0
                if d.month in (11, 12, 1, 2, 3) and dias_desde_inicio % 15 == idx % 15:
                    lineas["INS"] = 1.0
                if fase == "T" and edad % 7 == 3:
                    lineas["GAS"] = 1
                lineas = {mp: q for mp, q in lineas.items() if self.en_uso(mp, d)}
                if not lineas:
                    continue
                estado = Entrada.ESTADO_PENDIENTE if d == HOY else Entrada.ESTADO_FINALIZADA
                lineas_ok = {}
                for mp, q in lineas.items():
                    if self.unidades[mp] in ("unid.", "dosis"):
                        q = int(round(q))
                    else:
                        q = round(q, 1) if q < 20 else round(q / 5) * 5
                    if q > 0:
                        lineas_ok[mp] = q
                self.entradas.append(dict(
                    galpon=galpon, fecha=d, hora=(7, 5 + idx * 3), estado=estado,
                    lineas=lineas_ok, obs="",
                ))
                if estado == Entrada.ESTADO_FINALIZADA:
                    for mp, q in lineas_ok.items():
                        self.demanda[mp][d] += q
            d += dt.timedelta(days=1)

    # -- 4. consumo de envases y descartes de stock de materias primas -------

    def generar_consumo_envases(self):
        """
        Los maples y cajones no entran a un galpón: se gastan al armar los
        pedidos. Se modelan como descartes de stock, que es lo que los saca del
        depósito.
        """
        r = self.rnd
        d = self.inicio + dt.timedelta(days=3)
        while d < HOY - dt.timedelta(days=1):
            maples = r.choice([300, 400, 500])
            cajones = r.choice([40, 60, 80])
            self.descartes.append(dict(
                categoria=Descarte.CATEGORIA_STOCK, galpon=None, fecha=d, hora=(18, 10),
                estado=Descarte.ESTADO_FINALIZADO,
                lineas=[
                    dict(mp="MAP", cantidad=maples, motivo="Maples usados en los pedidos de la semana"),
                    dict(mp="CAJ", cantidad=cajones, motivo="Cajones usados en los pedidos de la semana"),
                ],
                obs="",
            ))
            self.demanda["MAP"][d] += maples
            self.demanda["CAJ"][d] += cajones
            d += dt.timedelta(days=7)

    def generar_descartes_stock_mp(self):
        r = self.rnd
        casos = [
            ("VIT", 2, "Vitaminas vencidas"),
            ("BAL", 60, "Bolsas de balanceado húmedas por filtración"),
            ("MAI", 80, "Maíz con hongos"),
            ("CAS", 150, "Cáscara mojada por una gotera del depósito"),
            ("DET", 5, "Bidón perdido por rotura del envase"),
            ("SOJ", 50, "Bolsas rotas durante la descarga"),
            ("ROD", 1, "Cebo vencido"),
            ("BAL", 100, "Bolsas comidas por roedores"),
            ("CON", 25, "Bolsa rota en el depósito"),
            ("VAC", 500, "Cadena de frío cortada por un corte de luz"),
            ("MAI", 50, "Maíz con gorgojo"),
            ("AFR", 50, "Afrechillo apelmazado por humedad"),
        ]
        d = self.inicio + dt.timedelta(days=20)
        i = 0
        while d < HOY - dt.timedelta(days=1):
            mp, cantidad, motivo = casos[i % len(casos)]
            i += 1
            if self.en_uso(mp, d):
                self.descartes.append(dict(
                    categoria=Descarte.CATEGORIA_STOCK, galpon=None, fecha=d, hora=(15, 10),
                    estado=Descarte.ESTADO_FINALIZADO,
                    lineas=[dict(mp=mp, cantidad=cantidad, motivo=motivo)], obs="",
                ))
                self.demanda[mp][d] += cantidad
            d += dt.timedelta(days=r.randint(40, 70))

    # -- 5. productos: descartes de stock y salidas, simulando el stock -----

    def simular_productos(self):
        r = self.rnd
        activos = self.productos_activos
        stock = {p[0]: p[4] for p in PRODUCTOS}
        por_dia = defaultdict(lambda: defaultdict(int))
        for rec in self.recolecciones:
            if rec["estado"] == Recoleccion.ESTADO_FINALIZADA:
                for k, c in rec["cantidades"].items():
                    por_dia[rec["fecha"]][k] += c
        # Reserva que no se vende: unos días de producción de cada tamaño.
        reserva = {k: max(150, int(2200 * self.proporciones[k])) for k in activos}

        d = self.inicio
        while d <= HOY:
            # Salidas: lunes, miércoles y viernes (y algún sábado en diciembre).
            sale_hoy = d.weekday() in (0, 2, 4) or (d.month == 12 and d.weekday() == 5)
            if sale_hoy and d < HOY:
                lineas = {}
                for k in activos:
                    vender = int((stock[k] - reserva[k] - r.randint(0, 150)) // 30) * 30
                    if vender >= 300:
                        lineas[k] = vender
                if lineas:
                    for k, q in lineas.items():
                        stock[k] -= q
                    self.salidas.append(dict(
                        fecha=d, hora=(10, r.choice([0, 10, 20, 30])),
                        estado=Salida.ESTADO_FINALIZADA, lineas=lineas,
                        obs=r.choice(OBS_SALIDA),
                    ))
            if d < HOY:
                for k, c in por_dia[d].items():
                    stock[k] += c
            # Descarte de stock de huevos (rotura en el depósito), cada ~9 días.
            if d < HOY - dt.timedelta(days=1) and (d - self.inicio).days % 9 == 5:
                k = r.choice(activos)
                cantidad = r.randint(15, 70)
                if stock[k] >= cantidad + 100:
                    stock[k] -= cantidad
                    self.descartes.append(dict(
                        categoria=Descarte.CATEGORIA_STOCK, galpon=None, fecha=d, hora=(14, 0),
                        estado=Descarte.ESTADO_FINALIZADO,
                        lineas=[dict(producto=k, cantidad=cantidad,
                                     motivo="Huevos quebrados en el depósito")],
                        obs="",
                    ))
            d += dt.timedelta(days=1)

        # Pendientes recientes: no mueven el stock hasta que se finalicen.
        k = next((x for x in activos if stock[x] >= 200), None)
        if k:
            self.descartes.append(dict(
                categoria=Descarte.CATEGORIA_STOCK, galpon=None, fecha=HOY, hora=(9, 30),
                estado=Descarte.ESTADO_PENDIENTE,
                lineas=[dict(producto=k, cantidad=60, motivo="Huevos con cáscara fisurada")],
                obs="",
            ))
        for hace, obs in ((0, "Pedido para mañana, a confirmar con el cliente."),
                          (1, "Falta el remito firmado.")):
            pend = {k: int((stock[k] * 0.3) // 30) * 30 for k in activos}
            pend = {k: q for k, q in pend.items() if q >= 300}
            if pend:
                self.salidas.append(dict(
                    fecha=dia(hace), hora=(9, 0), estado=Salida.ESTADO_PENDIENTE,
                    lineas=pend, obs=obs,
                ))
        self.stock_final_productos = stock

    # -- 6. compras de materias primas ---------------------------------------

    def generar_compras_mp(self):
        """
        Cada proveedor tiene su ciclo de pedido. En cada pedido se compra lo
        necesario para llegar al pedido siguiente de esa materia prima (sea del
        mismo proveedor o del que lo reemplazó), redondeado por bolsa.
        """
        r = self.rnd
        corte = HOY - dt.timedelta(days=3)
        ref = defaultdict(float)
        for mp, fechas in self.demanda.items():
            ref[mp] = sum(q for f, q in fechas.items() if f > HOY - dt.timedelta(days=15)) / 14
        self.consumo_diario = ref

        def demanda(mp, d0, d1):
            total = 0.0
            f = d0
            while f < d1:
                total += self.demanda[mp].get(f, 0.0) if f <= HOY else ref[mp]
                f += dt.timedelta(days=1)
            return total

        info = {p[0]: p for p in PROVEEDORES}
        # Fechas de pedido de cada proveedor, dentro de su período de suministro.
        pedidos = {}
        for clave_p, p in info.items():
            ciclo = p[7]
            tramos = [(desde, hasta) for mp, lista in SUMINISTRO.items()
                      for prov, desde, hasta in lista if prov == clave_p]
            if not tramos or ciclo == 0:
                continue
            desde = max(self.inicio, min(dia(t[0]) if t[0] is not None else self.inicio for t in tramos))
            hasta = max(dia(t[1]) if t[1] is not None else corte + dt.timedelta(days=1) for t in tramos)
            fechas = []
            f = desde + dt.timedelta(days=r.randint(0, 3))
            while f <= corte and f < hasta:
                fechas.append(f)
                f += dt.timedelta(days=ciclo + r.choice([-2, -1, 0, 0, 1, 2]))
            pedidos[clave_p] = fechas

        # Para cada materia prima: la lista ordenada de pedidos que la incluyen.
        lineas_por_pedido = defaultdict(dict)
        self.stock_inicial_mp = {}
        for mp, lista in SUMINISTRO.items():
            eventos = sorted(
                (f, prov)
                for prov, desde, hasta in lista
                for f in pedidos.get(prov, [])
                if vigente(desde, hasta, f)
            )
            if not eventos:
                continue
            self.stock_inicial_mp[mp] = redondear_arriba(
                demanda(mp, self.inicio, eventos[0][0]) * 1.1, self.pasos[mp]
            ) + self.pasos[mp]
            for i, (fecha, prov) in enumerate(eventos):
                if i + 1 < len(eventos):
                    hasta = eventos[i + 1][0]
                else:
                    hasta = HOY + dt.timedelta(days=info[prov][7] // 2 + 1)
                q = redondear_arriba(demanda(mp, fecha, hasta) * 1.08, self.pasos[mp])
                if q > 0:
                    lineas_por_pedido[(prov, fecha)][mp] = (q, self.precio(mp, fecha))

        self.compras_mp = []
        for (prov, fecha), lineas in sorted(lineas_por_pedido.items(), key=lambda x: x[0][1]):
            self.compras_mp.append(dict(
                proveedor=prov, fecha=fecha, estado=Compra.ESTADO_FINALIZADA,
                tipo=r.choice([
                    Compra.TIPO_CONTADO, Compra.TIPO_CONTADO,
                    Compra.TIPO_CUENTA_CORRIENTE, Compra.TIPO_DEBITO, Compra.TIPO_CREDITO,
                ]),
                lineas=lineas, obs="",
            ))
        for m in MATERIAS_PRIMAS:
            self.stock_inicial_mp.setdefault(m[0], 120 if m[4] == "I" else self.pasos[m[0]] * 2)

        # Pedidos recientes todavía pendientes: no suman stock hasta finalizarse.
        pendientes = [
            ("P1", 1, Compra.TIPO_CUENTA_CORRIENTE, {"BAL": 5000, "REC": 1000},
             "Pendiente de control de recepción."),
            ("P16", 2, Compra.TIPO_CONTADO, {"MAI": 2000}, ""),
            ("P13", 2, Compra.TIPO_DEBITO, {"VIT": 25, "MET": 50}, "Llega el jueves."),
            ("P19", 3, Compra.TIPO_CREDITO, {"CAJ": 300}, ""),
            ("P4", 3, Compra.TIPO_CREDITO, {"VAC": 4000, "ANT": 500}, ""),
        ]
        for proveedor, hace, tipo, cantidades, obs in pendientes:
            self.compras_mp.append(dict(
                proveedor=proveedor, fecha=dia(hace), estado=Compra.ESTADO_PENDIENTE, tipo=tipo,
                lineas={mp: (q, round(self.precios[mp] * 1.02, 2)) for mp, q in cantidades.items()},
                obs=obs,
            ))

    # -- 7. verificación del stock de materias primas -----------------------

    def verificar_stock_mp(self):
        eventos = defaultdict(list)
        for mp, fechas in self.demanda.items():
            for f, q in fechas.items():
                eventos[mp].append((f, 1, -q))
        for c in self.compras_mp:
            if c["estado"] == Compra.ESTADO_FINALIZADA:
                for mp, (q, _p) in c["lineas"].items():
                    eventos[mp].append((c["fecha"], 0, q))
        self.stock_final_mp = {}
        for mp, lista in eventos.items():
            saldo = self.stock_inicial_mp[mp]
            for f, _orden, delta in sorted(lista):
                saldo += delta
                if saldo < -1e-6:
                    raise RuntimeError(f"El stock simulado de {mp} queda negativo el {f}: {saldo:.1f}")
            self.stock_final_mp[mp] = saldo
        for m in MATERIAS_PRIMAS:
            self.stock_final_mp.setdefault(m[0], self.stock_inicial_mp[m[0]])

    def stock_minimos(self):
        """
        Stock mínimo = alrededor de una semana de consumo. Algunas materias
        primas quedan por debajo del mínimo (para ver el aviso) y el resto
        holgadas.
        """
        bajas = {"BAL", "CON", "VAC", "GAS", "MAP", "DET"}
        minimos = {}
        for mp, final in self.stock_final_mp.items():
            paso = self.pasos[mp]
            base = redondear_arriba(self.consumo_diario.get(mp, 0) * 7, paso)
            if mp in bajas:
                minimo = max(base, redondear_arriba(final * 1.3, paso))
            else:
                minimo = min(base, redondear_arriba(final * 0.6, paso))
            minimos[mp] = max(minimo, paso)
        return minimos

    # -- 8. alertas históricas (salen de los datos simulados) ----------------

    def generar_alertas_historicas(self):
        """
        Recorre el historial con las mismas reglas que el sistema y guarda las
        alertas que se habrían generado y resuelto. Las que siguen activas hoy
        no se agregan: esas las crea el propio sistema con generar_alertas().
        """
        ayer = HOY - dt.timedelta(days=1)
        for lote in self.lotes:
            fin_plan = lote["ingreso"] + dt.timedelta(days=DIAS_TRANSICION)
            ultimo = min(ayer, lote["vaciado"] - dt.timedelta(days=1)) if lote["vaciado"] else ayer

            # Transición por vencer: aparece 3 días antes del fin del plan y se
            # resuelve el día en que el lote pasa solo a producción.
            aviso = fin_plan - dt.timedelta(days=DIAS_AVISO_TRANSICION)
            if self.inicio <= aviso and fin_plan <= HOY and (lote["vaciado"] is None or fin_plan < lote["vaciado"]):
                self.alertas_historicas.append(dict(
                    tipo="transicion_por_vencer", lote=lote["clave"],
                    generada=momento(aviso, 7, 30), resuelta=momento(fin_plan, 7, 30),
                    texto=("la transición termina en 3 días "
                           f"({fin_plan:%d/%m/%Y}) y el lote pasa a producción."),
                ))

            # Postura baja: el último día con recolección quedó por debajo del 70 %.
            abierta = None
            for d in sorted(lote["postura_registrada"]):
                valor = lote["postura_registrada"][d]
                if valor < POSTURA_MINIMA and abierta is None:
                    abierta = (d, valor)
                elif valor >= POSTURA_MINIMA and abierta is not None:
                    self._alerta("postura_baja", lote, abierta[0], 12, d, 12,
                                 f"{_numero(abierta[1])}% de postura el {abierta[0]:%d/%m} "
                                 f"(el mínimo esperado es {_numero(POSTURA_MINIMA, 0)}%).")
                    abierta = None
            if abierta is not None and lote["vaciado"] is not None and lote["vaciado"] <= HOY:
                self._alerta("postura_baja", lote, abierta[0], 12, lote["vaciado"], 9,
                             f"{_numero(abierta[1])}% de postura el {abierta[0]:%d/%m} "
                             f"(el mínimo esperado es {_numero(POSTURA_MINIMA, 0)}%).")

            # Mortandad alta: bajas de los últimos 7 días > 1 % del plantel inicial.
            abierta = None
            d = max(self.inicio, lote["ingreso"])
            while d <= ultimo:
                semana = sum(c for f, c in lote["muertes"].items()
                             if d - dt.timedelta(days=6) <= f <= d)
                porcentaje = semana / lote["aves"] * 100
                if porcentaje > MORTANDAD_SEMANAL_MAXIMA and abierta is None:
                    abierta = (d, semana, porcentaje)
                elif porcentaje <= MORTANDAD_SEMANAL_MAXIMA and abierta is not None:
                    self._alerta("mortandad_alta", lote, abierta[0], 17, d, 8,
                                 f"{abierta[1]} gallinas descartadas en la última semana "
                                 f"({_numero(abierta[2])}% del plantel inicial; el máximo "
                                 f"esperado es {_numero(MORTANDAD_SEMANAL_MAXIMA)}%).")
                    abierta = None
                d += dt.timedelta(days=1)

            # Sin recolecciones: más de 3 días sin una recolección finalizada.
            dias_con = sorted(lote["postura_registrada"])
            for anterior, siguiente in zip(dias_con, dias_con[1:]):
                if (siguiente - anterior).days > DIAS_SIN_RECOLECCION + 1:
                    self._alerta("sin_recoleccion", lote,
                                 anterior + dt.timedelta(days=DIAS_SIN_RECOLECCION + 1), 8,
                                 siguiente, 12,
                                 f"sin recolecciones finalizadas desde el {anterior:%d/%m}.")

    def _alerta(self, tipo, lote, d_gen, h_gen, d_res, h_res, texto):
        if d_res >= HOY or d_gen < self.inicio:
            return
        self.alertas_historicas.append(dict(
            tipo=tipo, lote=lote["clave"], generada=momento(d_gen, h_gen),
            resuelta=momento(d_res, h_res), texto=texto,
        ))

    def construir(self):
        self.lotes_por_galpon = defaultdict(list)
        for lote in self.lotes:
            self.lotes_por_galpon[lote["galpon"]].append(lote)
        self.generar_descartes_galpon()
        self.generar_recolecciones()
        self.generar_entradas()
        self.generar_consumo_envases()
        self.generar_descartes_stock_mp()
        self.simular_productos()
        self.generar_compras_mp()
        self.verificar_stock_mp()
        self.generar_alertas_historicas()


def _numero(valor, decimales=1):
    """Número con coma decimal, como lo escribe el sistema."""
    return f"{valor:.{decimales}f}".replace(".", ",")


# ---------------------------------------------------------------------------
# Escritura en la base
# ---------------------------------------------------------------------------

def auditar(obj, creado_por, creado, finalizado_por=None, finalizado=None,
            editado_por=None, editado=None):
    """Completa los campos de ModeloAuditable con las fechas reales del registro."""
    obj.creado_por = creado_por
    obj.fecha_creacion = creado
    obj.editado_por = editado_por
    obj.fecha_editado = editado
    obj.finalizado_por = finalizado_por
    obj.fecha_finalizado = finalizado
    return obj


def auditar_movimiento(obj, usuario, cuando, finalizado, rnd, quien_finaliza=None):
    """
    Auditoría de un movimiento (recolección, entrada, descarte, salida, compra):
    lo crea quien lo cargó; si está finalizado, se finaliza un rato después.
    De vez en cuando se lo corrigió antes de finalizarlo.
    """
    editado_por = editado = None
    if rnd.random() < 0.05:
        editado_por, editado = usuario, despues(cuando, rnd.randint(3, 25))
    fin_por = fin = None
    if finalizado:
        fin_por = quien_finaliza or usuario
        fin = despues(cuando, rnd.randint(30, 150))
        if editado and editado > fin:
            editado = fin
    return auditar(obj, usuario, cuando, fin_por, fin, editado_por, editado)


def crear_usuarios(personal, origen):
    usuarios = {}
    nuevos = set()
    for usuario, nombre, apellido, dni, rol, _estado, _alta, _baja in USUARIOS:
        existente = Usuario.objects.filter(usuario=usuario).first()
        if existente:
            usuarios[usuario] = existente
            continue
        usuarios[usuario] = Usuario.objects.create_user(
            usuario=usuario, email=f"{usuario}@avigest.test", password=PASSWORD,
            nombre=nombre, apellido=apellido, dni=dni, rol=rol,
        )
        nuevos.add(usuario)
    # Auditoría de los usuarios: los dio de alta (y de baja) un administrador.
    # De los usuarios de prueba que ya existían (por ejemplo, los que dejó
    # poblar_datos_v2.py) solo se lleva hacia atrás la fecha de alta, para que
    # no figuren cargando registros de antes de existir. La clave, el rol y el
    # resto de sus datos no se tocan.
    primero = usuarios["admin.granja"]
    for usuario, _n, _a, _dni, _rol, estado, _alta, _baja in USUARIOS:
        u = usuarios[usuario]
        alta = max(personal.alta[usuario], origen - dt.timedelta(days=15))
        if usuario not in nuevos:
            # Usuario de prueba que ya existía (por ejemplo, de una corrida
            # anterior): se ajustan solo las fechas de alta y de baja de la
            # auditoría al historial nuevo. Clave, rol y datos no se tocan.
            if u.email.endswith("@avigest.test"):
                campos = dict(fecha_creacion=momento(alta, 6, 30))
                if estado != "A" and u.estado != "A":
                    campos["fecha_editado"] = momento(personal.baja[usuario], 18, 0)
                Usuario.objects.filter(pk=u.pk).update(**campos)
            continue
        campos = dict(
            creado_por=None if usuario == "admin.granja" else primero,
            fecha_creacion=momento(alta, 6, 30),
        )
        if estado != "A":
            fecha_baja = personal.baja[usuario]
            campos.update(estado=estado, editado_por=usuarios[personal.admin(fecha_baja)],
                          fecha_editado=momento(fecha_baja, 18, 0))
        Usuario.objects.filter(pk=u.pk).update(**campos)
    return usuarios, len(nuevos)


def escribir(plan):
    r = plan.rnd
    personal = plan.personal
    usuarios, usuarios_creados = crear_usuarios(personal, plan.origen)
    antes = momento(plan.origen, 10)

    def admin_en(d, salt=0):
        return usuarios[personal.admin(d, salt)]

    # ---- Galpones ---------------------------------------------------------
    galpones = {}
    for (clave, nombre, lat, lon, sup, cap, estado, desc, operarios,
         _anteriores, construido, inactivo) in GALPONES:
        alta = dia(construido + 20) if construido is not None else plan.origen
        g = Galpon(galpon=nombre, latitud=lat, longitud=lon, superficie=sup, capacidad=cap,
                   estado=estado, descripcion=desc)
        auditar(g, admin_en(alta), momento(alta, 10),
                editado_por=admin_en(dia(inactivo)) if inactivo else None,
                editado=momento(dia(inactivo), 11) if inactivo else None)
        galpones[clave] = g
    Galpon.objects.bulk_create(galpones.values())
    UsuarioDelGalpon.objects.bulk_create([
        UsuarioDelGalpon(id_usuario=usuarios[u], id_galpon=galpones[g[0]])
        for g in GALPONES for u in g[8]
    ])

    # ---- Productos --------------------------------------------------------
    productos = {}
    for clave, nombre, desc, estado, stock, _prop in PRODUCTOS:
        p = Producto(producto=nombre, descripcion=desc, estado=estado, stock_inicial=stock)
        auditar(p, admin_en(plan.origen), antes)
        productos[clave] = p
    Producto.objects.bulk_create(productos.values())

    # ---- Materias primas --------------------------------------------------
    minimos = plan.stock_minimos()
    mps = {}
    for clave, nombre, desc, unidad, estado, _precio, _paso, desde, hasta in MATERIAS_PRIMAS:
        alta = dia(desde + 10) if desde is not None else None
        m = MateriaPrima(
            materia_prima=nombre, descripcion=desc, unidad=unidad, estado=estado,
            stock_minimo=dec(minimos[clave]), stock_inicial=dec(plan.stock_inicial_mp[clave]),
        )
        auditar(m, admin_en(alta or plan.origen), momento(alta, 10) if alta else antes,
                editado_por=admin_en(dia(hasta)) if hasta else None,
                editado=momento(dia(hasta), 12) if hasta else None)
        mps[clave] = m
    MateriaPrima.objects.bulk_create(mps.values())

    # ---- Proveedores ------------------------------------------------------
    proveedores = {}
    for (clave, nombre, base, direccion, email, telefono, estado, _ciclo,
         alta, inactivo) in PROVEEDORES:
        p = Proveedor(nombre=nombre, cuit=cuit_completo(base), direccion=direccion,
                      email=email, telefono=telefono, estado=estado)
        f_alta = dia(alta) if alta is not None else None
        auditar(p, admin_en(f_alta or plan.origen), momento(f_alta, 10) if f_alta else antes,
                editado_por=admin_en(dia(inactivo)) if inactivo else None,
                editado=momento(dia(inactivo), 12) if inactivo else None)
        proveedores[clave] = p
    Proveedor.objects.bulk_create(proveedores.values())

    # ---- Lotes (cada uno sale de una compra de lotes finalizada) ----------
    compras_lote, lotes, planes = [], {}, []
    for i, l in enumerate(plan.lotes):
        fecha_compra = l["ingreso"] - dt.timedelta(days=7)
        posibles = [p for p, desde in PROVEEDORES_LOTES if desde is None or fecha_compra >= dia(desde)]
        prov = posibles[i % len(posibles)]
        quien = admin_en(fecha_compra, i)
        compra = Compra(
            id_proveedor=proveedores[prov], id_usuario=quien,
            categoria=Compra.CATEGORIA_LOTES, tipo=Compra.TIPO_CUENTA_CORRIENTE,
            fecha=fecha_compra, estado=Compra.ESTADO_FINALIZADA, observaciones="Pollitas de recría.",
        )
        auditar_movimiento(compra, quien, momento(fecha_compra, 10, 30), True, r)
        compras_lote.append((compra, l, round(PRECIO_POLLITA_HOY * factor_precio(fecha_compra)
                                             * r.uniform(0.97, 1.03), 2)))

        muertas = sum(l["muertes"].values())
        plan_fin = l["ingreso"] + dt.timedelta(days=DIAS_TRANSICION)
        if l["vaciado"] is not None:
            estado = Lote.ESTADO_FINALIZADO
        elif plan_fin <= HOY:
            estado = Lote.ESTADO_PRODUCCION
        else:
            estado = Lote.ESTADO_TRANSICION
        lote = Lote(
            id_galpon=galpones[l["galpon"]], fecha_ingreso=l["ingreso"],
            fecha_inicio_produccion=None if estado == Lote.ESTADO_TRANSICION else plan_fin,
            fecha_vaciado=l["vaciado"], cantidad_inicial=l["aves"],
            cantidad_actual=max(l["aves"] - muertas, 0), estado=estado, observaciones=l["obs"],
        )
        # El paso a producción lo hace el sistema solo (sin usuario).
        auditar(lote, admin_en(l["ingreso"]), momento(l["ingreso"], 9),
                finalizado_por=admin_en(l["vaciado"]) if l["vaciado"] else None,
                finalizado=momento(l["vaciado"], 15) if l["vaciado"] else None,
                editado=momento(plan_fin, 0, 5) if estado != Lote.ESTADO_TRANSICION else None)
        lotes[l["clave"]] = lote
    Compra.objects.bulk_create([c for c, _l, _p in compras_lote])
    Lote.objects.bulk_create(lotes.values())

    for l in plan.lotes:
        plan_fin = l["ingreso"] + dt.timedelta(days=DIAS_TRANSICION)
        escala = 0.9 + r.random() * 0.2
        planes.append(PlanTransicion(
            id_lote=lotes[l["clave"]],
            estado=PlanTransicion.ESTADO_FINALIZADO if plan_fin <= HOY else PlanTransicion.ESTADO_EN_CURSO,
            fecha_inicio=l["ingreso"], fecha_fin=plan_fin,
            **{
                f"{campo}_semana{i + 1}": dec(PLAN[clave][i] * (1 if clave == "luz" else escala))
                for clave, campo in (("agua", "agua"), ("alimento", "alimento"), ("luz", "horas_luz"))
                for i in range(4)
            },
        ))
    PlanTransicion.objects.bulk_create(planes)
    LineaCompra.objects.bulk_create([
        LineaCompra(id_compra=c, id_lote=lotes[l["clave"]], cantidad=dec(l["aves"]),
                    precio_unitario=dec(precio))
        for c, l, precio in compras_lote
    ])

    # Lotes comprados que todavía no se asignaron a un galpón.
    for aves, prov, hace, estado in LOTES_COMPRADOS:
        quien = admin_en(dia(hace))
        compra = Compra(
            id_proveedor=proveedores[prov], id_usuario=quien, categoria=Compra.CATEGORIA_LOTES,
            tipo=Compra.TIPO_CONTADO, fecha=dia(hace), estado=estado,
            observaciones=("Pollitas listas para el próximo ciclo."
                           if estado == Compra.ESTADO_FINALIZADA else "A confirmar fecha de entrega."),
        )
        auditar_movimiento(compra, quien, momento(dia(hace), 10), estado == Compra.ESTADO_FINALIZADA, r)
        Compra.objects.bulk_create([compra])  # bulk_create respeta la auditoría ya cargada
        LineaCompra.objects.create(
            id_compra=compra, cantidad=dec(aves),
            precio_unitario=dec(PRECIO_POLLITA_HOY * r.uniform(0.98, 1.03)),
        )

    # ---- Compras de materias primas --------------------------------------
    cabeceras = []
    for i, c in enumerate(plan.compras_mp):
        quien = admin_en(c["fecha"], i)
        compra = Compra(
            id_proveedor=proveedores[c["proveedor"]], id_usuario=quien,
            categoria=Compra.CATEGORIA_MATERIAS_PRIMAS, tipo=c["tipo"],
            fecha=c["fecha"], estado=c["estado"], observaciones=c["obs"],
        )
        auditar_movimiento(compra, quien, momento(c["fecha"], r.randint(9, 16), r.randint(0, 59)),
                           c["estado"] == Compra.ESTADO_FINALIZADA, r)
        cabeceras.append(compra)
    Compra.objects.bulk_create(cabeceras, batch_size=500)
    LineaCompra.objects.bulk_create([
        LineaCompra(id_compra=compra, id_materia_prima=mps[mp],
                    cantidad=dec(cantidad), precio_unitario=dec(precio))
        for compra, c in zip(cabeceras, plan.compras_mp)
        for mp, (cantidad, precio) in c["lineas"].items()
    ], batch_size=1000)

    # ---- Recolecciones ----------------------------------------------------
    cabeceras = []
    for rec in plan.recolecciones:
        quien = usuarios[personal.responsable(rec["galpon"], rec["fecha"])]
        cab = Recoleccion(
            id_galpon=galpones[rec["galpon"]], id_lote=lotes[rec["lote"]], id_usuario=quien,
            fecha=momento(rec["fecha"], *rec["hora"]), estado=rec["estado"], observaciones=rec["obs"],
        )
        auditar_movimiento(cab, quien, cab.fecha, rec["estado"] == Recoleccion.ESTADO_FINALIZADA, r)
        cabeceras.append(cab)
    Recoleccion.objects.bulk_create(cabeceras, batch_size=1000)
    LineaRecoleccion.objects.bulk_create([
        LineaRecoleccion(id_recoleccion=cab, id_galpon=galpones[rec["galpon"]],
                         id_producto=productos[k], cantidad=c)
        for cab, rec in zip(cabeceras, plan.recolecciones)
        for k, c in rec["cantidades"].items() if c > 0
    ], batch_size=2000)

    # ---- Entradas ---------------------------------------------------------
    cabeceras = []
    for e in plan.entradas:
        quien = usuarios[personal.responsable(e["galpon"], e["fecha"])]
        cab = Entrada(
            id_galpon=galpones[e["galpon"]], id_usuario=quien,
            fecha=momento(e["fecha"], *e["hora"]), estado=e["estado"], observaciones=e["obs"],
        )
        auditar_movimiento(cab, quien, cab.fecha, e["estado"] == Entrada.ESTADO_FINALIZADA, r)
        cabeceras.append(cab)
    Entrada.objects.bulk_create(cabeceras, batch_size=1000)
    LineaEntrada.objects.bulk_create([
        LineaEntrada(id_entrada=cab, id_materia_prima=mps[mp], cantidad=dec(q))
        for cab, e in zip(cabeceras, plan.entradas)
        for mp, q in e["lineas"].items()
    ], batch_size=2000)

    # ---- Descartes --------------------------------------------------------
    cabeceras = []
    for i, de in enumerate(plan.descartes):
        galpon = galpones[de["galpon"]] if de["galpon"] else None
        if de["galpon"]:
            quien = usuarios[personal.responsable(de["galpon"], de["fecha"])]
        else:
            quien = usuarios[personal.de_salida(de["fecha"], i)]
        cab = Descarte(
            categoria=de["categoria"], id_galpon=galpon, id_usuario=quien,
            fecha=momento(de["fecha"], *de["hora"]), estado=de["estado"], observaciones=de["obs"],
        )
        auditar_movimiento(cab, quien, cab.fecha, de["estado"] == Descarte.ESTADO_FINALIZADO, r)
        cabeceras.append(cab)
    Descarte.objects.bulk_create(cabeceras, batch_size=1000)
    LineaDescarte.objects.bulk_create([
        LineaDescarte(
            id_descarte=cab, id_galpon=cab.id_galpon, cantidad=dec(l["cantidad"]), motivo=l["motivo"],
            id_lote=lotes[l["lote"]] if "lote" in l else None,
            id_producto=productos[l["producto"]] if "producto" in l else None,
            id_materia_prima=mps[l["mp"]] if "mp" in l else None,
        )
        for cab, de in zip(cabeceras, plan.descartes)
        for l in de["lineas"]
    ], batch_size=2000)

    # ---- Salidas ----------------------------------------------------------
    cabeceras = []
    for i, s in enumerate(plan.salidas):
        quien = usuarios[personal.de_salida(s["fecha"], i)]
        cab = Salida(id_usuario=quien, fecha=momento(s["fecha"], *s["hora"]),
                     estado=s["estado"], observaciones=s["obs"])
        auditar_movimiento(cab, quien, cab.fecha, s["estado"] == Salida.ESTADO_FINALIZADA, r)
        cabeceras.append(cab)
    Salida.objects.bulk_create(cabeceras, batch_size=1000)
    LineaSalida.objects.bulk_create([
        LineaSalida(id_salida=cab, id_producto=productos[k], cantidad=q)
        for cab, s in zip(cabeceras, plan.salidas)
        for k, q in s["lineas"].items()
    ], batch_size=2000)

    return usuarios_creados, lotes


# ---------------------------------------------------------------------------
# Alertas
# ---------------------------------------------------------------------------

def preparar_alertas(plan, lotes):
    """
    Deja la tabla de alertas como si el sistema hubiera estado corriendo los
    tres años: las activas las genera el propio sistema con sus reglas, y las
    resueltas salen del historial simulado.
    """
    generar_alertas()
    tipos = {t.clave: t for t in TipoAlerta.objects.all()}
    nuevas = []
    for a in plan.alertas_historicas:
        tipo = tipos.get(a["tipo"])
        lote = lotes.get(a["lote"])
        if tipo is None or lote is None:
            continue
        descripcion = f"Lote {lote.codigo} · {lote.id_galpon.galpon} — {a['texto']}"
        nuevas.append(Alerta(
            id_lote=lote, id_tipo_alerta=tipo, descripcion=descripcion[:255],
            estado=Alerta.ESTADO_RESUELTA,
            fecha_generacion=a["generada"], fecha_resolucion=a["resuelta"],
        ))
    Alerta.objects.bulk_create(nuevas, batch_size=1000)
    return len(nuevas)


# ---------------------------------------------------------------------------
# Resumen
# ---------------------------------------------------------------------------

def resumen(plan, usuarios_creados, alertas_resueltas):
    print()
    print(f"Datos cargados ({plan.dias} días de historial, desde el {plan.inicio:%d/%m/%Y}):")
    filas = [
        ("Usuarios", Usuario), ("Galpones", Galpon), ("Lotes", Lote), ("Productos", Producto),
        ("Materias primas", MateriaPrima), ("Proveedores", Proveedor),
        ("Compras", Compra), ("Recolecciones", Recoleccion), ("Entradas", Entrada),
        ("Descartes", Descarte), ("Salidas", Salida), ("Alertas", Alerta),
    ]
    for nombre, modelo in filas:
        print(f"  {nombre:<18} {modelo.objects.count():>7}")
    lineas = (
        LineaCompra.objects.count() + LineaRecoleccion.objects.count()
        + LineaEntrada.objects.count() + LineaDescarte.objects.count()
        + LineaSalida.objects.count()
    )
    print(f"  {'Líneas de detalle':<18} {lineas:>7}")
    print()
    por_estado = {e: Lote.objects.filter(estado=e).count() for e, _ in Lote.ESTADO_CHOICES}
    print("  Lotes por etapa:  " + "   ".join(
        f"{dict(Lote.ESTADO_CHOICES)[e]}: {n}" for e, n in por_estado.items()
    ))
    pendientes = LineaCompra.objects.filter(
        id_compra__categoria=Compra.CATEGORIA_LOTES,
        id_compra__estado=Compra.ESTADO_FINALIZADA, id_lote__isnull=True,
    ).count()
    print(f"  Lotes comprados sin asignar a un galpón: {pendientes}")
    activas = Alerta.objects.filter(estado=Alerta.ESTADO_PENDIENTE)
    print(f"  Alertas activas: {activas.count()} (y {alertas_resueltas} resueltas en el historial)")
    for a in activas.select_related("id_tipo_alerta", "id_lote"):
        print(f"    - {a.id_tipo_alerta.nombre}: {a.descripcion}")
    bajo_minimo = sum(
        1 for mp in MateriaPrima.objects.all()
        if mp.estado == "A" and _stock_mp(mp) < mp.stock_minimo
    )
    print(f"  Materias primas por debajo del stock mínimo: {bajo_minimo}")
    print()
    print(f"Usuarios de prueba (clave: {PASSWORD}):")
    for usuario, nombre, apellido, _dni, rol, estado, _alta, _baja in USUARIOS:
        marca = "" if estado == "A" else "  (dado de baja)"
        print(f"  {usuario:<22} {dict(Usuario.ROL_CHOICES)[rol]:<14} {nombre} {apellido}{marca}")
    if not usuarios_creados:
        print("  (ya existían; no se modificaron)")


def _stock_mp(mp):
    """Stock actual de una materia prima, con la misma fórmula que la API."""
    from descartes.stock import stock_actual_materia_prima

    return stock_actual_materia_prima(mp)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(
        description="Carga tres años de datos en la base de AviGest."
    )
    ap.add_argument("--limpiar", action="store_true",
                    help="borra antes los datos de negocio (los usuarios no se tocan)")
    ap.add_argument("--si", action="store_true", help="no pedir confirmación")
    ap.add_argument("--dias", type=int, default=DIAS_POR_DEFECTO,
                    help=f"días de historial (365 a 1500, por defecto {DIAS_POR_DEFECTO})")
    ap.add_argument("--semilla", type=int, default=2026, help="semilla de los números al azar")
    args = ap.parse_args()

    if not 365 <= args.dias <= 1500:
        ap.error("--dias tiene que estar entre 365 y 1500")

    if hay_datos() and not args.limpiar:
        print("La base ya tiene datos. Para borrarlos y volver a cargar usá:"
              "  py poblar_datos_v4.py --limpiar")
        sys.exit(1)
    if args.limpiar and hay_datos() and not args.si:
        resp = input(
            "Se van a BORRAR galpones, lotes, productos, materias primas, proveedores, compras,\n"
            "recolecciones, entradas, descartes, salidas y alertas. Los usuarios no se tocan.\n"
            "Escribí 'si' para continuar: "
        )
        if resp.strip().lower() not in ("si", "sí", "s"):
            print("Cancelado.")
            sys.exit(0)

    print(f"Simulando la granja día por día ({args.dias} días)...")
    plan = Plan(args.dias, args.semilla)
    plan.construir()
    print(f"Escribiendo {len(plan.lotes)} lotes, {len(plan.recolecciones)} recolecciones, "
          f"{len(plan.entradas)} entradas, {len(plan.descartes)} descartes, "
          f"{len(plan.salidas)} salidas y {len(plan.compras_mp)} compras de materias primas...")
    with transaction.atomic():
        if args.limpiar:
            limpiar()
        usuarios_creados, lotes = escribir(plan)
        alertas_resueltas = preparar_alertas(plan, lotes)
    resumen(plan, usuarios_creados, alertas_resueltas)


if __name__ == "__main__":
    main()
