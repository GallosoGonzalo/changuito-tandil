"use strict";

const stores = ["Monarca", "Carrefour"];
const money = new Intl.NumberFormat("es-AR", {style: "currency", currency: "ARS"});
const fmt = (value) => money.format(value / 100);
// A unit price is a reference, not an amount to pay: whole pesos read shorter.
const unitMoney = new Intl.NumberFormat("es-AR", {style: "currency", currency: "ARS", maximumFractionDigits: 0});
const fmtUnit = (value) => unitMoney.format(value / 100);
const UNIT_MARKS = {kg: ["kg", "por kg"], L: ["L", "por litro"], un: ["un", "por unidad"]};
const find = (selector) => document.querySelector(selector);
const results = find("#results");
const status = find("#status");
const live = find("#live");
const ORDER = {direct: 0, second: 1, nxm: 2, other: 3};
// Safety net: even if a cached API answer still carries a bank benefit, it never
// becomes a chip or changes a price.
const BANK_PROMO = /tarjeta|bancari[ao]|\bbanco\b|cr[eé]dito|d[eé]bito|prepaga|billetera|mercado\s*pago|\bmodo\b|cuenta\s*digital|\bbsf\b|\bcabal\b|\bvisa\b|mastercard|naranja|santander|galicia|bbva|\bmacro\b|patagonia|hsbc|credicoop|uala|personal\s*pay/i;

let recommended = null;
let basketRevision = 0;
let groupsByTerm = [];

const promoState = {
  store: "Ambas", filter: "all", page: 0,
  items: [], hasMore: {}, loading: false, loaded: false, error: false,
};
let promoToken = 0;

function readSaved(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

function storedBasket() {
  const saved = readSaved("changuito-basket", []);
  if (!Array.isArray(saved)) return [];
  return saved.filter((entry) => Array.isArray(entry) && typeof entry[0] === "string"
    && entry[1] && Number.isInteger(entry[1].quantity) && entry[1].quantity > 0
    && Array.isArray(entry[1].offers) && entry[1].offers.length);
}

const basket = new Map(storedBasket());

function save() {
  try {
    localStorage.setItem("changuito-basket", JSON.stringify([...basket]));
  } catch {
    // The current list still works when storage is unavailable.
  }
}

function announce(message) {
  if (live) live.textContent = message;
}

function el(tag, content, className) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  if (className) node.className = className;
  return node;
}

function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "#i-" + id);
  svg.append(use);
  return svg;
}

function button(label, action, className) {
  const node = el("button", label, className);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function productImage(product) {
  const media = el("div", undefined, "product-media");
  media.append(icon("package"));
  if (typeof product.image === "string" && /^https:\/\//.test(product.image)) {
    const image = el("img");
    image.alt = "";
    image.loading = "lazy";
    image.decoding = "async";
    image.addEventListener("error", () => image.remove(), {once: true});
    image.src = product.image;
    media.append(image);
  }
  return media;
}

const promoDate = new Intl.DateTimeFormat("es-AR", {
  day: "2-digit", month: "2-digit", timeZone: "America/Argentina/Buenos_Aires",
});

const DAY_NAMES = {
  1: "lun", 2: "mar", 3: "mié", 4: "jue", 5: "vie", 6: "sáb", 7: "dom",
  lunes: "lun", martes: "mar", miercoles: "mié", miércoles: "mié", jueves: "jue",
  viernes: "vie", sabado: "sáb", sábado: "sáb", domingo: "dom",
  lun: "lun", mar: "mar", mie: "mié", mié: "mié", jue: "jue", vie: "vie", sab: "sáb", dom: "dom",
};

function usablePromo(promo) {
  if (!promo || typeof promo !== "object" || promo.card) return false;
  const label = String(promo.label || "");
  if (BANK_PROMO.test(label)) return false;
  if (promo.kind === "direct" || promo.kind === "second" || promo.kind === "nxm") return true;
  return Boolean(promo.short) && promo.kind !== "other";
}

function promoList(promos) {
  if (!Array.isArray(promos)) return [];
  const seen = new Set();
  return promos.filter(usablePromo).filter((promo) => {
    const key = promo.short || promo.label || promo.kind;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function promoShort(promo) {
  if (promo.short) return String(promo.short);
  if (promo.kind === "direct" && promo.percent) return "-" + promo.percent + "%";
  if (promo.kind === "second" && promo.percent) return "2da al " + promo.percent + "%";
  if (promo.kind === "nxm" && promo.n && promo.m) return promo.n + "×" + promo.m;
  return "Promo";
}

function weekDaysLabel(days) {
  if (!Array.isArray(days) || !days.length) return "";
  const labels = days.map((day) => DAY_NAMES[day]).filter(Boolean);
  return [...new Set(labels)].join("/");
}

function untilLabel(promo) {
  const until = promo.until ?? promo.expires;
  return Number.isFinite(until) && until > 0 ? "hasta " + promoDate.format(until) : "";
}

function promoMeta(promo) {
  return [weekDaysLabel(promo.weekDays), untilLabel(promo)].filter(Boolean).join(" · ");
}

// A promo is always a short chip; the raw store text only lives inside the
// tap-to-expand detail, never as visible body text.
function promoChip(promo) {
  const details = el("details", undefined, "chip chip--" + (ORDER[promo.kind] === undefined ? "other" : promo.kind));
  const summary = el("summary");
  summary.append(el("span", promoShort(promo), "chip-label"));
  const meta = promoMeta(promo);
  if (meta) summary.append(el("span", meta, "chip-meta"));
  summary.setAttribute("aria-label", promoShort(promo) + (meta ? ", " + meta : "") + ". Ver condiciones");
  details.append(summary);
  const detail = el("div", undefined, "chip-detail");
  const label = String(promo.label || "").trim();
  if (label) detail.append(el("p", label));
  const note = promo.price == null
    ? "Estimado: el precio promocional se confirma en la tienda."
    : "Promoción publicada por la tienda; confirmá las condiciones en el checkout.";
  detail.append(el("p", note, "chip-note"));
  details.append(detail);
  return details;
}

const CHIP_LIMIT = 3;

function chips(promos) {
  const wrap = el("div", undefined, "chips");
  for (const promo of promos.slice(0, CHIP_LIMIT)) wrap.append(promoChip(promo));
  const rest = promos.slice(CHIP_LIMIT);
  if (!rest.length) return wrap;
  const more = el("details", undefined, "chip chip--more");
  const summary = el("summary");
  summary.append(el("span", "+" + rest.length + " más", "chip-label"));
  summary.setAttribute("aria-label", rest.length + (rest.length === 1 ? " promoción más" : " promociones más"));
  const detail = el("div", undefined, "chip-detail");
  for (const promo of rest) detail.append(promoChip(promo));
  more.append(summary, detail);
  wrap.append(more);
  return wrap;
}

function productKey(product) {
  return product.ean || (product.store + ":" + product.id);
}

function groupProducts(products) {
  const groups = new Map();
  for (const item of products) {
    const key = productKey(item);
    if (!groups.has(key)) groups.set(key, []);
    const offers = groups.get(key);
    const existing = offers.findIndex((offer) => offer.store === item.store);
    if (existing === -1) offers.push(item);
    else if (offers[existing].price > item.price) offers[existing] = item;
  }
  return [...groups];
}

function priceFor(product, quantity, at = Date.now()) {
  const fullPrice = {total: product.price * quantity, promo: null};
  if (!Array.isArray(product.promos)) return fullPrice;
  return promoList(product.promos).reduce((best, promo) => {
    const expires = promo.expires ?? promo.until;
    if (!Number.isInteger(promo.group) || promo.group < 1 || !Number.isInteger(promo.price)
        || promo.price < 0 || (expires && at > expires)) return best;
    const groups = Math.floor(Math.min(quantity, promo.limit ?? quantity) / promo.group);
    const total = groups * promo.price + (quantity - groups * promo.group) * product.price;
    return groups && total < best.total ? {total, promo} : best;
  }, fullPrice);
}

function allocation(offers, quantity, at = Date.now()) {
  if (offers.length === 1) {
    return [{product: offers[0], quantity, ...priceFor(offers[0], quantity, at)}];
  }
  const [first, second] = offers;
  let best = {total: Infinity, lines: []};
  for (let firstQuantity = 0; firstQuantity <= quantity; firstQuantity++) {
    const options = [
      {product: first, quantity: firstQuantity, ...priceFor(first, firstQuantity, at)},
      {product: second, quantity: quantity - firstQuantity, ...priceFor(second, quantity - firstQuantity, at)},
    ];
    const total = options[0].total + options[1].total;
    const lines = options.filter((line) => line.quantity);
    if (total < best.total || (total === best.total && lines.length < best.lines.length)) {
      best = {total, lines};
    }
  }
  return best.lines;
}

function mergeOffers(existing, incoming) {
  const byStore = new Map((existing || []).map((offer) => [offer.store, offer]));
  for (const offer of incoming || []) byStore.set(offer.store, offer);
  return [...byStore.values()];
}

function changeQuantity(key, delta, offers) {
  const current = basket.get(key);
  const quantity = Math.min(99, (current?.quantity || 0) + delta);
  const merged = mergeOffers(current?.offers, offers);
  if (!merged.length) return;
  if (quantity <= 0) basket.delete(key);
  else basket.set(key, {quantity, offers: merged});
  save();
  const item = basket.get(key);
  announce(item
    ? item.quantity + (item.quantity === 1 ? " unidad" : " unidades") + " de " + merged[0].name
    : "Quitaste " + merged[0].name + " de tu compra.");
  resetQuote();
  renderResults();
}

function addOffer(key, offers) {
  changeQuantity(key, 1, offers);
}

function quantityOf(key) {
  return basket.get(key)?.quantity || 0;
}

function stepper(key, label, quantity, offers) {
  const minus = button("−", () => changeQuantity(key, -1, offers), "qty-btn");
  minus.dataset.key = key;
  minus.dataset.action = "minus";
  minus.setAttribute("aria-label", "Quitar una unidad de " + label);
  const value = el("span", quantity + (quantity === 1 ? " unidad" : " unidades"), "qty-value");
  const plus = button("+", () => changeQuantity(key, 1, offers), "qty-btn");
  plus.dataset.key = key;
  plus.dataset.action = "plus";
  plus.setAttribute("aria-label", "Sumar una unidad de " + label);
  plus.disabled = quantity >= 99;
  return [minus, value, plus];
}

function offerUnitPrice(offer, quantity) {
  const qty = Math.max(quantity, 1);
  return priceFor(offer, qty).total / qty;
}

// The store publishes the unit price in cents or omits it; nothing is estimated.
function unitInfo(product) {
  const unit = product?.unit;
  const marks = unit && UNIT_MARKS[unit.label];
  if (!marks || !(unit.price > 0)) return null;
  return {price: unit.price, label: unit.label,
    text: fmtUnit(unit.price) + " / " + marks[0], phrase: marks[1]};
}

// The cheapest offer per kilo, litre or unit only counts when another offer of
// the same product publishes the same measure and a different price.
function unitLeader(offers) {
  const entries = offers.map((offer) => [offer, unitInfo(offer)]).filter(([, info]) => info);
  return entries.find(([, info]) => {
    const peers = entries.filter(([, peer]) => peer.label === info.label);
    return peers.length > 1 && peers.every(([, peer]) => info.price <= peer.price)
      && peers.some(([, peer]) => info.price < peer.price);
  })?.[0] || null;
}

function effectiveText(offer, quantity) {
  const current = priceFor(offer, Math.max(quantity, 1));
  // At one unit a second-unit deal does not discount yet, so look ahead to the
  // group price to show what the user would pay carrying two (or N).
  const groupPromo = current.promo || promoList(offer.promos).find((promo) => {
    const group = Number(promo.group) || 1;
    return group > 1 && Number.isInteger(promo.price) && promo.price >= 0;
  });
  if (!groupPromo) return "";
  const group = Math.max(1, Number(groupPromo.group) || 1);
  const sample = Math.max(quantity, group);
  const effective = priceFor(offer, sample);
  if (effective.promo && group > 1) {
    return sample + " por " + fmt(effective.total) + " · c/u " + fmt(Math.round(effective.total / sample));
  }
  if (quantity > 0 && current.promo && current.total < offer.price * quantity) {
    return "c/u " + fmt(Math.round(current.total / quantity));
  }
  return "";
}

function renderOffer(offer, quantity, cheapest, units, unitBest) {
  const box = el("div", undefined, "offer");
  box.dataset.store = offer.store;
  const head = el("div", undefined, "offer-head");
  head.append(el("span", offer.store, "offer-store"));
  const unit = units.get(offer);
  const cost = el("div", undefined, "offer-cost");
  const price = el("strong", fmt(Math.round(unit)), "offer-price");
  if (unit < offer.price - 0.5) price.append(el("s", fmt(offer.price), "price-old"));
  cost.append(price);
  const info = unitInfo(offer);
  if (info) cost.append(el("small", info.text, "offer-unit"));
  head.append(cost);
  box.append(head);
  if (info && unitBest === offer) box.append(el("p", "Más barato " + info.phrase, "unit-tag"));
  if (cheapest === offer) {
    const diff = Math.max(...units.values()) - unit;
    if (diff > 0.5) {
      const tag = el("span", undefined, "cheapest");
      tag.append(document.createTextNode("Más barato · "));
      tag.append(el("span", "ahorrás " + fmt(Math.round(diff)), "diff"));
      box.append(tag);
    }
  }
  const effective = effectiveText(offer, quantity);
  if (effective) box.append(el("p", effective, "offer-effective"));
  const promos = promoList(offer.promos);
  if (promos.length) box.append(chips(promos));
  return box;
}

function renderProduct(key, offers) {
  const product = offers[0];
  const quantity = quantityOf(key);
  const article = el("article", undefined, "product");
  const name = el("h4", product.name, "product-name");
  name.title = product.name;
  const boxes = el("div", undefined, "offers");
  const sorted = [...offers].sort((a, b) => stores.indexOf(a.store) - stores.indexOf(b.store));
  const units = new Map(sorted.map((offer) => [offer, offerUnitPrice(offer, quantity)]));
  const cheapest = sorted.length > 1
    ? sorted.reduce((best, offer) => (units.get(offer) < units.get(best) ? offer : best))
    : null;
  const unitBest = unitLeader(sorted);
  for (const offer of sorted) boxes.append(renderOffer(offer, quantity, cheapest, units, unitBest));
  const controls = el("div", undefined, "qty");
  if (quantity) {
    controls.append(...stepper(key, product.name, quantity, offers));
  } else {
    const add = button("Agregar", () => addOffer(key, offers), "add");
    add.dataset.key = key;
    add.dataset.action = "add";
    add.setAttribute("aria-label", "Agregar " + product.name);
    controls.append(add);
  }
  article.append(productImage(product), name, boxes, controls);
  return article;
}

function orderGroups(groups) {
  return [...groups].sort((a, b) => b[1].length - a[1].length
    || Math.min(...a[1].map((item) => priceFor(item, 1).total)) - Math.min(...b[1].map((item) => priceFor(item, 1).total)));
}

function renderResults() {
  const active = results.contains(document.activeElement)
    ? {key: document.activeElement.dataset.key, action: document.activeElement.dataset.action}
    : null;
  results.replaceChildren();
  if (!groupsByTerm.length) return;
  const fragment = document.createDocumentFragment();
  for (const {term, groups} of groupsByTerm) {
    const section = el("section", undefined, "term");
    section.append(el("h3", term, "term-title"));
    if (!groups.length) section.append(el("p", "Sin resultados. Probá con otro nombre o marca.", "no-results"));
    for (const [key, offers] of orderGroups(groups)) section.append(renderProduct(key, offers));
    fragment.append(section);
  }
  results.append(fragment);
  if (!active?.key) return;
  const candidates = [...results.querySelectorAll("[data-action]")].filter((node) => node.dataset.key === active.key);
  const next = candidates.find((node) => node.dataset.action === active.action)
    || candidates.find((node) => node.dataset.action === "plus")
    || candidates[0];
  next?.focus({preventScroll: true});
}

function resetQuote() {
  basketRevision++;
  recommended = null;
  find("#scenarios").replaceChildren();
  find("#quote-status").textContent = "";
  renderBasket();
}

function renderBasket() {
  const lists = find("#lists");
  const active = lists.contains(document.activeElement) ? document.activeElement.dataset : null;
  lists.replaceChildren();
  const byStore = new Map(stores.map((store) => [store, []]));
  let grandTotal = 0;
  for (const [key, item] of basket) {
    const lines = recommended
      ? recommended.lines.filter((line) => line.key === key)
      : allocation(item.offers, item.quantity);
    for (const line of lines) {
      const bucket = byStore.get(line.product.store);
      if (!bucket) continue;
      bucket.push({...line, key});
      grandTotal += line.total;
    }
  }
  const total = recommended?.net ?? grandTotal;
  const units = [...basket.values()].reduce((sum, item) => sum + item.quantity, 0);
  find("#total").textContent = fmt(total);
  find("#bar-total").textContent = fmt(total);
  find("#bar-count").textContent = units;
  find("#basket-label").textContent = recommended ? "Costo final estimado" : "Subtotal de productos";
  find("#basket-caption").textContent = basket.size
    ? units + (units === 1 ? " unidad" : " unidades") + (recommended ? " · Con envío estimado" : " · Sin envío")
    : "Buscá un producto y tocá Agregar.";
  find("#basket-delivery").hidden = !basket.size;
  if (!basket.size) find("#basket-delivery").open = false;
  find("#quote").disabled = !basket.size || find("#quote").getAttribute("aria-busy") === "true";
  find("#basket-bar").setAttribute("aria-label",
    "Tu compra: " + units + (units === 1 ? " unidad" : " unidades") + ", " + fmt(total));

  for (const [store, lines] of byStore) {
    if (!lines.length) continue;
    const section = el("section", undefined, "basket-store");
    section.dataset.store = store;
    section.append(el("h3", "Qué comprar en " + store, "basket-store-title"));
    for (const line of lines) {
      const row = el("div", undefined, "basket-line");
      const head = el("div", undefined, "basket-line-head");
      const quantity = basket.get(line.key)?.quantity || line.quantity;
      const name = el("a", line.product.name);
      if (typeof line.product.link === "string" && /^https?:\/\//.test(line.product.link)) {
        name.href = line.product.link;
        name.target = "_blank";
        name.rel = "noopener noreferrer";
      }
      head.append(name, el("strong", fmt(line.total)));
      row.append(head);
      const info = unitInfo(line.product);
      if (info) row.append(el("p", info.text, "basket-unit"));
      if (line.promo && typeof line.promo === "object") row.append(chips([line.promo]));
      else if (typeof line.promo === "string" && line.promo) row.append(el("p", line.promo, "muted"));
      const controls = el("div", undefined, "basket-line-controls");
      controls.append(...stepper(line.key, line.product.name, quantity));
      row.append(controls);
      section.append(row);
    }
    const storeTotal = el("div", undefined, "store-total");
    storeTotal.append(el("span", "Total " + store));
    storeTotal.append(el("strong", fmt(lines.reduce((sum, line) => sum + line.total, 0))));
    section.append(storeTotal);
    const copy = button("Copiar lista de " + store, async () => {
      try {
        await navigator.clipboard.writeText(lines.map((line) => line.quantity + " × " + line.product.name).join("\n"));
        copy.textContent = "Lista copiada";
        announce("Lista de " + store + " copiada.");
      } catch {
        copy.textContent = "No se pudo copiar";
      }
    }, "copy");
    section.append(copy);
    lists.append(section);
  }
  if (active?.action) {
    const controls = [...lists.querySelectorAll(".basket-line-controls button:not(:disabled)")];
    const sameItem = controls.filter((control) => control.dataset.key === active.key);
    const next = sameItem.find((control) => control.dataset.action === active.action && control.dataset.store === active.store)
      || sameItem.find((control) => control.dataset.action === active.action)
      || sameItem[0] || controls[0] || find("#compra");
    next.focus({preventScroll: true});
  }
}

/* Changuito as a bottom sheet on phones; a sticky column from 960 px. */
const basketSheet = find("#compra");
const basketBar = find("#basket-bar");
const backdrop = find("#basket-backdrop");
let basketReturnFocus = null;

function openBasket() {
  if (document.body.classList.contains("basket-open")) return;
  basketReturnFocus = document.activeElement;
  document.body.classList.add("basket-open");
  basketBar.setAttribute("aria-expanded", "true");
  backdrop.hidden = false;
  basketSheet.focus({preventScroll: true});
}

function closeBasket(restoreFocus = true) {
  if (!document.body.classList.contains("basket-open")) return;
  document.body.classList.remove("basket-open");
  basketBar.setAttribute("aria-expanded", "false");
  backdrop.hidden = true;
  if (!restoreFocus) return;
  if (basketReturnFocus instanceof HTMLElement && document.contains(basketReturnFocus)) {
    basketReturnFocus.focus({preventScroll: true});
  } else if (basketBar.offsetParent !== null) {
    basketBar.focus({preventScroll: true});
  }
}

basketBar.addEventListener("click", openBasket);
find("#close-basket").addEventListener("click", () => closeBasket());
backdrop.addEventListener("click", () => closeBasket());
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && document.body.classList.contains("basket-open")) {
    closeBasket();
  }
});

/* Tabs: Buscar / Promos */
const tabs = [...document.querySelectorAll(".tab")];
const panels = {productos: find("#panel-productos"), promos: find("#panel-promos")};

function selectTab(name) {
  for (const tab of tabs) {
    const active = tab.getAttribute("aria-controls") === "panel-" + name;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
  }
  for (const [panelName, panel] of Object.entries(panels)) panel.hidden = panelName !== name;
  window.scrollTo({top: 0, behavior: "auto"});
  if (name === "promos") {
    if (!promoState.loaded && !promoState.loading) loadPromos({reset: true});
    else renderPromos();
  }
}

tabs.forEach((tab, index) => {
  tab.addEventListener("click", () => selectTab(tab.getAttribute("aria-controls").replace("panel-", "")));
  tab.addEventListener("keydown", (event) => {
    const last = tabs.length - 1;
    const next = event.key === "ArrowRight" ? (index === last ? 0 : index + 1)
      : event.key === "ArrowLeft" ? (index === 0 ? last : index - 1)
      : event.key === "Home" ? 0
      : event.key === "End" ? last
      : null;
    if (next === null) return;
    event.preventDefault();
    tabs[next].focus();
    selectTab(tabs[next].getAttribute("aria-controls").replace("panel-", ""));
  });
});

/* Promotions feed */
function promoStoreLabel() {
  return promoState.store === "Ambas" ? "Monarca y Carrefour" : promoState.store;
}

function setPromoStatus(text, state = "") {
  const node = find("#promotion-status");
  if (!node) return;
  node.textContent = text;
  if (state) node.dataset.state = state;
  else delete node.dataset.state;
}

function promoKinds(product) {
  return new Set(promoList(product.promos).map((promo) => promo.kind));
}

function matchesPromoFilter(product) {
  const kinds = promoKinds(product);
  if (!kinds.size) return false;
  return promoState.filter === "all" || kinds.has(promoState.filter);
}

function renderDeal({store, product}) {
  const key = productKey(product);
  const quantity = quantityOf(key);
  const card = el("article", undefined, "deal");
  const media = el("div", undefined, "deal-image");
  media.append(icon("package"));
  if (typeof product.image === "string" && /^https:\/\//.test(product.image)) {
    const image = el("img");
    image.alt = "";
    image.loading = "lazy";
    image.decoding = "async";
    image.addEventListener("error", () => image.remove(), {once: true});
    image.src = product.image;
    media.append(image);
  }
  const body = el("div", undefined, "deal-body");
  const storeTag = el("span", store, "deal-store");
  storeTag.dataset.store = store;
  body.append(storeTag, el("h3", product.name, "deal-name"));
  const price = el("p", undefined, "deal-price");
  price.append(el("strong", fmt(product.price)));
  body.append(price);
  const info = unitInfo(product);
  if (info) body.append(el("small", info.text, "deal-unit"));
  const promos = promoList(product.promos);
  if (promos.length) body.append(chips(promos));
  if (typeof product.link === "string" && /^https?:\/\//.test(product.link)) {
    const link = el("a", "Ver en " + store, "deal-link");
    link.href = product.link;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    body.append(link);
  }
  const actions = el("div", undefined, "deal-actions");
  if (quantity) {
    const controls = el("div", undefined, "qty");
    controls.append(...stepper(key, product.name, quantity, [product]));
    actions.append(controls);
  } else {
    const add = button("Agregar", () => addOffer(key, [product]), "add");
    add.dataset.key = key;
    add.dataset.action = "add";
    add.setAttribute("aria-label", "Agregar " + product.name);
    actions.append(add);
  }
  card.append(media, body, actions);
  return card;
}

function renderPromos() {
  const list = find("#promotion-list");
  const more = find("#promo-more");
  list.replaceChildren();
  if (promoState.error) {
    setPromoStatus("No pudimos cargar las ofertas de " + promoStoreLabel() + ".", "warning");
    const empty = el("div", undefined, "promo-empty");
    empty.append(el("p", "Revisá la conexión y volvé a intentar."));
    empty.append(button("Reintentar", () => loadPromos({reset: true})));
    list.append(empty);
    more.hidden = true;
    return;
  }
  if (!promoState.loaded) {
    setPromoStatus("Cargando ofertas…", "loading");
    more.hidden = true;
    return;
  }
  const visible = promoState.items.filter((item) => matchesPromoFilter(item.product));
  if (!visible.length) {
    setPromoStatus("No hay ofertas de este tipo en " + promoStoreLabel() + ".", "warning");
    const empty = el("div", undefined, "promo-empty");
    empty.append(el("p", "Probá con otro filtro o actualizá el catálogo."));
    empty.append(button("Reintentar", () => loadPromos({reset: true})));
    list.append(empty);
    more.hidden = true;
    return;
  }
  setPromoStatus(visible.length + (visible.length === 1 ? " oferta" : " ofertas") + " · " + promoStoreLabel());
  const fragment = document.createDocumentFragment();
  for (const item of visible) fragment.append(renderDeal(item));
  list.append(fragment);
  more.hidden = !Object.values(promoState.hasMore).some(Boolean);
}

async function loadPromos({reset = false} = {}) {
  if (promoState.loading && !reset) return;
  const token = ++promoToken;
  if (reset) {
    promoState.items = [];
    promoState.hasMore = {};
    promoState.page = 0;
    promoState.loaded = false;
    promoState.error = false;
  } else {
    promoState.page += 1;
  }
  if (reset) renderPromos();
  promoState.loading = true;
  find("#promo-skeleton").hidden = false;
  find("#promotion-list").setAttribute("aria-busy", "true");
  setPromoStatus("Cargando ofertas de " + promoStoreLabel() + "…", "loading");
  const params = new URLSearchParams({page: String(promoState.page)});
  if (promoState.store !== "Ambas") params.set("store", promoState.store);
  try {
    const response = await fetch("/api/promotions?" + params, {signal: AbortSignal.timeout(40000)});
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error(data?.error || "Error al cargar ofertas");
    if (token !== promoToken) return;
    const sections = (data?.stores || []).filter((entry) => Array.isArray(entry?.categories));
    if (!sections.length) throw new Error("Respuesta sin ofertas");
    for (const section of sections) {
      promoState.hasMore[section.store] = Boolean(section.hasMore);
      for (const category of section.categories) {
        for (const product of category.products || []) {
          promoState.items.push({store: section.store, product});
        }
      }
    }
    promoState.loaded = true;
  } catch {
    if (token !== promoToken) return;
    promoState.error = true;
  } finally {
    if (token === promoToken) {
      promoState.loading = false;
      find("#promo-skeleton").hidden = true;
      find("#promotion-list").removeAttribute("aria-busy");
      renderPromos();
    }
  }
}

find("#promo-stores").addEventListener("click", (event) => {
  const target = event.target.closest("button[data-store]");
  if (!target || target.getAttribute("aria-pressed") === "true") return;
  for (const node of find("#promo-stores").querySelectorAll("button")) {
    node.setAttribute("aria-pressed", String(node === target));
  }
  promoState.store = target.dataset.store;
  loadPromos({reset: true});
});

find("#promo-filters").addEventListener("click", (event) => {
  const target = event.target.closest("button[data-filter]");
  if (!target || target.getAttribute("aria-pressed") === "true") return;
  for (const node of find("#promo-filters").querySelectorAll("button")) {
    node.setAttribute("aria-pressed", String(node === target));
  }
  promoState.filter = target.dataset.filter;
  renderPromos();
});

find("#promo-more").addEventListener("click", () => loadPromos());

/* Search */
find("#query").addEventListener("input", () => {
  if (!find("#query").value.trim()) find("#suggestions").hidden = false;
});

find("#suggestions").addEventListener("click", (event) => {
  const suggestion = event.target.closest("button[data-query]");
  if (!suggestion || find("#search button").disabled) return;
  find("#query").value = suggestion.dataset.query;
  find("#query").focus({preventScroll: true});
  find("#search").requestSubmit(find("#search button"));
});

find("#search").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (find("#search button").disabled) return;
  const terms = [...new Set(find("#query").value.split(",").map((term) => term.trim().toLowerCase()).filter(Boolean))];
  if (!terms.length || terms.length > 6 || terms.some((term) => term.length < 2 || term.length > 100)) {
    status.dataset.state = "warning";
    status.textContent = "Ingresá hasta 6 búsquedas separadas por comas, de 2 a 100 caracteres cada una.";
    return;
  }
  const submit = event.submitter || find("#search button");
  submit.disabled = true;
  find("#suggestions").hidden = true;
  groupsByTerm = [];
  results.replaceChildren();
  find("#count").textContent = "";
  status.dataset.state = "loading";
  results.setAttribute("aria-busy", "true");
  status.textContent = "Consultando Monarca y Carrefour…";
  try {
    const responses = await Promise.all(terms.map(async (term) => {
      try {
        const response = await fetch("/api/search?" + new URLSearchParams({q: term}), {signal: AbortSignal.timeout(24000)});
        const data = await response.json();
        if (!response.ok && !data.products) throw new Error("Error");
        return {term, groups: groupProducts(data.products || []), errors: data.errors || []};
      } catch {
        return {term, groups: [], errors: stores};
      }
    }));
    groupsByTerm = responses;
    const missing = responses.filter((response) => response.errors.length);
    const count = new Set(responses.flatMap((response) => response.groups.map(([key]) => key))).size;
    status.dataset.state = missing.length ? "warning" : "";
    status.textContent = missing.length
      ? "Consulta incompleta. Reintentá: " + missing.map((item) => item.term + " (" + item.errors.join(" y ") + ")").join(", ") + "."
      : count ? "Elegí la marca y el tamaño que querés agregar." : "No encontramos productos para esa búsqueda.";
    if (!status.dataset.state) delete status.dataset.state;
    find("#count").textContent = count + (count === 1 ? " producto" : " productos");
    for (const {groups} of responses) {
      for (const [key, offers] of groups) {
        const item = basket.get(key);
        if (item) {
          item.offers = mergeOffers(item.offers, offers);
        }
      }
    }
    save();
    renderResults();
    resetQuote();
    announce(count ? count + (count === 1 ? " producto encontrado." : " productos encontrados.") : "Sin resultados para esa búsqueda.");
  } finally {
    submit.disabled = false;
    results.removeAttribute("aria-busy");
  }
});

renderBasket();
