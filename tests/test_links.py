"""Transactions that belong together: found by themselves, and linked by hand."""

from decimal import Decimal

import pytest

from fuffies.store import Store
from fuffies.views import Decisions, Views

from .test_app import client, path  # noqa: F401
from .test_feed import ACCOUNT, PAYPAL, SHOPS, TODAY, Row, day, feed, ledger_of, take, through  # noqa: F401

API = "/api/v1"


@pytest.fixture
def views(feed, tmp_path):  # noqa: F811
    """PayPal paid five shops and the balance a part of the last; the bank lists none of it yet."""
    shops = [*SHOPS, (20, "-50.00", "Florist")]
    through(feed, shops, [Row(day(24), Decimal("-15.59"), "Vault"), Row(day(24), Decimal("5.59"), "")])
    ledger = ledger_of(tmp_path, [(day(20), "-50.00", "Greengrocer", ""), (day(19), "50.00", "Somebody", "")])
    return Views(ledger, None, feed.overlay(ledger, TODAY).live, TODAY)


def one(views, name):
    return next(b for b in views.bookings if b.payee == name)


def test_a_purchase_finds_the_money_that_came_for_it(views):
    for shop, came in (("Cinema", 7.5), ("Florist", 50.0), ("Vault", 5.59)):
        (link,) = views.linked(one(views, shop))
        assert link["amount"] == came and link["payee"] == f"Top-up for {shop}" and not link["byUser"]
        money = views.by_id[link["id"]]
        assert [x["payee"] for x in views.linked(money)] == [shop]
        assert views.as_json(money)["linked"] == [one(views, shop).id]
    # The same amount on an ordinary account proves nothing.
    assert views.linked(one(views, "Greengrocer")) == [] and "linked" not in views.as_json(one(views, "Somebody"))


def test_the_user_knows_better(views, tmp_path):
    store = Store(tmp_path / "links.sqlite")
    shop, money = one(views, "Florist"), views.by_id[views.linked(one(views, "Florist"))[0]["id"]]
    store.set_link([shop.id], [money.id], False)
    store.set_link([one(views, "Greengrocer").id], [one(views, "Somebody").id, "earlier"], True)
    store.set_link(["gone"], [shop.id], True)
    after = Views(views.ledger, Decisions(links=store.decided().links), views.live, TODAY)
    assert after.linked(after.by_id[shop.id]) == []
    assert [(x["payee"], x["byUser"]) for x in after.linked(one(after, "Greengrocer"))] == [("Somebody", True)]
    store.set_link(["earlier", one(views, "Somebody").id], [one(views, "Greengrocer").id], None)
    assert len(store.decided().links) == 2


def test_what_may_belong_together(views):
    names = [x["payee"] for x in views.likely_links(one(views, "Somebody"))]
    assert names[0] in ("Greengrocer", "Florist") and {"Greengrocer", "Florist"} <= set(names)
    assert "Cinema" not in names


def test_link_and_separate(client):  # noqa: F811
    first, second = client.get(f"{API}/bookings?kind=expense&limit=2").json()["bookings"]
    place = f"{API}/bookings/{first['id']}/links"
    (link,) = client.put(f"{place}/{second['id']}").json()["links"]
    assert link["id"] == second["id"] and link["byUser"]
    assert client.get(f"{API}/bookings/{second['id']}").json()["linked"] == [first["id"]]
    assert second["id"] not in [b["id"] for b in client.get(place).json()["bookings"]]
    assert client.delete(f"{place}/{second['id']}").json()["links"] == []
    assert client.put(f"{place}/{first['id']}").status_code == 400
    assert client.put(f"{place}/none").status_code == client.get(f"{API}/bookings/none/links").status_code == 404
