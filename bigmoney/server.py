"""Веб-сервер: кімнати, WebSocket, роздача інтерфейсу."""
from __future__ import annotations

import asyncio
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, config
from .data import load_data
from .engine import Game, GameError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ROOM_TTL = 6 * 3600  # кімнати без гравців видаляються через 6 годин

DATA = load_data()
app = FastAPI(title="Big Money")


class Room:
    def __init__(self, code: str):
        self.game = Game(code, DATA)
        self.tokens: dict[str, str] = {}          # token -> player id
        self.sockets: dict[WebSocket, str] = {}   # socket -> player id
        self.lock = asyncio.Lock()
        self.touched = time.time()

    def add_player(self, name: str) -> dict:
        p = self.game.add_player(name)
        token = secrets.token_urlsafe(16)
        self.tokens[token] = p.id
        return {"code": self.game.code, "token": token, "player_id": p.id}

    async def broadcast(self) -> None:
        self.touched = time.time()
        state = self.game.to_dict()
        dead = []
        for ws, pid in list(self.sockets.items()):
            try:
                await ws.send_json({"type": "state", "state": state, "you": pid})
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.sockets.pop(ws, None)


rooms: dict[str, Room] = {}


def _cleanup() -> None:
    now = time.time()
    for code, room in list(rooms.items()):
        if not room.sockets and now - room.touched > ROOM_TTL:
            del rooms[code]


class NameIn(BaseModel):
    name: str


@app.get("/api/info")
async def info():
    """Довідка для сторінки «Про проєкт»."""
    return {
        "version": __version__, "max_players": config.MAX_PLAYERS,
        "exit_passive": config.EXIT_PASSIVE, "tax_rate": config.TAX_RATE,
        "loan_rate": config.LOAN_RATE, "jail_turns": config.JAIL_TURNS,
    }


@app.post("/api/rooms")
async def create_room(body: NameIn):
    _cleanup()
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(5))
    while code in rooms:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(5))
    room = rooms[code] = Room(code)
    return room.add_player(body.name)


@app.post("/api/rooms/{code}/join")
async def join_room(code: str, body: NameIn):
    room = rooms.get(code.upper())
    if not room:
        raise HTTPException(404, "Кімнату не знайдено")
    async with room.lock:
        try:
            result = room.add_player(body.name)
        except GameError as e:
            raise HTTPException(400, str(e))
        await room.broadcast()
    return result


@app.websocket("/ws/{code}")
async def ws_endpoint(ws: WebSocket, code: str):
    await ws.accept()
    room = rooms.get(code.upper())
    hello = await ws.receive_json()
    pid = room.tokens.get(hello.get("token", "")) if room else None
    if not room or not pid:
        await ws.send_json({"type": "gone", "message": "Кімнату або гравця не знайдено"})
        await ws.close()
        return
    room.sockets[ws] = pid
    room.game.player(pid).connected = True
    await room.broadcast()
    try:
        while True:
            msg = await ws.receive_json()
            async with room.lock:
                try:
                    if msg.get("action") == "leave":
                        room.game.leave(pid)
                    else:
                        room.game.handle(pid, msg.get("action", ""), msg.get("params") or {})
                except GameError as e:
                    await ws.send_json({"type": "error", "message": str(e)})
                    continue
                await room.broadcast()
    except WebSocketDisconnect:
        pass
    finally:
        room.sockets.pop(ws, None)
        if pid not in room.sockets.values():
            try:
                room.game.player(pid).connected = False
            except GameError:
                pass
        await room.broadcast()


@app.api_route("/", methods=["GET", "HEAD"])
async def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
