# Cambios

## 2026-12-14 · Precio por kilo y retiro en Carrefour

- **Precio por unidad:** cada fila de supermercado muestra el precio por kilo, litro o unidad debajo del precio («$ 4.998 / kg») cuando la tienda lo publica, y la oferta que conviene por unidad cuando las dos son comparables lleva **Más barato por kg** (o por litro, o por unidad). Si la tienda no informa el precio por unidad, no se muestra ni se estima. El dato también acompaña a las ofertas de la pestaña **Promos** y a cada línea de **Tu compra**.
- **Retiro en Carrefour:** la cotización de Carrefour incluye el retiro sin cargo en el Maxi Tandil. El desglose ofrece **Envío a domicilio** o **Retiro en tienda** con un selector (`aria-pressed`), arranca en la opción más barata del día, muestra el ahorro («Retirás en Carrefour Maxi Tandil · ahorrás $ 3.990,00») y recalcula envío y costo final sin volver a cotizar. En un reparto mixto el retiro aplica solo a la parte de Carrefour y el texto lo aclara; si Carrefour no cotiza retiro para todo el carrito, el desglose queda como antes.

**Verificación:** `tests/compra.spec.cjs` pasa a 360×740 y 1280×800, con fixtures que traen `unit` y `pickup` (precio por unidad visible y marcado del mejor, precio por unidad en promos y en la compra, retiro por defecto cuando es más barato, cambio a envío y vuelta, ahorro visible, reparto sin retiro, sin desborde horizontal). Revisión visual con datos reales a 360 px: cinco unidades de yerba, cotización de Carrefour con retiro gratis a $ 0 frente a $ 3.990 del envío, sin errores de consola.

## 2026-12-13 · Promos claras y rediseño móvil

La interfaz se rehizo pensando primero en el teléfono (360–430 px) y después en escritorio.

- **Resultados compactos:** foto, nombre y una fila por supermercado con precio, chip corto de la promo y precio efectivo calculado con la misma función que la compra («2 por $… · c/u $…»). La tienda más barata lleva la etiqueta **Más barato** con la diferencia por unidad.
- **Cantidad en la tarjeta:** cada resultado tiene su − / +; no hace falta ir al changuito para cambiar unidades. El foco de teclado se conserva al sumar o quitar.
- **Changuito siempre a mano:** en el teléfono se abre como hoja inferior desde la barra «Tu compra · N · $total»; agrupa por supermercado («Qué comprar en Monarca / Carrefour»), muestra el total de cada uno, permite copiar la lista y deja el envío como paso aparte y plegado.
- **Pestaña Promos:** las ofertas dejan de ser un acordeón escondido. Se listan con filtros por tipo, selector de tienda, esqueleto de carga, **Ver más** y **Agregar** directo al changuito.
- **Promos sin texto largo:** solo se ve el chip normalizado (`-20%`, `2da al 70%`, `3×2`, `hasta dd/mm`, `lun/mié`); el texto original del catálogo queda dentro del detalle de cada chip. Las promociones de tarjetas y bancos se filtran también del lado del navegador.
- **Móvil:** sin desborde horizontal de 320 a 430 px, objetivos táctiles de 44 px, buscador de 16 px con `enterkeyhint`, `viewport-fit=cover` y `safe-area-inset` en la barra inferior, `prefers-reduced-motion` respetado y `theme-color` actualizado.
- **Bugs corregidos:** las promos que llegaban como objetos se mostraban como `[object Object]` y rompían el detalle; los productos de la lista de ofertas no se podían agregar; las imágenes de las ofertas no se veían (quedaban apiladas debajo del ícono y recortadas); el estado de la búsqueda anterior quedaba visible; la cotización llamaba «Compra repartida» a un reparto que era todo de una sola tienda.

**Verificación:** `tests/compra.spec.cjs` pasa a 360×740 y 1280×800 (búsqueda, chips de segunda unidad, precio efectivo, tienda más barata, cantidades, hoja del changuito, cotización, persistencia, filtros y paginación de promos, estado de error y reintento, sin desborde horizontal). Revisión visual con datos reales en el navegador a 320, 360, 430 y 1280 px, sin errores de consola.

## 2026-11-24 · Tipografía

Los títulos y la marca usan [Bricolage Grotesque](https://github.com/google/fonts/tree/main/ofl/bricolagegrotesque) en lugar de Georgia. «Tandil» conserva el verde claro y deja de ir en cursiva. Los párrafos, formularios y precios usan la tipografía del sistema. La fuente se sirve localmente, sin solicitudes a terceros, con [licencia SIL Open Font License](../public/fonts/OFL-bricolage-grotesque.txt).

Se verificó que la fuente cargue en Chrome de 320 a 1440 px y que el título no choque con la ilustración. Las capturas muestran la versión con la tipografía actual.

## 2026-11-24 · Búsqueda, changuito y cotización

Revisión del comparador original con Impeccable. Se mantienen el verde y el crema, los títulos serif, el español rioplatense y la lógica de precios. No se agregan dependencias al sitio.

| En la versión anterior | Qué cambió |
| --- | --- |
| Antes de buscar, «Productos» dejaba casi toda la columna vacía; el changuito repetía un total de cero y dos subtotales de cero. | Se puede empezar con una búsqueda escrita o sugerida. El changuito vacío muestra un único subtotal, explica cómo seguir y habilita la cotización cuando hay productos. |
| El lector tenía que separar mentalmente el comercio, el importe y las promos de cada resultado. | Los nombres e importes ocupan posiciones consistentes. Si falta la foto, se muestra un ícono neutral en vez de una imagen rota. |
| En el teléfono, después de una búsqueda larga había que atravesar todo el catálogo para volver a la compra. | La cabecera mantiene a mano el acceso al changuito y muestra cuántas unidades tiene. |
| El foco del teclado se perdía al ajustar cantidades o cambiar de alternativa. | Los controles conservan el foco. El desglose distingue la alternativa elegida del menor costo cotizado, incluso si hay empate. |

La ilustración de la canasta y los íconos son originales y se sirven localmente. El fondo crema, señalado por el detector de Impeccable como un patrón frecuente, se conserva deliberadamente: forma parte de la identidad anterior.

**Evidencia visual:** [antes en escritorio](capturas/escritorio-antes.png), [ahora en escritorio](capturas/escritorio.png) y [ahora en móvil](capturas/movil.png). Las capturas muestran el estado inicial, sin datos ficticios de precios.

**Verificación:** recorrido en Chrome a 320, 390, 820 y 1440 px con respuestas controladas para ambos supermercados: búsqueda múltiple, consulta parcial y sin resultados, cantidad, persistencia, beneficios, alternativas y copia de la lista. Se revisaron el foco de teclado y el desborde horizontal. axe-core no detectó infracciones en los estados vacío y cotizado evaluados en móvil y escritorio; esto no reemplaza una auditoría manual con tecnologías de asistencia. Se comprobó por separado que una búsqueda real de «yerba» desde el servidor local devolviera resultados de ambas tiendas; no se realizó una compra ni se certificaron precios o stock.
