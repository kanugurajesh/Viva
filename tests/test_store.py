import pytest

from viva.hub.store import Store, first_broken


@pytest.fixture
def store():
    store = Store()
    for number in range(4):
        store.log("tested", "someone", "because", number=number)
    return store


def test_untouched_log_is_intact(store):
    assert first_broken(store.events()) is None


@pytest.mark.parametrize(
    ("tampering", "broken_at"),
    [
        ("UPDATE events SET why = 'nicer story' WHERE seq = 2", 2),
        ("UPDATE events SET data = '{\"number\":9}' WHERE seq = 3", 3),
        ("DELETE FROM events WHERE seq = 2", 2),
        ("DELETE FROM events WHERE seq = 1", 1),
    ],
)
def test_editing_or_removing_an_entry_is_detected(store, tampering, broken_at):
    store._db.execute(tampering)
    assert first_broken(store.events()) == broken_at


def test_failed_transaction_leaves_nothing_behind(store):
    with pytest.raises(RuntimeError), store.transaction():
        store.log("tested")
        raise RuntimeError("stop here")
    assert len(store.events()) == 4
