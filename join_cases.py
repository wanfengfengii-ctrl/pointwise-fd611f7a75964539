"""HTTP examples for the cross-station feature in CROSS_CUES.md."""
from http.client import RemoteDisconnected
import json
from urllib.parse import urlencode

from join_lab import (SOURCE_TABLE, TARGET_TABLE, calls, key, keys, open_round,
                      rehearsal, request, seal_and_read)


JOIN = {"request_id": "j1", "source_run_id": "S", "source_event_id": "a",
        "target_run_id": "T", "target_event_id": "b"}
QUERY = "/join?" + urlencode({key: JOIN[key] for key in
                             ("source_run_id", "target_run_id", "request_id")})
ORIGINS = [{"run_id": "T", "event_id": "b"}, {"run_id": "S", "event_id": "a"}]


def setup(lab):
    open_round(lab, "source", "S", SOURCE_TABLE, pilot=True)
    edition = open_round(lab, "target", "T", TARGET_TABLE, pilot=True)
    a = keys(lab, "source", "S", key("a", "A"))
    b = keys(lab, "target", "T", key("b", "B"))
    assert calls(a) == calls(b) == [], (a, b)
    return a, b, edition


def completion():
    with rehearsal() as lab:
        a, b, edition = setup(lab)
        lab.ask("source", QUERY, expected=404)
        lab.ask("source", "/join", dict(JOIN, source_event_id=[]), expected=400)
        alternate = lab.ask("target", "/freeze", {"definitions": []})["edition_id"]
        lab.ask("target", "/change", {"run_id": "T", "request_id": "change",
                                      "target_edition_id": alternate}, expected=409)
        open_round(lab, "source", "ordinary", SOURCE_TABLE)
        for link in lab.links.values():
            link.offline = True
        waiting = lab.ask("source", "/join", JOIN, expected=202)
        view = lab.ask("source", QUERY, expected=202)
        assert "call" not in waiting and "call" not in view, (waiting, view)
        ordinary = keys(lab, "source", "ordinary", key("a", "A"), key("x", "X"))
        assert [call["prompt"] for call in calls(ordinary)] == ["推景"], ordinary
        assert keys(lab, "source", "S", key("a", "A")) == a
        assert keys(lab, "target", "T", key("b", "B")) == b
        for link in lab.links.values():
            link.offline = False

        fault = lab.client.arm("reply", path="/join", status=200, drop=True)
        try:
            request(lab.client.server_port, "/join", JOIN)
        except RemoteDisconnected:
            assert fault.arrived.is_set()
        else:
            raise AssertionError("the successful join reply was not dropped")
        lab.restart("target")
        lab.restart("source")
        receipt = lab.ask("source", QUERY)
        assert lab.ask("source", "/join", JOIN) == receipt
        assert receipt["request_id"] == "j1", receipt
        joined = receipt["call"]
        assert joined == {"call_no": 1, "prompt": "收幕", "edition_id": edition,
                          "event_ids": ["b"], "origins": ORIGINS}, joined
        late = keys(lab, "source", "S", key("x", "X"))
        assert not calls(late), late
        assert [(row["event_id"], row["key"]) for row in late["receipts"][0]["unrecognized"]] == [("x", "X")], late
        lab.ask("source", "/join", dict(JOIN, source_event_id="x"), expected=409)
        assert keys(lab, "source", "S", key("a", "A")) == a
        assert keys(lab, "target", "T", key("b", "B")) == b
        extra = calls(keys(lab, "target", "T", key("b2", "B"), key("c2", "C")))
        assert [(row["call_no"], row["prompt"], row["event_ids"]) for row in extra] == [(2, "侧灯", ["b2", "c2"])], extra
        source = seal_and_read(lab, "source", "S")
        target = seal_and_read(lab, "target", "T")
        assert source["entries"] == [], source
        assert source["exports"] == [{"request_id": "j1", "source": ORIGINS[1],
                                       "target": ORIGINS[0], "call_no": 1}], source
        assert target["entries"] == [joined, *extra], target
        print(json.dumps({"join": receipt, "source_book": source, "target_book": target},
                         ensure_ascii=False))


def local_first(first):
    with rehearsal() as lab:
        setup(lab)
        local = {"source": ("S", key("x", "X"), "推景", ["a", "x"]),
                 "target": ("T", key("c", "C"), "侧灯", ["b", "c"])}
        run_id, event, _, _ = local[first]
        first_reply = keys(lab, first, run_id, event)
        lab.ask("source", "/join", JOIN, expected=409)
        lab.ask("source", QUERY, expected=409)
        lab.ask("source", "/join", JOIN, expected=409)
        for role, (round_id, followup, prompt, event_ids) in local.items():
            reply = keys(lab, role, round_id, followup)
            if role == first:
                assert reply == first_reply, reply
            actual = calls(reply)
            assert [(call["prompt"], call["event_ids"]) for call in actual] == [(prompt, event_ids)], actual
            book = seal_and_read(lab, role, round_id)
            assert book["entries"] == actual and not book.get("exports"), book
        print(json.dumps({"first_local_call": first, "join_status": 409}, ensure_ascii=False))


if __name__ == "__main__":
    completion()
    local_first("source")
    local_first("target")
