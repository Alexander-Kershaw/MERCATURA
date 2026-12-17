"""Small, deterministic acceptance tests for high-risk source data invariants."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from mercatura.source.simulation import SimulationConfig, SimulationContext
from mercatura.source.simulation.demand import DemandProfile
from mercatura.source.systems.availability.model import AvailabilitySnapshot
from mercatura.source.systems.availability.validation import validate_availability_snapshots
from mercatura.source.systems.fulfilment.model import FulfilmentAllocation
from mercatura.source.systems.fulfilment.outbound_generator import generate_outbound_fulfilment
from mercatura.source.systems.fulfilment.outbound_validation import validate_outbound_fulfilment
from mercatura.source.systems.fulfilment.reservation_generator import (
    generate_inventory_reservations,
)
from mercatura.source.systems.fulfilment.reservation_validation import (
    validate_inventory_reservations,
)
from mercatura.source.systems.oms.model import Order
from mercatura.source.systems.payments.model import PaymentAttempt
from mercatura.source.systems.payments.validation import validate_payment_attempts
from mercatura.source.systems.wms.assortment_model import WarehouseAssortment
from mercatura.source.systems.wms.inventory_model import InventoryMovement
from mercatura.source.systems.wms.model import InventoryLocation
from mercatura.source.systems.wms.opening_inventory_config import OpeningInventoryConfig
from mercatura.source.systems.wms.opening_inventory_generator import (
    generate_opening_inventory_movements,
)
from mercatura.source.systems.wms.opening_inventory_validation import (
    validate_opening_inventory_movements,
)

START = date(2026, 1, 1)
NEXT_DAY = START + timedelta(days=1)
PREVIOUS_DAY = START - timedelta(days=1)
INITIATED_AT = datetime(2026, 1, 1, 12, tzinfo=UTC)


def _context() -> SimulationContext:
    return SimulationContext.create(SimulationConfig(start_date=START, end_date=NEXT_DAY))


def _demand() -> DemandProfile:
    return DemandProfile(
        assortment_id="assortment-1",
        product_id="product-1",
        sku="SKU-1",
        market_code="GB",
        department_code="ELEC",
        average_daily_units=Decimal("2.00"),
        volatility=Decimal("0.10"),
        seasonality_strength=Decimal("0.00"),
    )


def _assortment() -> WarehouseAssortment:
    return WarehouseAssortment(
        warehouse_assortment_id="warehouse-assortment-1",
        assortment_id="assortment-1",
        product_id="product-1",
        sku="SKU-1",
        market_code="GB",
        warehouse_id="warehouse-1",
        warehouse_code="WH-1",
        stocking_priority=1,
        stocked_from=START,
        stocked_to=None,
    )


def _bulk() -> InventoryLocation:
    return InventoryLocation(
        inventory_location_id="bulk-1",
        location_code="BULK-1",
        warehouse_id="warehouse-1",
        warehouse_code="WH-1",
        location_type="BULK_STORAGE",
        is_sellable=True,
        accepts_receipts=True,
        allows_dispatch=False,
    )


def _opening() -> InventoryMovement:
    return InventoryMovement(
        movement_id="opening-1",
        movement_group_id="group-1",
        movement_sequence=1,
        movement_type="OPENING_BALANCE",
        source_reference_type="OPENING_BALANCE",
        source_reference_id="warehouse-assortment-1",
        market_code="GB",
        warehouse_id="warehouse-1",
        warehouse_code="WH-1",
        inventory_location_id="bulk-1",
        location_code="BULK-1",
        assortment_id="assortment-1",
        product_id="product-1",
        sku="SKU-1",
        quantity_delta=20,
        event_date=START,
    )


def _allocation() -> FulfilmentAllocation:
    return FulfilmentAllocation(
        allocation_id="allocation-1",
        fulfilment_request_id="request-1",
        order_id="order-1",
        order_item_id="line-1",
        allocation_sequence=1,
        market_code="GB",
        warehouse_assortment_id="warehouse-assortment-1",
        warehouse_id="warehouse-1",
        warehouse_code="WH-1",
        assortment_id="assortment-1",
        product_id="product-1",
        sku="SKU-1",
        allocated_quantity=2,
        allocation_date=START,
    )


def _availability() -> AvailabilitySnapshot:
    return AvailabilitySnapshot(
        snapshot_id="snapshot-1",
        snapshot_date=START,
        market_code="GB",
        assortment_id="assortment-1",
        product_id="product-1",
        sku="SKU-1",
        active_warehouse_count=1,
        sellable_on_hand=20,
        reserved_quantity=4,
        available_to_promise=16,
        average_daily_units=Decimal("2.00"),
        days_of_cover=Decimal("8.00"),
        availability_status="IN_STOCK",
    )


def _order() -> Order:
    return Order(
        order_id="order-1",
        order_number="ORD-1",
        customer_id="customer-1",
        market_code="GB",
        currency="GBP",
        channel="WEB",
        store_id=None,
        store_code=None,
        order_date=START,
        order_status="CONFIRMED",
        cancelled_at=None,
        order_total=Decimal("20.00"),
    )


def _payment() -> PaymentAttempt:
    return PaymentAttempt(
        payment_id="payment-1",
        payment_reference="reference-1",
        processor_reference="processor-reference-1",
        order_id="order-1",
        attempt_number=1,
        market_code="GB",
        currency="GBP",
        amount=Decimal("20.00"),
        payment_method="CARD",
        processor="NORTHSTAR_PAYMENTS",
        card_network="VISA",
        card_funding_type="DEBIT",
        card_last_four="1234",
        card_presence="CARD_NOT_PRESENT",
        wallet_provider=None,
        bank_payment_rail=None,
        payment_token="synthetic-token",
        entry_mode="ECOMMERCE",
        authentication_result="3DS_FRICTIONLESS",  # gitleaks:allow
        payment_status="CAPTURED",
        decline_reason=None,
        decline_type=None,
        initiated_at=INITIATED_AT,
        authorized_at=INITIATED_AT + timedelta(seconds=1),
        captured_at=INITIATED_AT + timedelta(seconds=2),
        declined_at=None,
        voided_at=None,
    )


def test_opening_inventory_generation_conserves_quantity_and_excludes_inactive() -> None:
    first = _assortment()
    second = replace(
        first,
        warehouse_assortment_id="warehouse-assortment-2",
        warehouse_id="warehouse-2",
        warehouse_code="WH-2",
        stocking_priority=2,
    )
    future = replace(
        first,
        warehouse_assortment_id="future",
        stocked_from=NEXT_DAY,
    )
    expired = replace(
        first,
        warehouse_assortment_id="expired",
        stocked_from=PREVIOUS_DAY,
        stocked_to=START,
    )
    rows = (first, second, future, expired)
    locations = (
        _bulk(),
        replace(
            _bulk(),
            inventory_location_id="bulk-2",
            location_code="BULK-2",
            warehouse_id="warehouse-2",
            warehouse_code="WH-2",
        ),
    )
    config = OpeningInventoryConfig(
        minimum_cover_days=10,
        maximum_cover_days=10,
        safety_stock_multiplier=Decimal("1.00"),
    )
    movements = generate_opening_inventory_movements(
        _context(), (_demand(),), rows, locations, config=config
    )

    assert {m.source_reference_id for m in movements} == {
        first.warehouse_assortment_id,
        second.warehouse_assortment_id,
    }
    assert len(movements) == 2
    assert sum(m.quantity_delta for m in movements) == 20
    assert all(m.quantity_delta > 0 for m in movements)
    assert movements == generate_opening_inventory_movements(
        _context(), (_demand(),), tuple(reversed(rows)), locations, config=config
    )
    validate_opening_inventory_movements(movements, (_demand(),), rows, locations, _context())


@pytest.mark.parametrize(
    ("changes", "expected_error"),
    [
        ({"movement_type": "PICK_OUT"}, "invalid movement_type"),
        ({"source_reference_type": "FULFILMENT_SHIPMENT"}, "invalid source type"),
        ({"event_date": NEXT_DAY}, "must occur on simulation start"),
        ({"movement_sequence": 2}, "sequence must be 1"),
        ({"quantity_delta": 0}, "quantity must be positive"),
        ({"quantity_delta": -1}, "quantity must be positive"),
        ({"market_code": "DE"}, "metadata does not match warehouse assortment"),
        ({"sku": "OTHER"}, "metadata does not match warehouse assortment"),
        ({"inventory_location_id": "missing"}, "references unknown location"),
        ({"location_code": "OTHER"}, "location metadata mismatch"),
        ({"source_reference_id": "missing"}, "coverage does not match"),
    ],
)
def test_opening_inventory_rejects_corrupted_movements(
    changes: dict[str, object], expected_error: str
) -> None:
    movement = replace(_opening(), **changes)

    with pytest.raises(ValueError, match=expected_error):
        validate_opening_inventory_movements(
            (movement,), (_demand(),), (_assortment(),), (_bulk(),), _context()
        )


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("missing", "coverage does not match"),
        ("duplicate_id", "duplicate opening inventory movement_id"),
        ("duplicate_group", "duplicate opening inventory movement_group_id"),
        ("duplicate_source", "exactly one opening movement"),
        ("missing_demand", "has no demand profile"),
        ("wrong_location_type", "must be placed in BULK_STORAGE"),
        ("non_sellable", "must start in a sellable location"),
    ],
)
def test_opening_inventory_rejects_invalid_collection(fault: str, expected_error: str) -> None:
    movement = _opening()
    movements = (movement,)
    demand = (_demand(),)
    location = _bulk()

    if fault == "missing":
        movements = ()
    elif fault == "duplicate_id":
        movements = (movement, movement)
    elif fault == "duplicate_group":
        movements = (movement, replace(movement, movement_id="other"))
    elif fault == "duplicate_source":
        movements = (
            movement,
            replace(movement, movement_id="other", movement_group_id="other"),
        )
    elif fault == "missing_demand":
        demand = ()
    elif fault == "wrong_location_type":
        location = replace(location, location_type="PICK_FACE")
    else:
        location = replace(location, is_sellable=False)

    with pytest.raises(ValueError, match=expected_error):
        validate_opening_inventory_movements(
            movements, demand, (_assortment(),), (location,), _context()
        )


@pytest.mark.parametrize(
    ("changes", "expected_error"),
    [
        ({"reserved_quantity": 0}, "quantity must be positive"),
        ({"reserved_quantity": 3}, "quantity does not match allocation quantity"),
        ({"order_id": "other"}, "order does not match allocation"),
        ({"fulfilment_request_id": "other"}, "fulfilment request does not match allocation"),
        ({"warehouse_assortment_id": "other"}, "warehouse assortment does not match allocation"),
        ({"warehouse_id": "other"}, "warehouse does not match allocation"),
        ({"sku": "other"}, "SKU does not match allocation"),
        ({"reserved_date": NEXT_DAY}, "date does not match allocation date"),
        ({"released_date": NEXT_DAY}, "reserved reservation cannot have released_date"),
        ({"consumed_date": NEXT_DAY}, "reserved reservation cannot have consumed_date"),
        ({"reservation_status": "RELEASED"}, "released reservation must have released_date"),
        (
            {"reservation_status": "RELEASED", "released_date": PREVIOUS_DAY},
            "cannot be released before it was reserved",
        ),
        (
            {"reservation_status": "CONSUMED"},
            "consumed reservation must have consumed_date",
        ),
        (
            {"reservation_status": "CONSUMED", "consumed_date": PREVIOUS_DAY},
            "cannot be consumed before it was reserved",
        ),
        (
            {
                "reservation_status": "CONSUMED",
                "consumed_date": NEXT_DAY,
                "released_date": NEXT_DAY,
            },
            "consumed reservation cannot also be released",
        ),
    ],
)
def test_reservation_rejects_invalid_quantities_metadata_and_lifecycle(
    changes: dict[str, object], expected_error: str
) -> None:
    allocation = _allocation()
    reservation = generate_inventory_reservations((allocation,))[0]
    corrupted = replace(reservation, **changes)

    with pytest.raises(ValueError, match=expected_error):
        validate_inventory_reservations((corrupted,), (allocation,))


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"reservation_status": "RELEASED", "released_date": NEXT_DAY},
        {"reservation_status": "CONSUMED", "consumed_date": NEXT_DAY},
    ],
)
def test_reservation_accepts_consistent_lifecycle_states(changes: dict[str, object]) -> None:
    allocation = _allocation()
    reservation = generate_inventory_reservations((allocation,))[0]
    validate_inventory_reservations((replace(reservation, **changes),), (allocation,))


def test_outbound_fulfilment_conserves_physical_inventory() -> None:
    reservations = generate_inventory_reservations((_allocation(),))
    locations = (
        _bulk(),
        replace(
            _bulk(),
            inventory_location_id="pick-1",
            location_code="PICK-1",
            location_type="PICK_FACE",
            allows_dispatch=True,
        ),
    )
    opening = (_opening(),)
    consumed, shipments, movements = generate_outbound_fulfilment(reservations, opening, locations)

    assert len(shipments) == len(consumed) == 1
    assert len(movements) == 3
    assert sum(m.quantity_delta for m in movements) == -2
    assert sum(m.quantity_delta for m in (*opening, *movements)) == 18
    assert shipments[0].shipped_quantity == consumed[0].reserved_quantity == 2
    validate_outbound_fulfilment(reservations, consumed, shipments, movements, locations)


@pytest.mark.parametrize(
    ("kind", "changes", "expected_error"),
    [
        ("consumed", {"reserved_quantity": 3}, "reservation quantity changed"),
        ("consumed", {"consumed_date": None}, "requires consumed_date"),
        ("consumed", {"released_date": NEXT_DAY}, "cannot also be released"),
        ("shipment", {"order_id": "other"}, "shipment order does not match reservation"),
        ("shipment", {"shipped_quantity": 3}, "shipment quantity does not match reservation"),
        ("shipment", {"dispatched_date": PREVIOUS_DAY}, "dispatch date does not match"),
        ("PICK_OUT", {"quantity_delta": -3}, "PICK_OUT quantity does not match shipment"),
        ("PICK_IN", {"quantity_delta": 3}, "PICK_IN quantity does not match shipment"),
        ("DISPATCH", {"quantity_delta": -3}, "DISPATCH quantity does not match shipment"),
        ("PICK_IN", {"movement_sequence": 1}, "movement sequence must be 1, 2, 3"),
        ("DISPATCH", {"inventory_location_id": "missing"}, "unknown inventory location"),
        ("DISPATCH", {"event_date": PREVIOUS_DAY}, "DISPATCH date does not match"),
        ("DISPATCH", {"source_reference_type": "OPENING_BALANCE"}, "invalid source reference type"),
    ],
)
def test_outbound_fulfilment_rejects_broken_invariants(
    kind: str, changes: dict[str, object], expected_error: str
) -> None:
    reservations = generate_inventory_reservations((_allocation(),))
    locations = (
        _bulk(),
        replace(
            _bulk(),
            inventory_location_id="pick-1",
            location_code="PICK-1",
            location_type="PICK_FACE",
            allows_dispatch=True,
        ),
    )
    consumed, shipments, movements = generate_outbound_fulfilment(
        reservations, (_opening(),), locations
    )

    if kind == "consumed":
        consumed = (replace(consumed[0], **changes),)
    elif kind == "shipment":
        shipments = (replace(shipments[0], **changes),)
    else:
        movements = tuple(
            replace(movement, **changes) if movement.movement_type == kind else movement
            for movement in movements
        )

    with pytest.raises(ValueError, match=expected_error):
        validate_outbound_fulfilment(reservations, consumed, shipments, movements, locations)


@pytest.mark.parametrize(
    ("changes", "expected_error"),
    [
        ({"product_id": "other"}, "product metadata does not match demand profile"),
        ({"average_daily_units": Decimal("3")}, "demand does not match demand profile"),
        ({"sellable_on_hand": -1}, "sellable on hand cannot be negative"),
        ({"reserved_quantity": -1}, "reserved quantity cannot be negative"),
        ({"available_to_promise": -1}, "ATP cannot be negative"),
        ({"active_warehouse_count": -1}, "active warehouse count cannot be negative"),
        ({"available_to_promise": 15}, "ATP does not reconcile"),
        ({"days_of_cover": None}, "available assortment requires days_of_cover"),
        ({"availability_status": "LOW_STOCK"}, "availability status does not match days_of_cover"),
        ({"days_of_cover": Decimal("99")}, "days_of_cover does not reconcile"),
        ({"availability_status": "UNAVAILABLE"}, "cannot have active warehouses"),
        (
            {"availability_status": "UNAVAILABLE", "active_warehouse_count": 0},
            "must have zero ATP",
        ),
        (
            {
                "availability_status": "UNAVAILABLE",
                "active_warehouse_count": 0,
                "available_to_promise": 0,
            },
            "must have no days_of_cover",
        ),
        ({"active_warehouse_count": 0}, "requires active warehouse"),
        (
            {"sellable_on_hand": 4, "available_to_promise": 0, "days_of_cover": Decimal("0")},
            "zero ATP must be OUT_OF_STOCK",
        ),
        (
            {
                "sellable_on_hand": 4,
                "available_to_promise": 0,
                "days_of_cover": Decimal("1"),
                "availability_status": "OUT_OF_STOCK",
            },
            "OUT_OF_STOCK must have zero days_of_cover",
        ),
    ],
)
def test_availability_rejects_inconsistent_stock_state(
    changes: dict[str, object], expected_error: str
) -> None:
    with pytest.raises(ValueError, match=expected_error):
        validate_availability_snapshots((replace(_availability(), **changes),), (_demand(),))


def test_availability_accepts_reconciled_stock_state() -> None:
    validate_availability_snapshots((_availability(),), (_demand(),))


@pytest.mark.parametrize(
    ("atp", "daily_units", "expected_cover"),
    [
        (16, Decimal("3.00"), Decimal("5.33")),
        (1, Decimal("8.00"), Decimal("0.13")),
    ],
)
def test_availability_accepts_rounded_days_of_cover(
    atp: int, daily_units: Decimal, expected_cover: Decimal
) -> None:
    demand = replace(_demand(), average_daily_units=daily_units)
    snapshot = replace(
        _availability(),
        sellable_on_hand=atp + 4,
        available_to_promise=atp,
        average_daily_units=demand.average_daily_units,
        days_of_cover=expected_cover,
        availability_status="LOW_STOCK",
    )
    validate_availability_snapshots((snapshot,), (demand,))


@pytest.mark.parametrize("daily_units", [Decimal("0"), Decimal("-1"), Decimal("Infinity")])
def test_availability_rejects_invalid_demand(daily_units: Decimal) -> None:
    demand = replace(_demand(), average_daily_units=daily_units)
    snapshot = replace(_availability(), average_daily_units=daily_units)

    with pytest.raises(ValueError, match="average daily demand must be finite and positive"):
        validate_availability_snapshots((snapshot,), (demand,))


@pytest.mark.parametrize(
    ("changes", "expected_error"),
    [
        ({"order_id": "unknown"}, "references unknown order"),
        ({"attempt_number": 0}, "attempt number must be positive"),
        ({"market_code": "DE"}, "payment market does not match order"),
        ({"currency": "EUR"}, "payment currency does not match order"),
        ({"amount": Decimal("20.01")}, "payment amount does not match order total"),
        ({"initiated_at": INITIATED_AT.replace(tzinfo=None)}, "must be timezone aware"),
        (
            {"initiated_at": INITIATED_AT + timedelta(days=1)},
            "first payment attempt local date does not match order date",
        ),
        ({"card_last_four": "12"}, "must contain exactly four digits"),
        ({"payment_token": None}, "missing card instrument fields"),
        ({"wallet_provider": "APPLE_PAY"}, "fields from another instrument type"),
        ({"card_presence": "CARD_PRESENT"}, "digital card must be card-not-present"),
        ({"entry_mode": "CONTACTLESS"}, "digital card must use ECOMMERCE"),
        ({"captured_at": None}, "CAPTURED payment is missing success timestamps"),
        (
            {"authorized_at": INITIATED_AT - timedelta(seconds=1)},
            "authorization precedes payment initiation",
        ),
        ({"captured_at": INITIATED_AT}, "capture precedes authorization"),
        ({"declined_at": INITIATED_AT}, "CAPTURED payment contains failure metadata"),
        (
            {"authentication_result": "NOT_APPLICABLE"},
            "remote card payment has invalid authentication result",
        ),
        (
            {
                "payment_status": "VOIDED",
                "captured_at": None,
                "voided_at": INITIATED_AT + timedelta(seconds=3),
            },
            "VOIDED payment belongs to non-cancelled order",
        ),
    ],
)
def test_payment_rejects_financial_and_lifecycle_inconsistency(
    changes: dict[str, object], expected_error: str
) -> None:
    with pytest.raises(ValueError, match=expected_error):
        validate_payment_attempts((replace(_payment(), **changes),), (_order(),), _context())


def test_payment_accepts_reconciled_captured_order() -> None:
    validate_payment_attempts((_payment(),), (_order(),), _context())


def test_payment_rejects_order_without_attempts() -> None:
    with pytest.raises(ValueError, match="every order must have payment attempts"):
        validate_payment_attempts((), (_order(),), _context())
