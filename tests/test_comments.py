"""Comments on transactions: who wrote them, who may change them, and where they show."""

import csv
import io
import time

import pytest

from fuffies.store import Store
from fuffies.views import Decisions, Views

from .test_app import client, path  # noqa: F401

API = "/api/v1"


@pytest.fixture
def place(client):  # noqa: F811
    booking = client.get(f"{API}/bookings?q=Harbour&limit=1").json()["bookings"][0]
    assert "comments" not in booking
    return f"{API}/bookings/{booking['id']}"


def test_write_change_and_delete(client, place):  # noqa: F811
    said = client.post(f"{place}/comments", json={"text": "  Heating \t included\r\nuntil March  "}).json()["comments"]
    assert [c["text"] for c in said] == ["Heating included\nuntil March"]
    (one,) = said
    assert one["author"] == client.get(f"{API}/me").json()["author"] and one["by"] and not one["edited"]
    assert "booking" not in one and client.get(place).json()["comments"] == said

    mine = f"{place}/comments/{one['id']}"
    (now,) = client.put(mine, json={"text": "Until April"}).json()["comments"]
    assert now["text"] == "Until April" and now["edited"] and now["at"] == one["at"]
    later = client.post(f"{place}/comments", json={"text": "Paid late"}).json()["comments"]
    assert [c["text"] for c in later] == ["Until April", "Paid late"]
    assert [c["text"] for c in client.delete(mine).json()["comments"]] == ["Paid late"]
    # A deleted one comes back to its place.
    back = client.post(f"{place}/comments", json={"text": "Until April", "at": one["at"]}).json()["comments"]
    assert [c["text"] for c in back] == ["Until April", "Paid late"] and back[0]["at"] == one["at"]
    assert client.post(f"{place}/comments", json={"text": "x", "at": 9e12}).json()["comments"][-1]["at"] <= time.time()


def test_what_is_refused(client, place):  # noqa: F811
    for text in ("", "  \n ", None, 5, "x" * 2001):
        assert client.post(f"{place}/comments", json={"text": text}).status_code == 400
    assert client.post(f"{API}/bookings/none/comments", json={"text": "x"}).status_code == 404
    assert client.delete(f"{place}/comments/99").status_code == 404
    store, number = client.app.state.data.store, place.rpartition("/")[2]
    other = store.add_comment(number, "By somebody else", "Robin", "another-author")
    assert client.put(f"{place}/comments/{other}", json={"text": "Mine now"}).status_code == 403
    assert client.delete(f"{place}/comments/{other}").status_code == 403
    client.headers.pop("Authorization")
    assert client.post(f"{place}/comments", json={"text": "x"}).status_code == 401


def test_search_filter_and_table(client, place):  # noqa: F811
    client.post(f"{place}/comments", json={"text": "=Zeppelin rides"})
    for query in ("q=zeppelin", "commented=1"):
        found = client.get(f"{API}/bookings?{query}").json()["bookings"]
        assert [b["id"] for b in found] == [place.rpartition("/")[2]] and len(found[0]["comments"]) == 1
    (row,) = csv.DictReader(io.StringIO(client.get(f"{API}/bookings.csv?commented=1").text))
    assert row["comments"] == "'=Zeppelin rides"  # no formula


def test_a_comment_stays_when_the_booking_becomes_final(client, tmp_path):  # noqa: F811
    views = client.app.state.data.views
    booking = views.bookings[3]
    booking.was = "provisional-1"
    store = Store(tmp_path / "other.sqlite")
    store.add_comment("provisional-1", "Said early", "Robin", "a")
    fresh = Views(views.ledger, Decisions(comments=store.comments()), today=views.today)
    assert [c["text"] for c in fresh.comments[booking.id]] == ["Said early"]
