from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Lock
from unittest.mock import Mock

from backend.services.caregiver_data import CaregiverDataService


def test_daily_turn_counter_is_reserved_in_one_transaction_and_resets(monkeypatch):
    storage = {}
    lock = Lock()
    client = Mock()
    account = client.collection.return_value.document.return_value
    transaction = Mock()
    client.transaction.return_value = transaction
    account.get.return_value = Mock(exists=True)
    account.get.return_value.to_dict.side_effect = storage.copy
    writes = []

    def update(reference, data):
        assert reference is account
        writes.append(data)
        storage.update(data)

    def transactional(function):
        def run(*args):
            with lock:
                return function(*args)
        return run

    class Clock(datetime):
        instant = datetime(2026, 12, 1, 23, 59, 55, tzinfo=timezone(timedelta(hours=3)))

        @classmethod
        def now(cls, tz):
            return cls.instant.astimezone(tz)

    transaction.update.side_effect = update
    monkeypatch.setattr("backend.services.caregiver_data.firestore.transactional", transactional)
    monkeypatch.setattr("backend.services.caregiver_data.datetime", Clock)
    service = CaregiverDataService(client)
    with ThreadPoolExecutor(max_workers=8) as executor:
        decisions = list(executor.map(lambda _: service.reserve_coaching_turn("demo", 3), range(12)))
    assert decisions.count(None) == 3
    assert decisions.count(5) == 9
    assert len(writes) == 3
    assert storage["coaching_daily_counter"] == {"date": "2026-12-01", "turns": 3}
    assert all(call.kwargs["transaction"] is transaction for call in account.get.call_args_list)

    Clock.instant += timedelta(seconds=5)
    assert service.reserve_coaching_turn("demo", 3) is None
    assert storage["coaching_daily_counter"] == {"date": "2026-12-02", "turns": 1}
