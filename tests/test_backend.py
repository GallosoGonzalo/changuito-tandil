"""Backend behaviour tests for the promo normalization and the HTTP API.

Run from the repository root with:

    python3 -m unittest discover -s tests -p 'test_*.py' -v

Labels and payload fragments come from the live Monarca and Carrefour Tandil
responses (see README) so the parsers are pinned to real strings, not to
invented ones. Nothing here touches the network: the HTTP tests patch the
store functions and serve on a local ephemeral port.
"""

from datetime import datetime, timedelta
import json
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app

TODAY = datetime.now(app.TANDIL)
TOMORROW = (TODAY + timedelta(days=1)).date()
WEEKDAY = TODAY.isoweekday()
NEXT_WEEKDAY = TOMORROW.isoweekday()


def monarca_dates(start=None, end=None):
    start = start or (TODAY - timedelta(hours=1))
    end = end or (TODAY + timedelta(hours=1))
    return start.strftime("%d/%m/%Y %H:%M:%S"), end.strftime("%d/%m/%Y %H:%M:%S")


def monarca_payload(promotions, price=1450.0, barcode="7790070505507"):
    start, end = monarca_dates()
    return {
        "products": {"content": [{
            "id": 217487, "price": price, "barcode": barcode,
            "description": "GARRAPIÑADAS MANI", "brand": "MONARCA", "presentation": "200g",
            "category": {"id": 1, "description": "ALMACEN"},
            "featuredImage": {"path": "https://example.test/1.png"},
            "promotions": [
                {"fromDate": start, "dateTo": end, **promotion} for promotion in promotions
            ],
        }]},
    }


def monarca_promo(**overrides):
    promo = {
        "type": "PERCENTAGE_OFF", "productQuantity": 1, "quantityToBill": None,
        "percentageOff": 20.0, "totalPrice": "1160.00", "unitPrice": "1160.00",
        "weekDays": [], "content": "PRODUCTO EN PROMO 20% DE DESCUENTO", "title": None,
    }
    promo.update(overrides)
    return promo


TARAGUI_TEASER = {
    "name": "PROMO-2do al 50% Max 8 unidades Combinable NESCAFE-Reg-2-50-Gigante10 al 17.12",
    "conditions": {"parameters": [{"name": "SkuIdsList", "value": "34979,1234"}], "minimumQuantity": 2},
    "effects": {"parameters": [{"name": "PercentualDiscount", "value": "25"}]},
    "generalValues": [],
}
CARD_TEASER = {
    "name": "Tarjeta Carrefour 15%",
    "conditions": {
        "parameters": [{"name": "RestrictionsBins", "value": "507858,858110"}],
        "minimumQuantity": 0,
    },
    "effects": {"parameters": [{"name": "PercentualDiscount", "value": "15"}]},
    "generalValues": [],
}


def carrefour_payload(teasers=None, price=5700, list_price=None, clusters=None, product_fields=None):
    return {"products": [{
        "productName": "Yerba mate Taragüi con palo origen controlado 1 kg.",
        "linkText": "yerba-mate-taragui-con-palo-origen-controlado-1-kg",
        "categories": ["/Almacen/Yerbas/"],
        "productClusters": clusters or {},
        **(product_fields or {}),
        "items": [{
            "itemId": "34979", "ean": "7790070505507",
            "images": [{"imageUrl": "https://example.test/34979.jpg"}],
            "sellers": [{"sellerId": "1", "commertialOffer": {
                "Price": price,
                "ListPrice": price if list_price is None else list_price,
                "AvailableQuantity": 10,
                "discountHighlights": [],
                "teasers": [TARAGUI_TEASER, CARD_TEASER] if teasers is None else teasers,
            }}],
        }],
    }]}


def product(name, promos, store="Monarca"):
    return {"store": store, "id": name, "name": name, "price": 1000, "promos": promos}


def monarca_unit_payload(price=2499.0, **fields):
    """One Monarca catalogue product with the unit-price fields under test."""
    payload = monarca_payload([])
    payload["products"]["content"][0].update({"price": price, **fields})
    return payload


def window(start, end, price=0, tax=0):
    return {"startDateUtc": start, "endDateUtc": end, "price": price, "lisPrice": price, "tax": tax}


def sla(identifier, channel, windows, courier="0057_DOM", friendly_name=None):
    entry = {
        "id": identifier, "deliveryChannel": channel, "name": identifier,
        "deliveryIds": [{"courierId": courier}],
        "price": 0, "listPrice": 0, "tax": 0,
        "availableDeliveryWindows": windows,
    }
    if channel == "pickup-in-point":
        entry["pickupStoreInfo"] = {"isPickupStore": True, "friendlyName": friendly_name}
        entry["pickupPointId"] = "carrefourar0057_0057PR"
    return entry


# Carrefour simulation for SKU 34979 at CP 7000: $3.990 delivery windows and a
# free pickup point (Drive 0057PR, "Carrefour Maxi Tandil").
DELIVERY_WINDOWS = [
    window("2026-12-14T18:00:00+00:00", "2026-12-14T20:30:59+00:00", 399000),
    window("2026-12-14T14:00:00+00:00", "2026-12-14T18:00:59+00:00", 399000),
]
PICKUP_WINDOWS = [
    window("2026-12-15T10:00:00+00:00", "2026-12-15T14:00:59+00:00"),
    window("2026-12-14T14:00:00+00:00", "2026-12-14T18:00:59+00:00"),
]


def delivery_sla():
    return sla("Envío a Domicilio", "delivery", DELIVERY_WINDOWS)


def pickup_sla(windows=None, friendly_name="Carrefour Maxi Tandil"):
    return sla("Drive (0057PR)", "pickup-in-point", PICKUP_WINDOWS if windows is None else windows,
               courier="0057_DRV", friendly_name=friendly_name)


def simulation_payload(slas_per_item, quantity=2, price=5300, list_price=5700):
    return {
        "items": [{
            "id": "34979", "seller": "1", "quantity": quantity, "availability": "available",
            "priceDefinition": {"total": price * quantity}, "listPrice": list_price, "priceTags": [],
        } for _ in slas_per_item],
        "logisticsInfo": [{"itemIndex": index, "slas": slas} for index, slas in enumerate(slas_per_item)],
    }


class FakeResponse:
    """Stand-in for the store HTTP response so the quote runs without network."""

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self, *args):
        return json.dumps(self.payload).encode()


class LabelNormalizationTests(unittest.TestCase):
    def test_second_unit_labels(self):
        for label, percent in (
            ("2do al 50%", 50),
            ("2 do al 70", 70),
            ("Hasta 2do70", 70),
            ("Hasta 2do80", 80),
            ("Hasta 2 do al 80 // Hasta 2 x 1 en seleccionados de tu compra del super", 80),
            ("HASTA 2 DO AL 80% DE DESCUENTO EN TU COMPRA DE SUPERMERCADO", 80),
            ("2da al 70% en seleccionados de verano", 70),
            ("2DA UNIDAD CON 50% DE DESCUENTO COMB COMO QUIERAS", 50),
            ("80% de descuento en la segunda unidad y 3 cuotas sin interés en TODOS los productos", 80),
            ("COMPRA 2, LLEVA LA 2DA UNIDAD CON 40% DE DESCUENTO", 40),
        ):
            with self.subTest(label=label):
                entry = app.label_promo(label)
                self.assertEqual(entry["kind"], "second")
                self.assertEqual(entry["percent"], percent)
                self.assertEqual(entry["short"], f"2da al {percent}%")
                self.assertEqual(entry["label"], label)

    def test_nxm_labels(self):
        for label, n, m in (
            ("3x2", 3, 2),
            ("4x3", 4, 3),
            ("PROMO-2x1 Iguales-Reg-2-100-FdsBelleza", 2, 1),
            ("COMPRA 3 PRODUCTOS IGUALES Y SOLO PAGAS 2", 3, 2),
        ):
            with self.subTest(label=label):
                entry = app.label_promo(label)
                self.assertEqual((entry["kind"], entry["n"], entry["m"]), ("nxm", n, m))
                self.assertEqual(entry["short"], f"{n}×{m}")

    def test_direct_labels(self):
        for label, percent in (
            ("10% de descuento", 10),
            ("PRODUCTO EN PROMO 20% DE DESCUENTO", 20),
            ("35% DE DESCUENTO - MIN COMPRA $30000 - MAX 2 UDS.", 35),
            ("50% DE DESCUENTO (PROD. PROXIMO A VENCER)", 50),
        ):
            with self.subTest(label=label):
                entry = app.label_promo(label)
                self.assertEqual((entry["kind"], entry["percent"]), ("direct", percent))
                self.assertEqual(entry["short"], f"-{percent}%")

    def test_bank_promos_are_removed(self):
        for label in (
            "Tarjeta Carrefour 15%",
            "35% Off Tarjeta Carrefour o Cuenta digital Max 8  10 al 17.12 ",
            "25% o 35% OFF con Plus BSF",
            "20% de descuento con MODO",
            "15% con tarjeta de débito",
            "10% pagando con Mercado Pago",
        ):
            with self.subTest(label=label):
                self.assertIsNone(app.label_promo(label))

    def test_generic_campaigns_are_not_invented(self):
        for label in (
            "Hasta 35% off en productos seleccionados de Almacén",
            "25% de descuento en la unidad de productos seleccionados de café, cacao, cereales",
            "AS FOOD - 10.6 AL 17.6 - 35% EN SELECCIONADOS",
            "Exclusivos Online: Hasta 50% OFF",
            "Food Completo (Collaborative Ads)",
            "",
        ):
            with self.subTest(label=label):
                self.assertIsNone(app.label_promo(label))

    def test_limits_come_from_the_label(self):
        self.assertEqual(app.label_promo("20% DE DESCUENTO (MAX 3 UNIDADES)")["limit"], 3)
        self.assertEqual(app.label_promo("PROMO-2do al 50% Max 8 unidades Combinable")["limit"], 8)
        self.assertIsNone(app.label_promo("10% de descuento")["limit"])

    def test_dedupe_keeps_the_best_verified_price(self):
        cheap = app.promo_entry("PRODUCTO EN PROMO 20% DE DESCUENTO", "direct", percent=20)
        cheap["price"] = 1160
        pricey = app.promo_entry("20% DE DESCUENTO (MAX 3 UNIDADES)", "direct", percent=20)
        pricey["price"] = 1200
        only_label = app.promo_entry("OTRA VEZ 20% DE DESCUENTO", "direct", percent=20)
        entries = app.dedupe_promos([only_label, pricey, cheap])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["price"], 1160)


class MonarcaPromoTests(unittest.TestCase):
    def promo(self, **overrides):
        product = next(app.monarca_products(monarca_payload([monarca_promo(**overrides)])))
        return product

    def test_direct_discount_sets_price(self):
        product = self.promo()
        [entry] = product["promos"]
        self.assertEqual(entry["kind"], "direct")
        self.assertEqual(entry["percent"], 20)
        self.assertEqual(entry["short"], "-20%")
        self.assertEqual(entry["price"], 116000)
        self.assertEqual(entry["group"], 1)
        self.assertFalse(entry["estimated"])
        self.assertIsInstance(entry["until"], int)
        self.assertEqual(entry["until"], entry["expires"])

    def test_second_unit_promo(self):
        promo = self.promo(
            type="PERCENTAGE_N_OFF", productQuantity=2, percentageOff=50.0,
            totalPrice="2175.00", content="COMPRA 2, LLEVA LA 2DA UNIDAD CON 50% DE DESCUENTO",
        )
        [entry] = promo["promos"]
        self.assertEqual((entry["kind"], entry["percent"]), ("second", 50))
        self.assertEqual(entry["short"], "2da al 50%")
        self.assertEqual(entry["group"], 2)
        self.assertEqual(entry["price"], 217500)

    def test_nxm_promo(self):
        product = self.promo(
            type="NXM", productQuantity=3, quantityToBill=2, percentageOff=None,
            totalPrice="5798.00", content="COMPRA 3 PRODUCTOS IGUALES Y SOLO PAGAS 2",
        )
        [entry] = product["promos"]
        self.assertEqual((entry["kind"], entry["n"], entry["m"]), ("nxm", 3, 2))
        self.assertEqual(entry["short"], "3×2")
        self.assertEqual((entry["group"], entry["price"]), (3, 579800))

    def test_fixed_price_promo_has_no_estimated_price(self):
        product = self.promo(
            type="PXQ", productQuantity=2, percentageOff=None,
            totalPrice="2499.00", content="APROVECHA EL PRECIO ESPECIAL 2x $2499",
        )
        [entry] = product["promos"]
        self.assertEqual(entry["kind"], "other")
        self.assertIsNone(entry["price"])
        self.assertTrue(entry["estimated"])

    def test_bank_promo_is_not_returned(self):
        product = self.promo(content="20% DE DESCUENTO CON TARJETA CARREFOUR")
        self.assertEqual(product["promos"], [])

    def test_week_days_gate_the_promo_price(self):
        today = self.promo(weekDays=[WEEKDAY])
        tomorrow = self.promo(weekDays=[NEXT_WEEKDAY])
        every_day = self.promo(weekDays=[])
        self.assertEqual(today["promos"][0]["price"], 116000)
        self.assertIsNone(tomorrow["promos"][0]["price"])
        self.assertEqual(tomorrow["promos"][0]["weekDays"], [NEXT_WEEKDAY])
        self.assertEqual(tomorrow["promos"][0]["label"], "PRODUCTO EN PROMO 20% DE DESCUENTO")
        self.assertEqual(every_day["promos"][0]["price"], 116000)

    def test_week_day_names_are_read(self):
        names = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
        allowed = self.promo(weekDays=[names[WEEKDAY - 1]])
        denied = self.promo(weekDays=[names[NEXT_WEEKDAY - 1]])
        self.assertEqual(allowed["promos"][0]["price"], 116000)
        self.assertIsNone(denied["promos"][0]["price"])

    def test_unreadable_week_days_never_apply_a_price(self):
        product = self.promo(weekDays=[{"day": "feriado"}])
        self.assertIsNone(product["promos"][0]["price"])

    def test_expired_promo_keeps_the_chip_without_price(self):
        start, end = monarca_dates(TODAY - timedelta(days=3), TODAY - timedelta(days=2))
        product = next(app.monarca_products(monarca_payload([
            monarca_promo(fromDate=start, dateTo=end),
        ])))
        [entry] = product["promos"]
        self.assertIsNone(entry["until"])
        self.assertIsNone(entry["price"])


class CarrefourPromoTests(unittest.TestCase):
    def test_second_unit_teaser_price_and_bank_removal(self):
        [product] = list(app.carrefour_products(carrefour_payload()))
        shorts = [entry["short"] for entry in product["promos"]]
        self.assertEqual(shorts, ["2da al 50%"])
        [entry] = product["promos"]
        self.assertEqual((entry["kind"], entry["percent"], entry["group"]), ("second", 50, 2))
        self.assertEqual(entry["limit"], 8)
        self.assertEqual(entry["price"], (product["price"] * 150 + 50) // 100)
        self.assertTrue(entry["estimated"])

    def test_bank_only_promo_leaves_no_promos(self):
        [product] = list(app.carrefour_products(carrefour_payload(teasers=[CARD_TEASER])))
        self.assertEqual(product["promos"], [])

    def test_direct_rebaja_is_computed_from_list_price(self):
        [product] = list(app.carrefour_products(carrefour_payload(teasers=[], price=3630, list_price=6600)))
        [entry] = product["promos"]
        self.assertEqual(entry["kind"], "direct")
        self.assertEqual(entry["percent"], 45)
        self.assertEqual(entry["short"], "-45%")
        self.assertEqual(entry["label"], "Rebaja incluida · antes $6.600,00")
        self.assertIsNone(entry["price"])

    def test_cluster_promos_are_normalized_and_deduplicated(self):
        clusters = {
            "22818": "2DO AL 50% EN PRODUCTOS SELECCIONADOS DE Gaseosas, Galletitas, Arroz, Yerbas y más",
            "22071": "Hasta 35% off en productos seleccionados de Almacén",
            "2058": "Food Completo (Collaborative Ads)",
        }
        [product] = list(app.carrefour_products(carrefour_payload(teasers=[], clusters=clusters)))
        self.assertEqual([entry["short"] for entry in product["promos"]], ["2da al 50%"])
        self.assertEqual(product["promos"][0]["kind"], "second")

    def test_seller_filter_keeps_only_carrefour(self):
        payload = carrefour_payload()
        payload["products"][0]["items"][0]["sellers"].append({
            "sellerId": "maxihome271", "commertialOffer": {"Price": 100, "ListPrice": 100, "AvailableQuantity": 9},
        })
        [product] = list(app.carrefour_products(payload, seller_id="1"))
        self.assertEqual(product["seller"], "1")
        self.assertEqual(product["price"], 570000)


class UnitPriceTests(unittest.TestCase):
    """S1: the unit price the store publishes, or null when it is not verifiable.

    Fixtures are the real field shapes: Monarca publishes priceByUnity (pesos)
    with referenceUnit ("1 kg", "1 lts", "1 uds"); Carrefour flattens
    pricePerUnit and "Gramaje leyenda de conversión" at the catalogue product
    root and nests them in properties on the search endpoint, where pricePerUnit
    is empty and "Precio x unidad" carries "($7,300.00 x 1 L.)".
    """

    def monarca_unit(self, **fields):
        [product] = list(app.monarca_products(monarca_unit_payload(**fields)))
        return product["unit"]

    def carrefour_unit(self, price=2200, **product_fields):
        payload = carrefour_payload(teasers=[], price=price, product_fields=product_fields)
        [product] = list(app.carrefour_products(payload))
        return product["unit"]

    def test_monarca_unit_price_and_label(self):
        for reference, label in (("1 kg", "kg"), ("1 lts", "L"), ("1 uds", "un")):
            with self.subTest(reference_unit=reference):
                self.assertEqual(
                    self.monarca_unit(priceByUnity=4998.0, referenceUnit=reference),
                    {"price": 499800, "label": label},
                )

    def test_monarca_unknown_units_are_null(self):
        for reference in ("1 mts", "100 ml", "", None):
            with self.subTest(reference_unit=reference):
                self.assertIsNone(self.monarca_unit(priceByUnity=4998.0, referenceUnit=reference))
        self.assertIsNone(self.monarca_unit(referenceUnit="1 kg"))

    def test_monarca_implausible_unit_price_is_null(self):
        self.assertIsNone(self.monarca_unit(priceByUnity=49980000.0, referenceUnit="1 kg"))

    def test_carrefour_catalogue_unit_price(self):
        self.assertEqual(
            self.carrefour_unit(pricePerUnit=["4400.00"], **{"Gramaje leyenda de conversión": ["1 K."]}),
            {"price": 440000, "label": "kg"},
        )

    def test_carrefour_search_unit_price(self):
        properties = [
            {"name": "Precio x unidad", "values": ["($7,300.00 x 1 L.)"]},
            {"name": "Gramaje leyenda de conversión", "values": ["1 L."]},
            {"name": "pricePerUnit", "values": []},
        ]
        self.assertEqual(
            self.carrefour_unit(price=1992.9, properties=properties),
            {"price": 730000, "label": "L"},
        )

    def test_carrefour_conversion_caption_is_a_litre(self):
        self.assertEqual(
            self.carrefour_unit(pricePerUnit=["7300.00"], **{"Gramaje leyenda de conversión": ["CENT. CUB.- A 1 L."]}),
            {"price": 730000, "label": "L"},
        )

    def test_carrefour_unknown_units_are_null(self):
        for leyenda in (["1 U."], ["100 G."], []):
            with self.subTest(leyenda=leyenda):
                self.assertIsNone(
                    self.carrefour_unit(pricePerUnit=["836.25"], **{"Gramaje leyenda de conversión": leyenda})
                )

    def test_carrefour_implausible_unit_price_is_null(self):
        self.assertIsNone(
            self.carrefour_unit(pricePerUnit=["4400000.00"], **{"Gramaje leyenda de conversión": ["1 K."]})
        )


class PickupQuoteTests(unittest.TestCase):
    """S2: the free pickup point rides along with the delivery quote."""

    def quote(self, slas_per_item):
        payload = simulation_payload(slas_per_item)
        items = [{"id": "34979", "seller": "1", "quantity": 2}] * len(slas_per_item)
        with mock.patch.object(app, "urlopen", lambda *args, **kwargs: FakeResponse(payload)):
            return app.quote_carrefour(items, "7000")

    def test_delivery_is_unchanged_and_pickup_is_added(self):
        quote = self.quote([[delivery_sla(), pickup_sla()]])
        self.assertTrue(quote["available"])
        self.assertEqual(quote["shipping"], 399000)
        self.assertEqual(quote["starts"], "2026-12-14T14:00:00+00:00")
        self.assertEqual(
            quote["pickup"],
            {"price": 0, "starts": "2026-12-14T14:00:00+00:00", "name": "Carrefour Maxi Tandil"},
        )

    def test_no_pickup_sla_returns_null(self):
        quote = self.quote([[delivery_sla()]])
        self.assertEqual(quote["shipping"], 399000)
        self.assertIsNone(quote["pickup"])

    def test_pickup_must_be_offered_for_every_item(self):
        other_store = pickup_sla(windows=[window("2026-12-20T13:00:00+00:00", "2026-12-20T18:00:59+00:00")])
        quote = self.quote([[delivery_sla(), pickup_sla()], [delivery_sla(), other_store]])
        self.assertIsNone(quote["pickup"])
        self.assertEqual(quote["shipping"], 399000)

    def test_pickup_keeps_only_windows_shared_by_every_item(self):
        later = [window("2026-12-16T10:00:00+00:00", "2026-12-16T14:00:59+00:00")]
        quote = self.quote([[delivery_sla(), pickup_sla()], [pickup_sla(windows=[PICKUP_WINDOWS[0]] + later)]])
        self.assertEqual(
            quote["pickup"],
            {"price": 0, "starts": "2026-12-15T10:00:00+00:00", "name": "Carrefour Maxi Tandil"},
        )


class MonarcaPromotionQueryTests(unittest.TestCase):
    """S3: the promotions feed asks Monarca for hasPromotion=true pages."""

    def test_pages_are_requested_with_has_promotion(self):
        urls = []

        def fake_fetch(url, timeout):
            urls.append(url)
            return {"products": {"content": monarca_payload([monarca_promo()])["products"]["content"],
                                 "totalPages": 3}}

        with mock.patch.object(app, "fetch_json", fake_fetch):
            entries = app.monarca_promotion_entries()
        self.assertEqual(len(urls), 3)
        self.assertEqual({url.split("page=")[1].split("&")[0] for url in urls}, {"0", "1", "2"})
        for url in urls:
            with self.subTest(url=url):
                self.assertIn("hasPromotion=true", url)
                self.assertIn("size=100", url)
        # The feed keeps its (category, product) shape, one entry per page here.
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0][0], "ALMACEN")
        self.assertEqual(entries[0][1]["store"], "Monarca")


class PromotionFeedTests(unittest.TestCase):
    def entries(self):
        second = product("second", [app.promo_entry("2do al 70%", "second", percent=70)])
        direct = product("direct", [app.promo_entry("10% de descuento", "direct", percent=10)])
        bigger = product("bigger", [app.promo_entry("50% de descuento", "direct", percent=50)])
        return [("Almacén", direct), ("Bebidas", second), ("Almacén", bigger)]

    def test_second_unit_deals_come_first(self):
        section = app.promotion_section("Monarca", 0, self.entries())
        names = [item["name"] for category in section["categories"] for item in category["products"]]
        self.assertEqual(names, ["second", "bigger", "direct"])
        self.assertEqual(section["counts"], {"direct": 2, "second": 1, "nxm": 0, "other": 0})

    def test_pages_are_sliced_with_has_more(self):
        entries = [("Almacén", product(f"p{index}", [app.promo_entry("10% de descuento", "direct", percent=10)]))
                   for index in range(app.PROMOTION_PAGE_SIZE + 1)]
        first = app.promotion_section("Monarca", 0, entries)
        second = app.promotion_section("Monarca", 1, entries)
        self.assertEqual(len(first["categories"][0]["products"]), app.PROMOTION_PAGE_SIZE)
        self.assertTrue(first["hasMore"])
        self.assertEqual(len(second["categories"][0]["products"]), 1)
        self.assertFalse(second["hasMore"])

    def test_store_without_entries_is_an_empty_page(self):
        section = app.promotion_section("Carrefour", 0, [])
        self.assertEqual(section["categories"], [])
        self.assertFalse(section["hasMore"])


class ParseQuoteTests(unittest.TestCase):
    def payload(self, **overrides):
        payload = {"postalCode": "7000", "items": [{"id": "34979", "seller": "1", "quantity": 2}]}
        payload.update(overrides)
        return payload

    def test_valid_payload_is_normalized(self):
        items, postal_code = app.parse_quote(self.payload())
        self.assertEqual(items, [{"id": "34979", "seller": "1", "quantity": 2}])
        self.assertEqual(postal_code, "7000")

    def test_invalid_inputs_raise_value_error(self):
        cases = {
            "short postcode": self.payload(postalCode="700"),
            "numeric postcode as int": self.payload(postalCode=7000),
            "no items": self.payload(items=[]),
            "too many items": self.payload(items=[{"id": "1", "seller": "1", "quantity": 1}] * 61),
            "zero quantity": self.payload(items=[{"id": "34979", "seller": "1", "quantity": 0}]),
            "quantity as text": self.payload(items=[{"id": "34979", "seller": "1", "quantity": "2"}]),
            "non numeric id": self.payload(items=[{"id": "sku-1", "seller": "1", "quantity": 1}]),
            "bad seller": self.payload(items=[{"id": "34979", "seller": "a b", "quantity": 1}]),
            "item not a dict": self.payload(items=["34979"]),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    app.parse_quote(payload)


class EndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        patcher = mock.patch.object(app.Handler, "log_message", lambda *args: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, path):
        try:
            with urlopen(self.base + path, timeout=10) as response:
                return response.status, dict(response.headers), json.load(response)
        except HTTPError as error:
            with error:
                return error.code, dict(error.headers), json.load(error)

    def post(self, path, payload):
        request = Request(self.base + path, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, dict(response.headers), json.load(response)
        except HTTPError as error:
            with error:
                return error.code, dict(error.headers), json.load(error)

    def test_search_is_cached_for_the_cdn(self):
        promise = [{"store": "Monarca", "id": "1", "name": "Yerba", "price": 1000, "promos": []}]
        with mock.patch.object(app, "search_store", lambda store, *args: list(promise) if store == "Monarca" else []):
            status, headers, body = self.get("/api/search?q=yerba")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Cache-Control"), app.SEARCH_CACHE)
        self.assertEqual(body, {"products": promise, "errors": []})

    def test_search_partial_failure_is_not_cached(self):
        def fake(store, query, cache_window):
            if store == "Carrefour":
                raise OSError("store down")
            return [{"store": "Monarca", "id": "1", "name": "Yerba", "price": 1000, "promos": []}]

        with mock.patch.object(app, "search_store", fake):
            status, headers, body = self.get("/api/search?q=yerba")
        self.assertEqual(status, 200)
        self.assertEqual(body["errors"], ["Carrefour"])
        self.assertNotIn("Cache-Control", headers)

    def test_search_validates_the_query(self):
        status, headers, body = self.get("/api/search?q=a")
        self.assertEqual(status, 400)
        self.assertEqual(body, {"error": "Ingresá entre 2 y 100 caracteres."})
        self.assertNotIn("Cache-Control", headers)

    def test_promotions_are_cached_and_keep_the_stores_shape(self):
        section = app.promotion_section("Monarca", 0, [
            ("Almacén", product("Yerba", [app.promo_entry("10% de descuento", "direct", percent=10)])),
        ])
        with mock.patch.object(app, "promotion_catalog", lambda *args: [section]):
            status, headers, body = self.get("/api/promotions?store=Monarca&page=0")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Cache-Control"), app.PROMOTIONS_CACHE)
        self.assertEqual(body["stores"], [section])
        self.assertEqual(body["stores"][0]["categories"][0]["products"][0]["promos"][0]["kind"], "direct")

    def test_promotions_validate_page_and_store(self):
        status, _, body = self.get("/api/promotions?store=Walmart&page=0")
        self.assertEqual(status, 400)
        self.assertEqual(body, {"error": "Página o supermercado inválido."})
        status, _, body = self.get("/api/promotions?store=Monarca&page=-1")
        self.assertEqual(status, 400)

    def test_quote_is_never_cached(self):
        quote = {"available": True, "shipping": 0, "starts": None, "lines": [{"total": 7950, "discount": True}]}
        with mock.patch.object(app, "quote_carrefour", lambda items, postal_code: quote):
            status, headers, body = self.post("/api/quote", ParseQuoteTests().payload())
        self.assertEqual(status, 200)
        self.assertEqual(body, quote)
        self.assertNotIn("Cache-Control", headers)

    def test_quote_validation_error(self):
        status, headers, body = self.post("/api/quote", {"postalCode": "700", "items": []})
        self.assertEqual(status, 400)
        self.assertEqual(body, {"error": "Revisá el código postal y las cantidades."})
        self.assertNotIn("Cache-Control", headers)

    def test_unknown_route(self):
        status, _, body = self.get("/api/nope")
        self.assertEqual(status, 404)
        self.assertEqual(body, {"error": "Ruta desconocida."})

    def test_unexpected_error_answers_json(self):
        with mock.patch.object(app, "promotion_catalog", side_effect=AttributeError("boom")):
            status, _, body = self.get("/api/promotions?store=Monarca&page=0")
        self.assertEqual(status, 500)
        self.assertEqual(body, {"error": "Error inesperado en el servidor."})


if __name__ == "__main__":
    unittest.main()
