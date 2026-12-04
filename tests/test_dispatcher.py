"""The dispatcher: outbox rows to the Amplitude SDK, with retries that reuse the insert_id."""

import asyncio
from datetime import timedelta

import pytest
from amplitude import BaseEvent
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.analytics.dispatcher import MAX_ATTEMPTS, Dispatcher, EnvPlugin, to_millis
from app.analytics.events import IDENTIFY
from app.models import AnalyticsOutbox, utcnow
from tests.fakes import FakeAmplitude


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def add_row(factory, **fields) -> int:
    defaults = {
        "event_type": "Order Completed",
        "insert_id": "order-completed-1",
        "user_id": "pr_0123456789ab",
        "device_id": "device-abc",
        "session_id": 1_796_000_000_000,
        "event_properties": {"order_id": 1},
        "revenue": 12.5,
    }
    with factory() as db:
        row = AnalyticsOutbox(**{**defaults, **fields})
        db.add(row)
        db.commit()
        return row.id


def load(factory, row_id) -> AnalyticsOutbox:
    with factory() as db:
        return db.get(AnalyticsOutbox, row_id)


def make_due(factory, row_id) -> None:
    with factory() as db:
        db.get(AnalyticsOutbox, row_id).next_attempt_at = utcnow() - timedelta(seconds=1)
        db.commit()


def test_successful_send_marks_row_sent(factory):
    row_id = add_row(factory)
    client = FakeAmplitude(code=200)

    assert Dispatcher(factory, client).run_once() == 1

    row = load(factory, row_id)
    assert row.status == "sent"
    assert row.sent_at is not None
    event = client.sent[0]
    assert event.event_type == "Order Completed"
    assert event.insert_id == "order-completed-1"
    assert event.user_id == "pr_0123456789ab"
    assert event.device_id == "device-abc"
    assert event.session_id == 1_796_000_000_000
    assert event.revenue == 12.5
    assert event.time == to_millis(row.created_at)  # when it happened, not when it was sent


def test_failed_send_stays_pending_and_retries_with_same_insert_id(factory):
    row_id = add_row(factory)
    client = FakeAmplitude(code=503)
    dispatcher = Dispatcher(factory, client)

    dispatcher.run_once()
    row = load(factory, row_id)
    assert row.status == "pending"
    assert row.attempts == 1
    assert row.next_attempt_at > utcnow()  # backing off
    assert dispatcher.run_once() == 0  # not due yet

    make_due(factory, row_id)
    client.code = 200
    dispatcher.run_once()

    assert [event.insert_id for event in client.sent] == ["order-completed-1"] * 2
    assert load(factory, row_id).status == "sent"


def test_row_fails_for_good_after_max_attempts(factory):
    row_id = add_row(factory)
    dispatcher = Dispatcher(factory, FakeAmplitude(code=400))

    for _ in range(MAX_ATTEMPTS):
        make_due(factory, row_id)
        dispatcher.run_once()

    row = load(factory, row_id)
    assert row.status == "failed"
    assert row.attempts == MAX_ATTEMPTS
    assert row.last_error.startswith("400")


def test_rows_left_sending_after_a_restart_are_sent_again(factory):
    row_id = add_row(factory, status="sending")
    client = FakeAmplitude()
    dispatcher = Dispatcher(factory, client)

    dispatcher.requeue_in_flight()
    dispatcher.run_once()

    assert load(factory, row_id).status == "sent"


def test_rows_stuck_sending_past_the_deadline_are_sent_again(factory):
    row_id = add_row(factory)
    client = FakeAmplitude()
    dispatcher = Dispatcher(factory, client)
    client.configuration.callback = None  # simulate an SDK that never calls back

    dispatcher.run_once()
    assert load(factory, row_id).status == "sending"
    assert dispatcher.run_once() == 0  # still within the deadline

    make_due(factory, row_id)
    client.configuration.callback = dispatcher.on_result
    dispatcher.run_once()

    assert load(factory, row_id).status == "sent"
    assert [event.insert_id for event in client.sent] == ["order-completed-1"] * 2


def test_start_sends_in_the_background_and_stop_shuts_the_client_down(factory):
    row_id = add_row(factory)
    client = FakeAmplitude()
    client.shut_down = False
    client.shutdown = lambda: setattr(client, "shut_down", True)

    async def run_briefly():
        dispatcher = Dispatcher(factory, client)
        dispatcher.start()
        await asyncio.sleep(0.2)  # the first pass runs straight away
        await dispatcher.stop()

    asyncio.run(run_briefly())

    assert load(factory, row_id).status == "sent"
    assert client.shut_down


def test_identify_rows_set_user_properties(factory):
    add_row(
        factory,
        event_type=IDENTIFY,
        insert_id="identify-signup-1",
        event_properties={},
        revenue=None,
        user_properties={
            "set": {"loyalty_member": True},
            "set_once": {"signup_date": "2026-12-04"},
        },
    )
    client = FakeAmplitude()

    Dispatcher(factory, client).run_once()

    event = client.sent[0]
    assert event.event_type == "$identify"
    assert event.insert_id == "identify-signup-1"
    assert event.user_properties == {
        "$set": {"loyalty_member": True},
        "$setOnce": {"signup_date": "2026-12-04"},
    }


def test_sent_rows_are_not_sent_twice(factory):
    add_row(factory)
    client = FakeAmplitude()
    dispatcher = Dispatcher(factory, client)

    dispatcher.run_once()
    dispatcher.run_once()

    assert len(client.sent) == 1
    with factory() as db:
        assert db.scalar(select(AnalyticsOutbox.status)) == "sent"


def test_env_plugin_tags_tracked_events_only():
    plugin = EnvPlugin("demo")
    event = plugin.track(BaseEvent("Order Completed", user_id="pr_0123456789ab"))
    assert event.event_properties == {"env": "demo"}
    tagged = plugin.track(
        BaseEvent("Order Completed", user_id="pr_0123456789ab", event_properties={"order_id": 1})
    )
    assert tagged.event_properties == {"order_id": 1, "env": "demo"}
