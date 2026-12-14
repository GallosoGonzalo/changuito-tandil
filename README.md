# Changuito Tandil

Comparador de Monarca y Carrefour. Buscá uno o varios productos separados por comas, elegí una presentación y ajustá las cantidades. Se compara el mismo producto cuando ambas tiendas devuelven el mismo código de barras. La compra se confirma manualmente en cada tienda.

## Cómo abrirlo

1. Cloná este repositorio o descomprimí el ZIP.
2. En la carpeta `changuito-tandil`, ejecutá `python3 app.py`.
3. Abrí http://localhost:8000.

Requiere Python 3.10 o superior e internet. Si querés abrirlo desde el celular en tu red local, iniciá `python3 app.py --host 0.0.0.0` y abrí `http://IP-DE-TU-PC:8000` desde el celular conectado al mismo Wi-Fi. Para copiar la lista desde otra máquina, el navegador puede exigir HTTPS.

## Cómo comparar

1. Escribí hasta seis búsquedas separadas por comas o tocá un ejemplo (**Yerba**, **Leche**, **Detergente**, **Cerveza**) para consultar el catálogo. Las sugerencias no son precios de muestra.
2. Cada resultado es una tarjeta compacta con la foto, el nombre y una fila por supermercado con el precio, el chip de la promo y, si hay una promo calculable, el precio efectivo («2 por $… · c/u $…»). Debajo del precio se ve el precio por kilo, litro o unidad cuando la tienda lo publica («$ 4.998 / kg»), y la oferta que conviene por unidad cuando es comparable lleva **Más barato por kg**. La tienda más barata queda marcada con **Más barato** y la diferencia por unidad.
3. Sumá o quitá unidades con el **− / +** de la tarjeta. **Tu compra** queda en la barra inferior del teléfono (en escritorio, al costado): abrila para ver **Qué comprar en Monarca** y **Qué comprar en Carrefour** con el total de cada súper y el botón para copiar la lista.
4. El envío es un paso aparte, dentro de **Envío y costo final**. Elegí el día y **Calcular costo con envío**: el subtotal del catálogo no es el importe final. Cambiá de alternativa para ver su desglose. Cuando Carrefour cotiza retiro en el Maxi Tandil, el desglose ofrece **Envío a domicilio** o **Retiro en tienda**, arranca en la opción más barata, muestra el ahorro frente al envío y recalcula el total; en un reparto mixto el retiro es solo para los productos de Carrefour. Los cupones personales y beneficios bancarios no se incluyen en el cálculo.

La pestaña **Promos** lista todas las ofertas de ambas tiendas con filtros por tipo (Todas · 2da unidad · Descuento directo · NxM), selector de supermercado, **Ver más** y un botón **Agregar** en cada oferta.

[Capturas de la versión anterior](docs/capturas/escritorio.png) ([móvil](docs/capturas/movil.png)) · [Cambios y verificación](docs/CHANGELOG.md)

## Precios, envío y promociones

- Agregá productos, abrí **Envío y costo final** y tocá **Calcular costo con envío**. El código postal inicial es 7000. Carrefour se cotiza por SKU, vendedor y cantidad para ese código postal. La cotización usa el total por producto de la simulación y el precio de una franja de entrega común. Si no hay una franja con precio verificable o falta stock, esa opción queda fuera. Se usa el mínimo de compra publicado de $10.000 para la app Carrefour. Para Monarca se toma el envío bonificado publicado para Tandil.
- Monarca calcula descuentos directos, segunda unidad y 3×2 cuando la API informa los datos necesarios. Carrefour muestra los descuentos incluidos por la simulación. Las promos informadas por catálogo se muestran como referencia.
- Cada promo de la búsqueda llega normalizada como una etiqueta corta (`-20%`, `2da al 70%`, `3×2`) con su tipo (`direct`, `second`, `nxm`, `other`), el porcentaje y, cuando el catálogo lo confirma, el precio promocional y su vigencia. Las promociones bancarias y de tarjetas (por ejemplo «Tarjeta Carrefour 15%») se excluyen porque la compra es online, y las campañas genéricas («Hasta 35% off en productos seleccionados…») no se muestran porque no prueban que apliquen a ese producto.
- Cada producto trae además su precio por kilo, litro o unidad en `unit` (`{"price": 499800, "label": "kg"}`), con el importe en centavos y la etiqueta `kg`, `L` o `un`. Monarca lo publica como `priceByUnity` (en pesos) junto a un `referenceUnit` de «1 kg», «1 lts» o «1 uds»; Carrefour lo publica como `pricePerUnit` con la leyenda de conversión («1 K.» para kilo, «1 L.» o «CENT. CUB.- A 1 L.» para litro). Si la tienda no informa el precio por unidad, falta la leyenda, la leyenda no es de peso ni de volumen («1 U.», «100 G.», «1 mts», «100 ml») o el importe no es plausible para un envase de 10 g a 10 kg, `unit` es `null`: no se estima. Con eso la comparación marca qué oferta conviene por kilo o litro cuando ambas son comparables.
- La cotización de Carrefour también devuelve `pickup` (`{"price": 0, "starts": ..., "name": "Carrefour Maxi Tandil"}`) tomado de las franjas `pickup-in-point` de la simulación: el retiro en el hipermercado de Tandil (Drive 0057PR, a 2 km) sale sin cargo frente a los $3.990 del envío a domicilio. Se elige la franja más barata que comparten todos los productos del carrito, con la misma regla que el envío; si ningún punto de retiro cubre todo el carrito, `pickup` es `null`. No hace falta mandar coordenadas: la simulación ya devuelve el punto para el código postal 7000.
- La sección **Promos** es independiente de la búsqueda: se arma con el catálogo de cada tienda, se queda solo con los productos que tienen descuento directo, segunda unidad o NxM, ordena primero las ofertas de segunda unidad y NxM, y se pagina de a 60 productos por tienda. Abrí el enlace del producto para confirmar condiciones y vigencia en la tienda.
- Para Monarca la sección ya no recorre el catálogo completo: consulta `hasPromotion=true`, que devuelve solo los productos en oferta (unos 700 hoy, de a 100 por página, el máximo que acepta la tienda) y lee todas las páginas en paralelo dentro del mismo presupuesto de tiempo. La forma de la respuesta no cambia (mismas secciones por tienda, mismos contadores, mismo orden y misma paginación de a 60). Carrefour sigue usando las búsquedas por tipo de oferta.
- El precio de catálogo y el de la cotización pueden no coincidir: el catálogo publica el precio de lista y la simulación aplica la promoción vigente al confirmar. Ejemplo verificado con yerba Taragüi de 1 kg (SKU 34979): el catálogo informa $5.700 y la simulación 1 unidad a $5.300 y 2 unidades a $7.950 (2do al 50%). La cotización manda: el subtotal del catálogo, y la estimación de segunda unidad que se calcula con él, son solo una referencia para comparar tiendas.
- Podés elegir un día futuro para comparar promociones por producto con los precios y el envío cotizados hoy; la cotización no aplica beneficios bancarios. La app compara hasta cuatro repartos, incluyendo todo en un supermercado cuando hay oferta para todos los productos. El resultado es la mejor alternativa de las cotizadas.
- La lista se guarda en el navegador. Volvé a buscar para actualizar los precios de catálogo y cotizá antes de comprar. Confirmá la disponibilidad, el envío y las promociones en la app de cada supermercado.

## Pruebas del backend

Las pruebas de normalización de promos y de los endpoints usan solo la biblioteca estándar y no necesitan red:

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

## Prueba de interfaz (opcional)

Con el servidor local iniciado, la [prueba de compra](tests/compra.spec.cjs) recorre búsqueda, promos, cantidades, cotización y persistencia a 360 y 1280 px. Intercepta las respuestas de las tiendas para que el resultado no dependa del precio del día. No hace falta instalar Node ni Playwright para usar la aplicación.

Para probarla en macOS o Linux con Node/npm y Google Chrome ya instalados, ejecutá desde la raíz:

```sh
QA=$(mktemp -d)
npm install --prefix "$QA" @playwright/test@1.63.0
NODE_PATH="$QA/node_modules" PLAYWRIGHT_CHANNEL=chrome BASE_URL=http://127.0.0.1:8000 \
  "$QA/node_modules/.bin/playwright" test tests/compra.spec.cjs --output="$QA/results" --workers=1
```

Si usás Chromium de Playwright en lugar de Chrome, ejecutá `"$QA/node_modules/.bin/playwright" install chromium` y omití `PLAYWRIGHT_CHANNEL=chrome`.

## Vercel

Desde la carpeta del proyecto, ejecutá `npx vercel login` y después `npx vercel --prod`. También podés importar un repositorio que contenga estos archivos desde el panel de Vercel. La interfaz se sirve desde `public/` y las tiendas se consultan mediante las funciones `/api/search`, `/api/promotions` y `/api/quote`. Las respuestas de búsqueda y promociones se cachean en el CDN (2 y 10 minutos), y la cotización nunca se cachea porque depende del checkout del momento. No requiere credenciales de los supermercados ni variables de entorno.
