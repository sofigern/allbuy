import logging

from src.exceptions import PaymentOptionDisabledError, ReadyForDeliveryError
from src.models.delivery import Delivery
from src.models.order import Order
from src.models.order_status import OrderStatuses
from src.models.payment_option import PaymentOptions
from src.prom.exceptions import NotAllowedWarehouseException
from src.prom.managers.dummy import DummyManager


logger = logging.getLogger(__name__)


class NovaPoshtaManager(DummyManager):

    async def process_order(self, order: Order, initial: bool = False) -> Order:
        order = await super().process_order(order, initial=initial)

        if order.status in [
            OrderStatuses.CANCELED.value,
            OrderStatuses.DELIVERED.value,
        ]:
            return order

        if not initial:
            return order

        if (
            order.status == OrderStatuses.PENDING.value and
            order.payment_option != PaymentOptions.CASH_ON_DELIVERY.value
        ):
            raise PaymentOptionDisabledError(order)

        if (data := order.delivery_provider_data):
            if data.declaration_number:
                raise ReadyForDeliveryError(order)

        delivery = None
        delivery_info = await self.scrape_client.generate_declaration(order)

        if delivery_info.get("status") == "error":
            raise NotAllowedWarehouseException(
                delivery_info.get("message") or str(delivery_info.get("errors"))
            )
        if "fields" in delivery_info:
            delivery = Delivery.from_np_kwargs(**delivery_info["fields"])
        else:
            delivery = await self.delivery_from_order(order, delivery_info)

        order = await self.receive_order(order)

        await self.notify(order, delivery)
        return order

    async def delivery_from_order(self, order: Order, delivery_info: dict) -> Delivery:
        """Return the delivery note Prom recorded on the order.

        Prom's reply to a created note sometimes lacks "fields" although the
        note exists, so the note number is read back from the order instead.
        """
        logger.warning(
            "Order %s: delivery_info reply has no 'fields' (keys: %s); "
            "reading the note number from the order",
            order.id, sorted(delivery_info),
        )
        refreshed = await self.api_client.get_order(order.id)
        data = refreshed.delivery_provider_data
        if not (data and data.declaration_number):
            raise NotAllowedWarehouseException(
                f"Prom replied without a delivery note (reply keys: {sorted(delivery_info)})"
            )
        return Delivery(id=None, number=data.declaration_number, cost=None)
