const {test, expect} = require("@playwright/test");

// Iniciar app.py por separado. Las únicas respuestas de supermercados son fixtures.
const baseURL = process.env.BASE_URL || "http://127.0.0.1:8000";
const name = "Yerba de prueba · 1 kg";
const longSecond = "COMPRA 2, LLEVA LA 2DA UNIDAD CON 70% DE DESCUENTO";

// En el teléfono el changuito se abre desde la barra inferior; desde 960 px el
// panel ya está visible al costado.
async function openBasket(page, width) {
  if (width < 960) await page.locator("#basket-bar").click();
}

// Una promo llega normalizada del backend: el chip usa `short` y el texto
// completo queda solo en el detalle de cada chip.
function promo(short, kind, extra = {}) {
  return {
    label: extra.label || short, kind, percent: extra.percent ?? null,
    n: extra.n ?? null, m: extra.m ?? null, short,
    until: extra.until ?? null, expires: extra.until ?? null, weekDays: extra.weekDays || [],
    price: extra.price ?? null, group: extra.group ?? 1, limit: extra.limit ?? null,
    estimated: extra.price == null, card: false,
  };
}

// La tienda publica el precio por kg, litro o unidad en `unit` (centavos), o
// null cuando no se puede verificar.
function offer(store, id, price, promos = [], ean = "07790000000003", unit = null) {
  return {store, id, seller: "1", price, name, ean, unit,
    image: null, promos, link: "https://example.invalid/producto"};
}

function deal(store, id, productName, price, promos, ean, unit = null) {
  return {store, id, seller: "1", price, name: productName, ean, unit,
    image: null, promos, link: "https://example.invalid/" + id};
}

const perKilo = price => ({price, label: "kg"});

const second = promo("2da al 70%", "second", {
  label: longSecond, percent: 70, price: 1560000, group: 2,
  until: Date.parse("2026-12-20T23:59:59-03:00"), weekDays: [1, 3],
});
const direct = promo("-15%", "direct", {label: "15% de descuento en la unidad", percent: 15});
const nxm = promo("3×2", "nxm", {label: "3x2 en seleccionados de la tienda", n: 3, m: 2});

const feed = (page = 0) => ({stores: [{
  store: "Monarca", page, hasMore: page === 0,
  counts: {direct: 1, second: 1, nxm: 1, other: 0},
  categories: [{name: "Almacén", products: page === 0 ? [
    deal("Monarca", "301", "Yerba segunda unidad", 1200000, [second], "07790000000031", perKilo(400000)),
    deal("Monarca", "302", "Fideos con descuento", 800000, [direct], "07790000000032"),
    deal("Monarca", "303", "Gaseosa 3×2", 300000, [nxm], "07790000000033"),
    deal("Monarca", "304", "Shampoo en oferta", 500000, [
      promo("-15%", "direct", {label: "Con Tarjeta Carrefour 15% de descuento", percent: 15}),
    ], "07790000000034"),
  ] : [
    deal("Monarca", "305", "Arroz página dos", 500000, [direct], "07790000000035"),
  ]}],
}]});

test.use({baseURL, channel: process.env.PLAYWRIGHT_CHANNEL || undefined, locale: "es-AR", timezoneId: "America/Argentina/Buenos_Aires"});

for (const {width, height} of [{width: 360, height: 740}, {width: 1280, height: 800}]) {
  test.describe(`Compra a ${width} px`, () => {
    test.use({viewport: {width, height}});

    test("busca, compara promos, ajusta cantidades, cotiza y conserva la lista", async ({page}) => {
      const errors = [];
      page.on("pageerror", error => errors.push(error.message));
      page.on("console", message => {
        if (message.type() === "error") errors.push(message.text());
      });
      await page.route("**/api/search?*", route => route.fulfill({json: {
        products: [
          // Distinto tamaño por tienda: Monarca conviene por kilo y Carrefour por
          // paquete, que es lo que el precio por unidad agrega a la comparación.
          offer("Monarca", "101", 1200000, [second], "07790000000003", perKilo(400000)),
          offer("Carrefour", "202", 1100000, [direct], "07790000000003", perKilo(1100000)),
        ],
        errors: [],
      }}));
      let quoteRequest;
      await page.route("**/api/quote", route => {
        quoteRequest = route.request().postDataJSON();
        return route.fulfill({json: {available: true, shipping: 200000, starts: null,
          pickup: {price: 0, starts: null, name: "Carrefour Maxi Tandil"},
          lines: quoteRequest.items.map(item => ({total: 1100000 * item.quantity, discount: false}))}});
      });

      await page.goto("/");
      if (width < 960) await expect(page.locator("#basket-bar")).toBeVisible();
      else await expect(page.locator("#compra")).toBeVisible();
      await expect(page.locator("#query")).toHaveAttribute("enterkeyhint", "search");
      await page.getByRole("button", {name: "Buscar yerba", exact: true}).click();

      await expect(page.locator("#results article")).toHaveCount(1); // Un mismo código en dos tiendas.
      const resultsPanel = page.locator("#results");
      const basketPanel = page.locator("#compra");
      const monarca = page.locator('#results [data-store="Monarca"]');
      const carrefour = page.locator('#results [data-store="Carrefour"]');
      // Chip corto, nunca el texto largo de la promo.
      await expect(monarca.getByText("2da al 70%", {exact: true})).toBeVisible();
      await expect(page.getByText(longSecond, {exact: true})).toBeHidden();
      await expect(monarca).toContainText("hasta 20/12");
      await expect(carrefour.getByText("-15%", {exact: true})).toBeVisible();
      // Precio efectivo de la segunda unidad calculado con priceFor.
      await expect(monarca).toContainText("2 por");
      await expect(monarca).toContainText("15.600,00");
      await expect(monarca).toContainText("7.800,00");
      // La tienda más barata se distingue y muestra la diferencia.
      await expect(carrefour.locator(".cheapest")).toContainText("Más barato");
      await expect(carrefour.locator(".cheapest")).toContainText("1.000,00");
      // Precio por kilo debajo de cada precio; solo se marca la mejor oferta por
      // unidad cuando las dos hablan de la misma medida.
      await expect(monarca).toContainText("4.000 / kg");
      await expect(carrefour).toContainText("11.000 / kg");
      await expect(monarca.locator(".unit-tag")).toHaveText("Más barato por kg");
      await expect(carrefour.locator(".unit-tag")).toHaveCount(0);

      await resultsPanel.getByRole("button", {name: "Agregar " + name, exact: true}).press("Enter");
      // El changuito guarda las dos tiendas: con una unidad gana Carrefour.
      await expect(page.locator("#total")).toContainText("11.000,00");
      await expect(resultsPanel.getByRole("button", {name: "Sumar una unidad de " + name})).toBeVisible();
      await resultsPanel.getByRole("button", {name: "Sumar una unidad de " + name}).press("Enter");
      await expect(page.locator("#bar-count")).toHaveText("2");
      await expect(monarca.locator(".cheapest")).toContainText("Más barato");
      await expect(monarca.locator(".cheapest")).toContainText("3.200,00");

      await openBasket(page, width);
      await expect(page.locator("#compra")).toBeVisible();
      await expect(page.locator("#compra")).toContainText("Qué comprar en Monarca");
      await expect(page.locator("#total")).toContainText("15.600,00");
      await expect(page.locator("#bar-total")).toContainText("15.600,00");
      // El precio por unidad también acompaña a cada línea de la compra.
      await expect(page.locator('#lists [data-store="Monarca"]')).toContainText("4.000 / kg");

      // Se vuelve a una unidad: Monarca sigue sin envío y Carrefour se cotiza.
      await basketPanel.getByRole("button", {name: "Quitar una unidad de " + name}).press("Enter");
      await page.locator("#basket-delivery summary").click();
      const quote = page.getByRole("button", {name: "Calcular costo con envío"});
      await expect(quote).toBeEnabled();
      await quote.click();
      const chosen = page.locator("#scenarios .plan-options [aria-pressed=true]");
      expect(quoteRequest).toEqual({postalCode: "7000", items: [{id: "202", seller: "1", quantity: 1}]});
      // Con el retiro sin cargo, Carrefour pasa a ser la alternativa más barata.
      await expect(chosen).toContainText("Todo en Carrefour");
      await expect(page.locator("#basket-label")).toHaveText("Costo final estimado");
      await expect(page.locator("#total")).toContainText("11.000,00");
      await expect(page.locator("#scenarios")).toContainText("Retirás en Carrefour Maxi Tandil");
      await expect(page.locator("#scenarios")).toContainText("ahorrás");
      await expect(page.locator("#scenarios")).toContainText("2.000,00");
      const mode = page.getByRole("group", {name: "Forma de entrega"});
      await expect(mode.getByRole("button", {name: "Retiro en tienda"})).toHaveAttribute("aria-pressed", "true");
      // Elegir envío a domicilio sube el costo final y conserva el ahorro a la vista.
      await mode.getByRole("button", {name: "Envío a domicilio"}).click();
      await expect(mode.getByRole("button", {name: "Envío a domicilio"})).toHaveAttribute("aria-pressed", "true");
      await expect(page.locator("#scenarios")).toContainText("Envío estimado");
      await expect(page.locator("#total")).toContainText("13.000,00");
      await mode.getByRole("button", {name: "Retiro en tienda"}).click();
      await expect(page.locator("#total")).toContainText("11.000,00");
      // Monarca no cotiza retiro: su desglose queda como hoy, sin el selector.
      await page.getByRole("button", {name: /Todo en Monarca/}).click();
      await expect(page.locator("#total")).toContainText("12.000,00");
      await expect(page.getByRole("group", {name: "Forma de entrega"})).toHaveCount(0);
      await page.getByRole("button", {name: /Todo en Carrefour/}).click();
      await expect(page.locator("#total")).toContainText("11.000,00");
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

      await page.reload();
      await expect(page.locator("#bar-count")).toHaveText("1");
      await expect(page.locator("#total")).toContainText("11.000,00"); // Subtotal guardado, no cotización vencida.
      await openBasket(page, width);
      await basketPanel.getByRole("button", {name: "Quitar una unidad de " + name}).press("Enter");
      await expect(page.locator("#compra")).toBeFocused();
      await expect(page.locator("#quote")).toBeDisabled();
      expect(errors).toEqual([]);
    });

    test("lista las promos con filtros, agrega al changuito y pagina", async ({page}) => {
      const errors = [];
      page.on("pageerror", error => errors.push(error.message));
      const pages = [];
      await page.route("**/api/promotions?*", route => {
        const url = new URL(route.request().url());
        pages.push(Object.fromEntries(url.searchParams));
        return route.fulfill({json: feed(Number(url.searchParams.get("page") || 0))});
      });

      await page.goto("/");
      await page.getByRole("tab", {name: "Promos"}).click();
      await expect(page.locator("#panel-promos")).toBeVisible();
      await expect(page.locator("#promotion-list .deal")).toHaveCount(3);
      await expect(page.getByText("2da al 70%", {exact: true})).toBeVisible();
      await expect(page.locator("#promotion-list .deal").filter({hasText: "Yerba segunda unidad"}))
        .toContainText("4.000 / kg");
      // Sin precio por unidad publicado no se agrega nada a la oferta.
      await expect(page.locator("#promotion-list .deal").filter({hasText: "Fideos con descuento"}).locator(".deal-unit"))
        .toHaveCount(0);
      await expect(page.getByText("Con Tarjeta Carrefour 15% de descuento", {exact: true})).toHaveCount(0);
      // Una oferta que solo trae un beneficio bancario no se lista como oferta.
      await expect(page.getByText("Shampoo en oferta", {exact: true})).toHaveCount(0);
      expect(await page.locator("#promotion-list .chip").count()).toBe(3);

      await page.getByRole("button", {name: "Descuento directo"}).click();
      await expect(page.locator("#promotion-list .deal")).toHaveCount(1);
      await page.getByRole("button", {name: "2da unidad"}).click();
      await expect(page.locator("#promotion-list .deal")).toHaveCount(1);

      await page.locator("#promotion-list").getByRole("button", {name: "Agregar Yerba segunda unidad", exact: true}).click();
      await expect(page.locator("#bar-count")).toHaveText("1");

      await page.getByRole("button", {name: "Todas"}).click();
      await page.getByRole("button", {name: "Ver más ofertas"}).click();
      await expect(page.getByText("Arroz página dos")).toBeVisible();
      await expect(page.getByRole("button", {name: "Ver más ofertas"})).toBeHidden();
      expect(pages.map(entry => entry.page)).toEqual(["0", "1"]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      expect(errors).toEqual([]);
    });

    test("muestra el error de promos y reintenta", async ({page}) => {
      let attempts = 0;
      await page.route("**/api/promotions?*", route => {
        attempts += 1;
        if (attempts === 1) return route.fulfill({status: 500, json: {error: "Sin datos"}});
        return route.fulfill({json: feed(0)});
      });
      await page.goto("/");
      await page.getByRole("tab", {name: "Promos"}).click();
      await expect(page.locator("#promotion-status")).toContainText("No pudimos cargar las ofertas");
      await page.getByRole("button", {name: "Reintentar"}).click();
      await expect(page.locator("#promotion-list .deal")).toHaveCount(3);
      expect(attempts).toBe(2);
    });
  });
}
