from fastapi.testclient import TestClient

from bigmoney.server import app

client = TestClient(app)


def test_room_flow_over_websocket():
    host = client.post("/api/rooms", json={"name": "Олег"}).json()
    guest = client.post(f"/api/rooms/{host['code']}/join", json={"name": "Марія"}).json()
    assert client.post("/api/rooms/ZZZZZ/join", json={"name": "X"}).status_code == 404

    with client.websocket_connect(f"/ws/{host['code']}") as ws:
        ws.send_json({"token": host["token"]})
        msg = ws.receive_json()
        assert msg["type"] == "state" and msg["you"] == host["player_id"]
        assert len(msg["state"]["players"]) == 2

        ws.send_json({"action": "start"})
        assert ws.receive_json()["type"] == "error"   # мрії ще не обрано

        ws.send_json({"action": "choose_dream", "params": {"dream_id": "yacht"}})
        ws.receive_json()
        with client.websocket_connect(f"/ws/{host['code']}") as ws2:
            ws2.send_json({"token": guest["token"]})
            ws2.receive_json()
            ws.receive_json()
            ws2.send_json({"action": "choose_dream", "params": {"dream_id": "farm"}})
            ws2.receive_json()
            ws.receive_json()
            ws.send_json({"action": "start"})
            state = ws.receive_json()["state"]
            assert state["status"] == "playing" and state["turn_player"] == host["player_id"]
            ws2.receive_json()   # той самий стан для другого гравця
            ws2.send_json({"action": "roll"})
            assert ws2.receive_json()["type"] == "error"   # не його хід


def test_bad_token_is_rejected():
    host = client.post("/api/rooms", json={"name": "A"}).json()
    with client.websocket_connect(f"/ws/{host['code']}") as ws:
        ws.send_json({"token": "nope"})
        assert ws.receive_json()["type"] == "gone"
