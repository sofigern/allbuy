import asyncio

import pytest

from src.clock import now_kyiv
from src.models.client import Client
from src.models.delivery_provider import DeliveryProviders
from src.models.delivery_provider_data import DeliveryProviderData
from src.models.order import Order
from src.models.order_status import OrderStatuses
from src.models.payment_option import PaymentOptions
from src.prom.exceptions import NotAllowedWarehouseException
from src.prom.managers.nova_poshta import NovaPoshtaManager


class FakeApiClient:
    def __init__(self, order_after: Order):
        self.order_after = order_after

    async def get_order(self, order_id: int) -> Order:
        return self.order_after


class FakeScrapeClient:
    def __init__(self, reply: dict):
        self.reply = reply

    async def generate_declaration(self, order: Order) -> dict:
        return self.reply


class RecordingManager(NovaPoshtaManager):
    async def notify(self, order, delivery=None):
        self.notified_delivery = delivery


def paid_order(declaration_number: str | None = None) -> Order:
    return Order(
        id=447645308,
        status=OrderStatuses.PAID.value,
        price="295,20 грн",
        date_created=now_kyiv().isoformat(),
        date_modified=now_kyiv().isoformat(),
        delivery_address="Умань",
        delivery_option=DeliveryProviders.NOVA_POSHTA.value,
        client=Client(),
        payment_option=PaymentOptions.PROM.value,
        delivery_provider_data=DeliveryProviderData(
            provider="nova_poshta", declaration_number=declaration_number,
        ),
    )


def process(reply: dict, order_after: Order) -> RecordingManager:
    manager = RecordingManager(
        api_client=FakeApiClient(order_after),
        scrape_client=FakeScrapeClient(reply),
    )
    asyncio.run(manager.process_order(paid_order(), initial=True))
    return manager


def test_reads_the_note_from_the_reply_fields():
    reply = {"fields": {"declaration_id": 7, "int_doc_number": "20450000000001", "delivery_cost": 80}}

    manager = process(reply, order_after=paid_order())

    assert manager.notified_delivery.number == "20450000000001"


def test_reads_the_note_from_the_order_when_the_reply_has_no_fields():
    manager = process({"status": "ok"}, order_after=paid_order("20451619023183"))

    assert manager.notified_delivery.number == "20451619023183"


def test_fails_for_manual_handling_when_neither_has_a_note():
    with pytest.raises(NotAllowedWarehouseException):
        process({"status": "ok"}, order_after=paid_order())
