import threading

from oqa import home
from oqa.run.data import lock
from tests.run.test_pool import until

HERE = ("http://localhost:8069", "demo")


def test_the_second_run_waits_for_the_first(ready_home, monkeypatch):
    monkeypatch.setattr(lock, "LOOK_AGAIN", 0.01)
    order, asked, first_has_it = [], [], threading.Event()

    def second():
        first_has_it.wait(5)
        with lock.hold(*HERE, "s-2", asked.append) as mine:
            order.append(("s-2", mine))
    thread = threading.Thread(target=second)
    thread.start()
    with lock.hold(*HERE, "s-1"):
        first_has_it.set()
        assert until(lambda: asked)
        with lock.hold("http://localhost:8069", "other", "s-3") as mine:                                  # another database is free
            assert mine
        order.append(("s-1", True))
    thread.join(5)
    assert order == [("s-1", True), ("s-2", True)] and set(asked) == {"s-1"} and not lock.path(*HERE).exists()


def test_a_run_that_waits_can_be_stopped(ready_home):
    with lock.hold(*HERE, "s-1"):
        with lock.hold(*HERE, "s-2", stopped=lambda: True) as mine:
            assert mine is False
        assert lock.holder(lock.path(*HERE))["session"] == "s-1"


def test_the_lock_of_a_dead_run_is_taken_over(ready_home):
    home.write_json(lock.path(*HERE), {"session": "s-dead", "at": 0, "token": "x"})
    with lock.hold(*HERE, "s-2") as mine:
        assert mine and lock.holder(lock.path(*HERE))["session"] == "s-2"


def test_only_one_of_many_gets_it(ready_home, monkeypatch):
    monkeypatch.setattr(lock, "LOOK_AGAIN", 0.001)
    home.write_json(lock.path(*HERE), {"session": "s-dead", "at": 0, "token": "x"})
    inside, most = [], []

    def one(name):
        with lock.hold(*HERE, name):
            inside.append(name)
            most.append(len(inside))
            threading.Event().wait(0.005)
            inside.remove(name)
    threads = [threading.Thread(target=one, args=(f"s-{n}",)) for n in range(8)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert most == [1] * 8
