from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STORES = ("Monarca", "Carrefour")
TANDIL = ZoneInfo("America/Argentina/Buenos_Aires")
# The in-process lru_cache lives in one Vercel instance, so the CDN gets the
# same window. Quotes are never cached: they depend on the current checkout.
SEARCH_CACHE = "public, s-maxage=120"
PROMOTIONS_CACHE = "public, s-maxage=600, stale-while-revalidate=3600"


def cents(value):
    try:
        amount = Decimal(str(value))
        return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if amount.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def active(promo, now=None):
    now = now or datetime.now(TANDIL)
    try:
        start, end = (
            datetime.strptime(promo[field], "%d/%m/%Y %H:%M:%S").replace(tzinfo=TANDIL)
            for field in ("fromDate", "dateTo")
        )
        return int(end.timestamp() * 1000) if start <= now <= end else None
    except (TypeError, ValueError, KeyError):
        return None


# A promo is normalized into one chip: kind tells the mechanism, percent the
# discount, n/m the NxM rule and short the compact label the UI renders.
PROMO_KIND_ORDER = {"direct": 0, "second": 1, "nxm": 2, "other": 3}
# The promotions feed lists second-unit and NxM deals before plain discounts.
FEED_KIND_ORDER = {"second": 0, "nxm": 1, "direct": 2, "other": 3}
PROMOTED_KINDS = ("direct", "second", "nxm")
MONARCA_PRICED_TYPES = {"PERCENTAGE_OFF", "PERCENTAGE_N_OFF", "NXM"}

# Bank, card and wallet benefits (Tarjeta Carrefour, MODO, BSF, banks) are not
# usable for an online purchase, so they never reach the client.
BANK_PROMO = re.compile(
    r"tarjeta|\bbanco\b|bancari[ao]|cr[eé]dito|d[eé]bito|prepaga|billetera|"
    r"mercado\s*pago|\bmodo\b|cuenta\s*digital|\bbsf\b|\bcabal\b|\bvisa\b|"
    r"mastercard|naranja|santander|galicia|bbva|\bmacro\b|patagonia|hsbc|"
    r"credicoop|uala|personal\s*pay",
    re.IGNORECASE,
)
# Catalogue campaigns that name a category instead of this product. Their
# applicability is unknown, so they are not turned into a chip.
GENERIC_PROMO = re.compile(
    r"seleccionad|\bhasta\b|exclusiv|en tu compra|a confirmar|v[aá]lid[oa]", re.IGNORECASE
)
SECOND_UNIT = re.compile(r"(?:\b2\s*(?:d[oa]|ª|°)|segunda)\.?\s*unidad\b[^\d]{0,30}(\d{1,3})\s*%", re.IGNORECASE)
SECOND_PHRASE = re.compile(r"(\d{1,3})\s*%\s*(?:de\s+)?descuento\s+en\s+la\s+segunda\s+unidad", re.IGNORECASE)
SECOND_PROMO = re.compile(r"\b2\s*(?:d[oa]|ª|°)\.?\s*(?:al\s*)?(\d{1,3})\s*%?", re.IGNORECASE)
NXM_WORDS = re.compile(r"compra\s+(\d{1,2})\s+productos?[^\d]{0,40}?pagas?\s+(\d{1,2})", re.IGNORECASE)
NXM_PROMO = re.compile(r"\b(\d{1,2})\s*[x×]\s*(\d{1,2})\b", re.IGNORECASE)
DIRECT_PROMO = re.compile(r"(\d{1,3})\s*%\s*(?:de\s+)?(?:descuento|dto|off)\b", re.IGNORECASE)
LIMIT_PROMO = re.compile(r"\bmax(?:imo)?\.?\s*(\d{1,2})\s*(?:unidades|uds|u)\b", re.IGNORECASE)

WEEK_DAY_NAMES = {
    "lunes": 1, "martes": 2, "miercoles": 3, "jueves": 4, "viernes": 5, "sabado": 6, "domingo": 7,
    "lun": 1, "mar": 2, "mie": 3, "jue": 4, "vie": 5, "sab": 6, "dom": 7,
    "monday": 1, "tuesday": 2, "wednesday": 3, "thursday": 4, "friday": 5, "saturday": 6, "sunday": 7,
    "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6, "sun": 7,
}


def promo_limit(label):
    match = LIMIT_PROMO.search(label or "")
    if not match:
        return None
    limit = int(match.group(1))
    return limit if limit >= 2 else None


def short_label(kind, percent, n, m, label):
    if kind == "direct" and percent:
        return f"-{percent}%"
    if kind == "second" and percent:
        return f"2da al {percent}%"
    if kind == "nxm" and n and m:
        return f"{n}×{m}"
    compact = " ".join(str(label or "").split())
    return compact if len(compact) <= 18 else compact[:17].rstrip() + "…"


def promo_entry(label, kind, percent=None, n=None, m=None, until=None, estimated=True):
    return {
        "label": label, "kind": kind, "percent": percent, "n": n, "m": m,
        "short": short_label(kind, percent, n, m, label),
        # expires mirrors until for clients that still read the old key.
        "until": until, "expires": until, "weekDays": [],
        "price": None, "group": 1, "limit": promo_limit(label),
        "estimated": estimated, "card": False,
    }


def label_promo(raw, until=None):
    """Normalize a store label into a promo entry, or None when it is a bank
    benefit or a campaign that does not prove it applies to this product."""
    label = " ".join(str(raw or "").split())
    if not label or BANK_PROMO.search(label):
        return None
    second = SECOND_UNIT.search(label) or SECOND_PHRASE.search(label) or SECOND_PROMO.search(label)
    if second and 0 < int(second.group(1)) <= 100:
        return promo_entry(label, "second", percent=int(second.group(1)), until=until)
    nxm = NXM_WORDS.search(label) or NXM_PROMO.search(label)
    if nxm:
        n, m = int(nxm.group(1)), int(nxm.group(2))
        if 2 <= n <= 12 and 1 <= m < n:
            return promo_entry(label, "nxm", n=n, m=m, until=until)
    direct = DIRECT_PROMO.search(label)
    if direct and not GENERIC_PROMO.search(label) and 0 < int(direct.group(1)) <= 100:
        return promo_entry(label, "direct", percent=int(direct.group(1)), until=until)
    return None


def week_day_numbers(values):
    """ISO weekday numbers (1=Monday..7=Sunday) of a campaign, or None when it
    reports restricted days in a format this code cannot read."""
    if values is None:
        return set()
    days, known = set(), True
    for value in values if isinstance(values, (list, tuple)) else [values]:
        if type(value) is int and 0 <= value <= 7:
            days.add(value)
        elif isinstance(value, str):
            key = re.sub(r"[^a-z]", "", value.casefold())
            if key in WEEK_DAY_NAMES:
                days.add(WEEK_DAY_NAMES[key])
            elif key.isdigit() and 0 <= int(key) <= 7:
                days.add(int(key))
            elif key:
                known = False
        else:
            known = False
    return days if known else None


def week_day_allowed(days, now):
    if days is None:
        return False
    if not days:
        return True
    return now.isoweekday() in days or (now.isoweekday() == 7 and 0 in days)


def dedupe_promos(promos):
    """One chip per label, keeping the entry with the best verified price."""
    best = {}
    for promo in promos:
        current = best.get(promo["short"])
        price = promo.get("price")
        value = (price is None, price if price is not None else 0)
        if current is None:
            best[promo["short"]] = promo
            continue
        current_price = current.get("price")
        if value < (current_price is None, current_price if current_price is not None else 0):
            best[promo["short"]] = promo
    return sorted(best.values(), key=lambda promo: (
        PROMO_KIND_ORDER[promo["kind"]], -(promo["percent"] or 0), promo["short"],
    ))


def monarca_promo(promo, now=None):
    now = now or datetime.now(TANDIL)
    raw = promo.get("content") or promo.get("title") or promo.get("description") or ""
    until = active(promo, now)
    entry = label_promo(raw, until=until)
    if entry is None and promo.get("type") == "PXQ" and raw.strip():
        entry = promo_entry(" ".join(raw.split()), "other", until=until)
    if entry is None:
        return None
    days = week_day_numbers(promo.get("weekDays") or [])
    entry["weekDays"] = sorted(days) if days is not None else list(promo.get("weekDays") or [])
    kind = promo.get("type")
    quantity = promo.get("productQuantity")
    price = cents(promo.get("totalPrice"))
    if kind == "PERCENTAGE_OFF":
        entry["group"] = max(1, quantity or 0)
    elif kind in {"PERCENTAGE_N_OFF", "NXM"} and quantity:
        entry["group"] = quantity
    # The promo price only holds while the campaign is running and on its own
    # weekdays: applying it on any other day shows a price the store won't honour.
    if kind in MONARCA_PRICED_TYPES and price is not None and until and week_day_allowed(days, now):
        entry["price"] = price
        entry["estimated"] = False
    return entry


def barcode(value):
    value = str(value or "")
    return value.zfill(14) if re.fullmatch(r"[0-9]{8}|[0-9]{12,14}", value) else ""


# A unit price is only trusted while it can describe a package between 10 g and
# 10 kg (or 10 ml and 10 L). Outside that window the number comes from a
# misread unit of measure, not from the store, so it is dropped.
UNIT_PRICE_RATIO = 100
MONARCA_REFERENCE_UNITS = {"kg": "kg", "lt": "L", "lts": "L", "uds": "un"}
MONARCA_REFERENCE_UNIT = re.compile(r"^1\s*(kg|lts?|uds)$", re.IGNORECASE)


def unit_price(amount, label, price):
    """Unit price entry, or None when the store published no usable one."""
    if not label or not amount or not price:
        return None
    if not price // UNIT_PRICE_RATIO <= amount <= price * UNIT_PRICE_RATIO:
        return None
    return {"price": amount, "label": label}


def monarca_unit(product, price):
    """Price per kg, litre or unit as Monarca publishes it: priceByUnity in
    pesos against a referenceUnit of "1 kg", "1 lts" or "1 uds"."""
    match = MONARCA_REFERENCE_UNIT.match(" ".join(str(product.get("referenceUnit") or "").split()))
    if not match:
        return None
    return unit_price(cents(product.get("priceByUnity")), MONARCA_REFERENCE_UNITS[match.group(1).lower()], price)


def monarca_products(data, now=None):
    for product in data["products"]["content"]:
        price = cents(product.get("price"))
        if price is None or price <= 0:
            continue
        promos = [monarca_promo(promo, now) for promo in product.get("promotions") or []]
        yield {
            "store": "Monarca", "id": str(product["id"]), "price": price,
            "unit": monarca_unit(product, price),
            "ean": barcode(product.get("barcode")),
            "name": " · ".join(dict.fromkeys(part.strip() for part in (
                product.get("description") or "", product.get("brand") or "",
                product.get("presentation") or "",
            ) if part.strip())),
            "image": (product.get("featuredImage") or {}).get("path"),
            "promos": dedupe_promos([entry for entry in promos if entry]),
            "link": "https://web.monarcadigital.com.ar/search?" + urlencode({"q": product.get("barcode") or product["description"]}),
        }


CARREFOUR_UNIT_PRICE = re.compile(r"^\(\s*\$\s*([\d.,]+)\s*x\s*(.+?)\s*\)$")


def specification_values(product, name):
    """Values of one catalogue specification, whether the response flattens it
    at the product root or nests it under properties."""
    flat = product.get(name)
    if isinstance(flat, str):
        return [flat]
    if isinstance(flat, list):
        return [str(value) for value in flat if str(value or "").strip()]
    for prop in product.get("properties") or []:
        if isinstance(prop, dict) and prop.get("name") == name:
            return [str(value) for value in prop.get("values") or [] if str(value or "").strip()]
    return []


def carrefour_unit_label(caption):
    """"1 K." reads as kg and "1 L." or "CENT. CUB.- A 1 L." as L; any other
    caption ("1 U.", "100 G.") is not a kg/L reference and stays unreadable."""
    caption = " ".join(str(caption or "").split()).casefold()
    if re.fullmatch(r"1\s*k(?:g|gr?s?)?\.?", caption):
        return "kg"
    if re.fullmatch(r"1\s*l(?:t|ts|itro?s?)?\.?", caption) or caption.endswith("a 1 l."):
        return "L"
    return None


def carrefour_unit(product, price):
    """Price per kg or litre of a Carrefour product.

    The catalogue endpoint publishes pricePerUnit and "Gramaje leyenda de
    conversión" as flattened product lists; the search endpoint leaves
    pricePerUnit empty and nests both in properties, with the same amount inside
    "Precio x unidad" ("($7,300.00 x 1 L.)").
    """
    caption = next(iter(specification_values(product, "Gramaje leyenda de conversión")), None)
    amount = next((value for value in map(cents, specification_values(product, "pricePerUnit")) if value is not None), None)
    for text in specification_values(product, "Precio x unidad"):
        match = CARREFOUR_UNIT_PRICE.match(text)
        if match:
            caption = caption or match.group(2)
            if amount is None:
                amount = cents(match.group(1).replace(",", ""))
            break
    return unit_price(amount, carrefour_unit_label(caption), price)


def carrefour_products(data, seller_id=None):
    for product in data["products"]:
        for item in product.get("items") or []:
            offers = [
                {**(seller.get("commertialOffer") or {}), "seller": str(seller["sellerId"])}
                for seller in item.get("sellers") or []
                if seller_id is None or str(seller.get("sellerId")) == seller_id
            ]
            offers = [offer for offer in offers if offer.get("AvailableQuantity", 0) > 0 and (cents(offer.get("Price")) or 0) > 0]
            if not offers:
                continue
            offer = min(offers, key=lambda entry: cents(entry["Price"]))
            price = cents(offer["Price"])
            promos = []
            regular = cents(offer.get("ListPrice"))
            if regular and regular > price:
                before = f"{regular / 100:,.2f}".translate(str.maketrans(",.", ".,"))
                promos.append(promo_entry(
                    f"Rebaja incluida · antes ${before}", "direct",
                    percent=carrefour_percent(regular, price),
                ))
            highlights = offer.get("discountHighlights") or offer.get("DiscountHighLight") or []
            for highlight in highlights:
                name = highlight.get("name") if isinstance(highlight, dict) else highlight
                entry = label_promo(name)
                if entry:
                    promos.append(entry)
            teasers = (offer.get("PromotionTeasers") or offer.get("promotionTeasers")
                       or offer.get("teasers") or offer.get("Teasers")
                       or product.get("PromotionTeasers") or product.get("promotionTeasers") or product.get("teasers") or [])
            for teaser in teasers:
                label = teaser.get("name") or teaser.get("Name") or teaser.get("<Name>k__BackingField")
                entry = label_promo(label)
                if entry is None:
                    continue
                conditions = (teaser.get("conditions") or teaser.get("Conditions")
                              or teaser.get("<Conditions>k__BackingField") or {})
                condition_parameters = (conditions.get("parameters") or conditions.get("Parameters")
                                        or conditions.get("<Parameters>k__BackingField") or [])
                minimum_quantity = (conditions.get("minimumQuantity") or conditions.get("MinimumQuantity")
                                    or conditions.get("<MinimumQuantity>k__BackingField") or 0)
                general_values = (teaser.get("generalValues") or teaser.get("GeneralValues")
                                 or teaser.get("<GeneralValues>k__BackingField"))
                effects = (teaser.get("effects") or teaser.get("Effects")
                           or teaser.get("<Effects>k__BackingField") or {})
                discount = (effects.get("parameters") or effects.get("Parameters")
                            or effects.get("<Parameters>k__BackingField") or [])

                def parameter_value(parameter, key):
                    title = key.title()
                    return (parameter.get(key) or parameter.get(title)
                            or parameter.get("<" + title + ">k__BackingField"))

                params = {parameter_value(param, "name"): parameter_value(param, "value") for param in condition_parameters}
                effect = next((parameter_value(param, "value") for param in discount
                               if parameter_value(param, "name") == "PercentualDiscount"), None)
                percent = entry["percent"]
                # A second-unit teaser that names this SKU and whose total effect
                # is half the second unit discount (25% off the pair = 2nd at 50%).
                if (
                    entry["kind"] == "second" and percent and minimum_quantity == 2
                    and set(params) == {"SkuIdsList"} and not general_values
                    and str(item["itemId"]) in (params["SkuIdsList"] or "").split(",")
                    and len(discount) == 1 and cents(effect) == percent * 50
                ):
                    entry.update(group=2, price=(price * (200 - percent) + 50) // 100, estimated=True)
                promos.append(entry)
            clusters = product.get("productClusters") or {}
            if isinstance(clusters, list):
                clusters = {str(cluster.get("id")): cluster.get("name") for cluster in clusters if isinstance(cluster, dict)}
            for name in clusters.values():
                entry = label_promo(name)
                if entry:
                    promos.append(entry)
            categories = product.get("categories") or []
            if isinstance(categories, str):
                categories = [categories]
            yield {
                "store": "Carrefour", "id": str(item["itemId"]), "seller": offer["seller"], "price": price,
                "unit": carrefour_unit(product, price),
                "ean": barcode(item.get("ean")), "name": product["productName"],
                "image": next((image.get("imageUrl") for image in item.get("images") or []), None),
                "promos": dedupe_promos(promos), "categories": categories,
                "link": "https://www.carrefour.com.ar/" + product["linkText"] + "/p",
            }


def carrefour_percent(regular, price):
    return min(99, max(1, round((regular - price) * 100 / regular)))


PROMOTION_PAGE_SIZE = 60
# hasPromotion=true returns ~700 products and Monarca caps the page at 100.
MONARCA_PROMOTION_PAGE_SIZE = 100
MONARCA_PROMOTION_MAX_PAGES = 16
MONARCA_PAGE_TIMEOUT = 9
MONARCA_CATALOG_BUDGET = 18
MONARCA_FETCH_WORKERS = 8
CARREFOUR_PROMOTION_COUNT = 50
CARREFOUR_PROMOTION_WORKERS = 6
# Terms the store indexes for second-unit and NxM campaigns, plus one unfiltered
# page sorted by discount so plain price cuts show up too.
CARREFOUR_PROMOTION_QUERIES = ("", "2do al 50", "2do al 70", "2do al 80", "3x2", "4x3", "2x1", "segunda unidad")
STORE_HEADERS = {"User-Agent": "curl/8.5.0", "Accept": "*/*"}


def fetch_json(url, timeout):
    with urlopen(Request(url, headers=STORE_HEADERS), timeout=timeout) as response:
        return json.load(response)


def monarca_catalog_page(page):
    url = "https://api.monarcadigital.com.ar/products/search?" + urlencode({
        "page": page, "size": MONARCA_PROMOTION_PAGE_SIZE, "query": "", "hasPromotion": "true",
    })
    return fetch_json(url, MONARCA_PAGE_TIMEOUT)


def monarca_promotion_entries():
    """Every Monarca product with a direct, second-unit or NxM promo.

    The store answers hasPromotion=true with only the promoted products (a few
    hundred across pages of 100, the page size it caps), so every page is read
    in parallel within the page timeout instead of scanning the whole catalogue.
    """
    first = monarca_catalog_page(0).get("products") or {}
    content = list(first.get("content") or [])
    total_pages = int(first.get("totalPages") or 1)
    pages = list(range(1, min(total_pages, MONARCA_PROMOTION_MAX_PAGES)))
    deadline = time.monotonic() + MONARCA_CATALOG_BUDGET

    def fetch(page):
        if time.monotonic() > deadline:
            return []
        try:
            return list((monarca_catalog_page(page).get("products") or {}).get("content") or [])
        except (OSError, ValueError):
            return []

    if pages:
        with ThreadPoolExecutor(max_workers=min(MONARCA_FETCH_WORKERS, len(pages))) as pool:
            for page_content in pool.map(fetch, pages):
                content.extend(page_content)
    entries = []
    for raw in content:
        product = next(monarca_products({"products": {"content": [raw]}}), None)
        if not product or not any(promo["kind"] in PROMOTED_KINDS for promo in product["promos"]):
            continue
        category = raw.get("category") if isinstance(raw.get("category"), dict) else {}
        entries.append((category.get("description") or category.get("name") or "Otros", product))
    return entries


def carrefour_promotion_entries():
    def fetch(query):
        url = "https://www.carrefour.com.ar/api/io/_v/api/intelligent-search/product_search?" + urlencode({
            "count": CARREFOUR_PROMOTION_COUNT, "query": query, "sort": "discount:desc",
        }, quote_via=quote)
        try:
            return fetch_json(url, 8)
        except (OSError, ValueError):
            return {"products": []}

    with ThreadPoolExecutor(max_workers=min(CARREFOUR_PROMOTION_WORKERS, len(CARREFOUR_PROMOTION_QUERIES))) as pool:
        results = list(pool.map(fetch, CARREFOUR_PROMOTION_QUERIES))
    entries, seen = [], set()
    for data in results:
        for product in carrefour_products(data, seller_id="1"):
            if product["id"] in seen:
                continue
            if not any(promo["kind"] in PROMOTED_KINDS for promo in product["promos"]):
                continue
            seen.add(product["id"])
            entries.append((_carrefour_category(product), product))
    return entries


def product_deal_key(entry):
    promos = entry[1]["promos"]
    kinds = [FEED_KIND_ORDER[promo["kind"]] for promo in promos]
    percents = [promo["percent"] or 0 for promo in promos]
    return (min(kinds) if kinds else len(FEED_KIND_ORDER), -max(percents, default=0), entry[1]["name"])


def promotion_section(store, page, entries):
    """One page of the already-filtered feed, biggest deals first."""
    ordered = sorted(entries, key=product_deal_key)
    counts = {kind: 0 for kind in PROMO_KIND_ORDER}
    for _, product in ordered:
        for kind in {promo["kind"] for promo in product["promos"]}:
            counts[kind] += 1
    start = page * PROMOTION_PAGE_SIZE
    window = ordered[start:start + PROMOTION_PAGE_SIZE]
    categories = {}
    for name, product in window:
        categories.setdefault(name, []).append(product)
    return {
        "store": store, "page": page,
        "hasMore": len(ordered) > start + PROMOTION_PAGE_SIZE,
        "counts": counts,
        "categories": [{"name": name, "products": items} for name, items in categories.items()],
    }


@lru_cache(maxsize=8)
def promotion_entries(store, cache_window):
    return monarca_promotion_entries() if store == "Monarca" else carrefour_promotion_entries()


@lru_cache(maxsize=128)
def promotion_catalog(cache_window, page=0, store=None):
    selected = (store,) if store else STORES
    result = []
    with ThreadPoolExecutor(max_workers=len(selected)) as pool:
        tasks = {pool.submit(promotion_section, name, page, promotion_entries(name, cache_window)): name
                 for name in selected}
        for task in as_completed(tasks):
            name = tasks[task]
            try:
                result.append(task.result())
            except (OSError, ValueError, KeyError, TypeError):
                result.append({"store": name, "page": page, "error": True})
    return sorted(result, key=lambda item: STORES.index(item["store"]))


def _carrefour_category(product):
    paths = product.get("categories") or []
    for path in reversed(paths):
        parts = [unquote(part).strip() for part in str(path).split("/") if part.strip()]
        if parts:
            return parts[-1].replace("-", " ").title()
    name = product.get("name", "").casefold()
    choices = (
        ("Almacén", ("yerba", "azucar", "arroz", "fideo", "galletita", "conserva")),
        ("Bebidas", ("bebida", "gaseosa", "agua", "cerveza", "vino")),
        ("Lácteos y frescos", ("leche", "queso", "yogur", "carne", "fruta", "verdura")),
        ("Limpieza", ("detergente", "lavandina", "limpieza")),
        ("Perfumería", ("shampoo", "perfumer", "higiene")),
        ("Mascotas", ("mascota", "perro", "gato")),
        ("Hogar", ("hogar", "bazar", "textil")),
    )
    for category, terms in choices:
        if any(term in name for term in terms):
            return category
    return "Otros"


@lru_cache(maxsize=128)
def search_store(store, query, cache_window):
    if store == "Monarca":
        url = "https://api.monarcadigital.com.ar/products/search?" + urlencode({"page": 0, "size": 16, "query": query})
        parse = monarca_products
    else:
        url = "https://www.carrefour.com.ar/api/io/_v/api/intelligent-search/product_search?" + urlencode({"count": 16, "query": query}, quote_via=quote)
        parse = carrefour_products
    headers = {"User-Agent": "curl/8.5.0", "Accept": "*/*"}
    with urlopen(Request(url, headers=headers), timeout=8) as response:
        products = list(parse(json.load(response)))
    if store == "Monarca":
        seen = {product["id"] for product in products}
        terms = monarca_search_terms(query)
        for term in terms:
            alternate_url = "https://api.monarcadigital.com.ar/products/search?" + urlencode({"page": 0, "size": 16, "query": term})
            with urlopen(Request(alternate_url, headers=headers), timeout=8) as response:
                for product in monarca_products(json.load(response)):
                    if product["id"] not in seen:
                        products.append(product)
                        seen.add(product["id"])
    if store == "Carrefour" and not products:
        # Intelligent Search sometimes returns zero hits for broad terms such as "azucar".
        fallback = "https://www.carrefour.com.ar/api/catalog_system/pub/products/search?" + urlencode({"ft": query}, quote_via=quote)
        with urlopen(Request(fallback, headers=headers), timeout=8) as response:
            products = list(carrefour_products({"products": json.load(response)}))
    return products


def monarca_search_terms(query):
    normalized = query.casefold().replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u")
    if "papel" in normalized and any(word in normalized for word in ("higienico", "higienica", "rollo")):
        return ["papel hoja", "papel higienico"] if "papel hoja" not in normalized else ["papel higienico"]
    return []


PICKUP_CHANNEL = "pickup-in-point"


def channel_options(logistics, channel):
    """Cheapest fee per window of one delivery channel, with its store name.

    The SLA-level price is not the fee: the simulation puts it on each window,
    so windows are what both channels compare.
    """
    options = {}
    for sla in logistics.get("slas") or []:
        if sla.get("deliveryChannel") != channel:
            continue
        couriers = tuple(sorted({entry.get("courierId") or "" for entry in sla.get("deliveryIds") or []}))
        name = None
        if channel == PICKUP_CHANNEL:
            name = (sla.get("pickupStoreInfo") or {}).get("friendlyName") or sla.get("name")
        windows = sla.get("availableDeliveryWindows") or ([sla["deliveryWindow"]] if sla.get("deliveryWindow") else [])
        for window in windows:
            price = window.get("price")
            if type(price) is int and price >= 0:
                key = (sla["id"], couriers, window["startDateUtc"], window["endDateUtc"])
                options[key] = (price + (window.get("tax") or 0), name)
    return options


def shared_option(window_maps):
    """Cheapest window every item is offered at the same fee, with its store
    name. Matching fees on a shared courier/slot describe the same service;
    different fees have no verified total, so they are dropped."""
    shared_windows = set.intersection(*(set(options) for options in window_maps))
    candidates = [
        (window_maps[0][key][0], key[2], window_maps[0][key][1])
        for key in shared_windows
        if all(options[key][0] == window_maps[0][key][0] for options in window_maps)
    ]
    return min(candidates, key=lambda entry: (entry[0], entry[1])) if candidates else (None, None, None)


def quote_carrefour(items, postal_code):
    request = Request(
        "https://www.carrefour.com.ar/api/checkout/pub/orderForms/simulation",
        data=json.dumps({"items": items, "postalCode": postal_code, "country": "ARG"}).encode(),
        headers={"User-Agent": "curl/8.5.0", "Accept": "*/*", "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=14) as response:
        data = json.load(response)
    products = data["items"]
    logistics = {entry["itemIndex"]: entry for entry in data["logisticsInfo"]}
    available = len(products) == len(items) and all(
        product.get("availability") == "available" and product.get("quantity") == original["quantity"]
        and str(product.get("id")) == original["id"]
        for product, original in zip(products, items)
    )
    if not available:
        return {"available": False}
    window_maps = [channel_options(logistics.get(index, {}), "delivery") for index in range(len(items))]
    shipping, starts, _ = shared_option(window_maps)
    pickup_price, pickup_starts, pickup_name = shared_option(
        [channel_options(logistics.get(index, {}), PICKUP_CHANNEL) for index in range(len(items))]
    )
    lines = []
    for product in products:
        line_total = (product.get("priceDefinition") or {}).get("total")
        if type(line_total) is not int or line_total < 0:
            raise ValueError("Missing quote total")
        lines.append({
            "total": line_total,
            "discount": line_total < product["listPrice"] * product["quantity"]
            if type(product.get("listPrice")) is int else bool(product.get("priceTags")),
        })
    return {
        "available": True, "shipping": shipping, "starts": starts, "lines": lines,
        # Pickup is the free alternative to delivery at the Tandil store; null
        # when no window is common to every item.
        "pickup": ({"price": pickup_price, "starts": pickup_starts, "name": pickup_name}
                   if pickup_price is not None else None),
    }


def parse_quote(payload):
    items = payload["items"]
    postal_code = payload["postalCode"]
    if not isinstance(postal_code, str) or not re.fullmatch(r"(?:[0-9]{4}|[A-Z][0-9]{4}[A-Z]{3})", postal_code):
        raise ValueError("Invalid postcode")
    if not isinstance(items, list) or not 1 <= len(items) <= 60:
        raise ValueError("Invalid items")
    for item in items:
        if (
            not isinstance(item, dict)
            or not re.fullmatch(r"[0-9]{1,20}", str(item.get("id", "")))
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", str(item.get("seller", "")))
            or type(item.get("quantity")) is not int or not 1 <= item["quantity"] <= 99
        ):
            raise ValueError("Invalid item")
    return [{"id": str(i["id"]), "seller": str(i["seller"]), "quantity": i["quantity"]} for i in items], postal_code


class Handler(BaseHTTPRequestHandler):
    def send(self, status, content_type, body, cache_control=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if cache_control:
            self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload, status=200, cache_control=None):
        self.send(status, "application/json; charset=utf-8",
                  json.dumps(payload, ensure_ascii=False).encode(), cache_control)

    def respond(self, action):
        """Answer with JSON even when an unexpected store payload breaks the parse."""
        try:
            action()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            try:
                self.send_json({"error": "Error inesperado en el servidor."}, 500)
            except OSError:
                pass

    def do_POST(self):
        self.respond(self.handle_quote)

    def do_GET(self):
        self.respond(self.handle_get)

    def handle_quote(self):
        if urlsplit(self.path).path != "/api/quote":
            self.send_json({"error": "Ruta desconocida."}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 12000:
                raise ValueError("Invalid length")
            items, postal_code = parse_quote(json.loads(self.rfile.read(length)))
        except (ValueError, KeyError, TypeError):
            self.send_json({"error": "Revisá el código postal y las cantidades."}, 400)
            return
        try:
            self.send_json(quote_carrefour(items, postal_code))
        except (OSError, ValueError, KeyError, TypeError):
            self.send_json({"error": "Carrefour no pudo cotizar esta compra."}, 502)

    def handle_get(self):
        url = urlsplit(self.path)
        assets = {
            "/": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/planning.js": ("planning.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
            "/canasta.svg": ("canasta.svg", "image/svg+xml"),
            "/fonts/bricolage-grotesque-latin.woff2": ("fonts/bricolage-grotesque-latin.woff2", "font/woff2"),
        }
        if url.path in assets:
            name, mime = assets[url.path]
            content_type = mime + "; charset=utf-8" if mime != "font/woff2" else mime
            self.send(200, content_type, (ROOT / "public" / name).read_bytes())
            return
        if url.path == "/api/promotions":
            try:
                params = parse_qs(url.query)
                page = int(params.get("page", ["0"])[0])
                store = params.get("store", [None])[0]
                if not 0 <= page <= 100 or (store is not None and store not in STORES):
                    raise ValueError("Invalid promotion page or store")
            except (TypeError, ValueError):
                self.send_json({"error": "Página o supermercado inválido."}, 400)
                return
            catalog = promotion_catalog(int(time.time() // 600), page, store)
            self.send_json({"stores": catalog}, cache_control=PROMOTIONS_CACHE)
            return
        if url.path != "/api/search":
            self.send_json({"error": "Ruta desconocida."}, 404)
            return
        query = parse_qs(url.query).get("q", [""])[0].strip()
        if not 2 <= len(query) <= 100:
            self.send_json({"error": "Ingresá entre 2 y 100 caracteres."}, 400)
            return
        products, errors = [], []
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = {pool.submit(search_store, store, query.lower(), int(time.time() // 120)): store for store in STORES}
            for task in as_completed(tasks):
                try:
                    products.extend(task.result())
                except (OSError, ValueError, KeyError, TypeError):
                    errors.append(tasks[task])
        status = 502 if len(errors) == len(STORES) else 200
        # A partial answer is not cached at the edge so the failed store retries.
        self.send_json({"products": products, "errors": errors}, status,
                       cache_control=SEARCH_CACHE if status == 200 and not errors else None)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Comparador local de Monarca y Carrefour")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8000, type=int)
    args = parser.parse_args()
    print(f"Changuito Tandil · http://{args.host}:{args.port}", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
