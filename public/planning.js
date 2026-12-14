"use strict";

const quoteButton = find("#quote");
const quoteStatus = find("#quote-status");
const purchaseDate = find("#purchase-date");
const tandilDate = new Intl.DateTimeFormat("sv-SE", {timeZone: "America/Argentina/Buenos_Aires", dateStyle: "short"});
const today = () => tandilDate.format(new Date());
purchaseDate.value = today();
purchaseDate.min = today();

function displayDate(iso) {
  return iso.split("-").reverse().join("/");
}

function summarize(lines, shipping) {
  const products = lines.reduce((sum, line) => sum + line.total, 0);
  const pay = products + shipping;
  return {pay, refund: 0, net: pay};
}

function cartCandidates(date) {
  const entries = [...basket];
  const at = date === today() ? Date.now() : Date.parse(date + "T12:00:00-03:00");
  const split = entries.flatMap(([key, item]) =>
    allocation(item.offers, item.quantity, at).map((line) => ({...line, key})));
  const asStore = (key, item, store) => {
    const product = item.offers.find((offer) => offer.store === store);
    return product ? {key, product, quantity: item.quantity, ...priceFor(product, item.quantity, at)} : null;
  };
  // When the cheapest split lands in a single store, name it after that store:
  // "Compra repartida" would be misleading and duplicates "Todo en ...".
  const splitStore = split.length && split.every((line) => line.product.store === split[0].product.store)
    ? split[0].product.store : null;
  const plans = [
    {name: splitStore ? "Todo en " + splitStore : "Compra repartida", lines: split},
    ...stores.map((store) => ({
      name: "Todo en " + store,
      lines: entries.map(([key, item]) => asStore(key, item, store)),
    })),
  ].filter(({lines}) => lines.every(Boolean));
  const alternative = entries.flatMap(([key, item]) => stores.map((store) => {
    const line = asStore(key, item, store);
    if (!line || item.offers.length < 2) return null;
    const lines = split.filter((entry) => entry.key !== key).concat(line);
    return {name: "Reparto alternativo", lines, net: summarize(lines, 0).net};
  })).filter(Boolean).sort((a, b) => a.net - b.net);
  const seen = new Set();
  return [...plans, ...alternative].filter(({lines}) => {
    if (!lines.every(Boolean)) return false;
    const key = JSON.stringify(lines.map((line) => [line.product.store, line.product.id, line.quantity]).sort());
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).slice(0, 4);
}

async function quotePlan(plan, postalCode, date, quoteCache) {
  const lines = plan.lines.map((line) => ({...line}));
  const carrefour = lines.filter((line) => line.product.store === "Carrefour");
  let shipping = 0;
  let deliveryDate = null;
  let pickup = null;
  if (carrefour.length) {
    const items = carrefour.map((line) => ({
      id: line.product.id, seller: line.product.seller ?? "1", quantity: line.quantity,
    }));
    const key = JSON.stringify(items);
    if (!quoteCache.has(key)) {
      quoteCache.set(key, fetch("/api/quote", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({items, postalCode}), signal: AbortSignal.timeout(22000),
      }).then(async (response) => {
        if (!response.ok) return null;
        return response.json();
      }).catch(() => null));
    }
    const quote = await quoteCache.get(key);
    if (!quote?.available || quote.shipping === null || quote.lines?.length !== carrefour.length) return null;
    shipping = quote.shipping;
    deliveryDate = quote.starts;
    // El retiro se cotiza junto al envío; si no hay punto para todo el carrito, es null.
    pickup = quote.pickup && Number.isInteger(quote.pickup.price) ? quote.pickup : null;
    for (const [index, line] of carrefour.entries()) {
      line.total = quote.lines[index].total;
      line.promo = quote.lines[index].discount ? "Descuento incluido en cotización" : null;
    }
    const subtotal = carrefour.reduce((sum, line) => sum + line.total, 0);
    if (subtotal < 1000000) return null;
  }
  // Arranca en la entrega más barata; sin retiro cotizado queda el envío de siempre.
  const mode = pickup && pickup.price < shipping ? "pickup" : "delivery";
  const fee = mode === "pickup" ? pickup.price : shipping;
  const products = lines.reduce((sum, line) => sum + line.total, 0);
  return {...plan, lines, shipping, deliveryDate, pickup, mode, net: products + fee};
}

// El retiro reemplaza al envío de Carrefour; el resto del reparto no cambia.
function planFee(plan) {
  return plan.mode === "pickup" && plan.pickup ? plan.pickup.price : plan.shipping;
}

function planNet(plan) {
  return plan.lines.reduce((sum, line) => sum + line.total, 0) + planFee(plan);
}

function deliveryChoice(plans, chosen, date) {
  const box = el("div", undefined, "plan-mode-box");
  const group = el("div", undefined, "switch plan-mode");
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "Forma de entrega");
  for (const [mode, label] of [["delivery", "Envío a domicilio"], ["pickup", "Retiro en tienda"]]) {
    const option = button(label, () => {
      chosen.mode = mode;
      chosen.net = planNet(chosen);
      showPlans(plans, chosen, date, "mode");
    });
    option.setAttribute("aria-pressed", String(chosen.mode === mode));
    group.append(option);
  }
  box.append(group);
  const difference = chosen.shipping - chosen.pickup.price;
  const note = ["Retirás en " + (chosen.pickup.name || "Carrefour")];
  if (difference > 0) note.push("ahorrás " + fmt(difference));
  else if (difference < 0) note.push("cuesta " + fmt(-difference) + " más que el envío");
  box.append(el("p", note.join(" · "), "plan-mode-note"));
  if (chosen.lines.some((line) => line.product.store !== "Carrefour")) {
    box.append(el("p", "El retiro es solo para los productos de Carrefour.", "plan-mode-note"));
  }
  return box;
}

function showPlans(plans, chosen, date, focus = null) {
  recommended = chosen;
  renderBasket();
  const section = find("#scenarios");
  section.replaceChildren();
  const ordered = [...plans].sort((a, b) => a.net - b.net);
  const options = el("div", undefined, "plan-options");
  options.setAttribute("role", "group");
  options.setAttribute("aria-label", "Alternativas cotizadas");
  for (const plan of ordered) {
    const option = button(undefined, () => showPlans(plans, plan, date, "plan"), "scenario");
    option.append(el("span", plan.name, "scenario-name"), el("strong", fmt(plan.net), "scenario-price"));
    if (ordered.length > 1 && plan.net === ordered[0].net) {
      option.append(el("span", "Menor costo cotizado", "scenario-note"));
    }
    option.setAttribute("aria-pressed", plan === chosen);
    option.setAttribute("aria-controls", "plan-breakdown");
    options.append(option);
  }
  const breakdown = el("div");
  breakdown.id = "plan-breakdown";
  if (chosen.pickup) breakdown.append(deliveryChoice(plans, chosen, date));
  const totals = el("dl", undefined, "plan-totals");
  for (const [label, value, className] of [
    ["Día comparado", displayDate(date)],
    ["Productos", fmt(chosen.lines.reduce((sum, line) => sum + line.total, 0))],
    [chosen.mode === "pickup" && chosen.pickup ? "Retiro en tienda" : "Envío estimado", fmt(planFee(chosen))],
    ["Costo final estimado", fmt(chosen.net), "plan-final"],
  ]) {
    const row = el("div", undefined, className);
    row.append(el("dt", label), el("dd", value));
    totals.append(row);
  }
  breakdown.append(totals);
  if (chosen.deliveryDate) breakdown.append(el("p", "Carrefour cotizado para una franja del " + displayDate(tandilDate.format(new Date(chosen.deliveryDate))) + ".", "muted"));
  section.append(options, breakdown);
  const target = focus === "mode"
    ? section.querySelector('.plan-mode [aria-pressed="true"]')
    : focus ? options.querySelector('[aria-pressed="true"]') : null;
  // The quote is a secondary step: bring the plans into view inside the sheet.
  if (target) target.focus({preventScroll: true});
  else section.scrollIntoView({block: "nearest"});
}

quoteButton.addEventListener("click", async () => {
  const postalCode = "7000"; // CP interno de Tandil para la cotización de Carrefour.
  const date = purchaseDate.value;
  if (!basket.size || !date || date < today()) {
    quoteStatus.textContent = "Agregá productos y revisá el día.";
    return;
  }
  resetQuote();
  const revision = basketRevision;
  const candidates = cartCandidates(date);
  const cache = new Map();
  quoteButton.setAttribute("aria-busy", "true");
  quoteButton.disabled = true;
  quoteStatus.textContent = "Cotizando envío y retiro…";
  try {
    const quotes = await Promise.all(candidates.map((plan) => quotePlan(plan, postalCode, date, cache)));
    if (revision !== basketRevision) return;
    const plans = quotes.filter(Boolean).sort((a, b) => a.net - b.net);
    const incomplete = plans.length !== candidates.length;
    quoteStatus.textContent = plans.length
      ? (incomplete ? "Algunos repartos quedaron afuera por mínimo, stock o envío sin cotizar." : "Ordenado por costo final estimado.")
      : "No se pudo cotizar un reparto completo. Revisá el stock, el mínimo o el envío de Carrefour.";
    if (plans.length) showPlans(plans, plans[0], date);
  } finally {
    quoteButton.removeAttribute("aria-busy");
    quoteButton.disabled = !basket.size;
  }
});

purchaseDate.addEventListener("change", resetQuote);
