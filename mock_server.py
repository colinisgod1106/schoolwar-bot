#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地測試用的極簡假後端（aiohttp）：靜態檔案 + /ws 假遊戲。

用途：這份 snapshot 沒有真正的後端，這個檔案提供最小可玩的 WebSocket 協議，
讓 schoolwar_bot.py 可以在本地完整跑一輪（選校 → 攻擊 → 佔領 → 補血 → 圖形驗證）。
它「不是」正式後端，也不處理簽章驗證、聊天、付款、世界王…等。

啟動：
    python3 mock_server.py --port 8001
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time

from aiohttp import WSMsgType, web

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

EMOJIS = ["🐶", "🐱", "🐭", "🐹", "🐰", "🦊", "🐻", "🐼", "🐨", "🐯", "🦁", "🐮", "🐷", "🐸", "🐵", "🐔", "🐧", "🐦"]


class Game:
    def __init__(self, args):
        self.args = args
        with open(os.path.join(BASE_DIR, "map.json"), encoding="utf-8") as f:
            data = json.load(f)
        self.nodes = data["nodes"]
        self.node_by_id = {n["id"]: n for n in self.nodes}
        self.schools = {s["id"]: s for s in data["schools"]}
        self.home = "h193302"  # 臺中一中

        # [owner, hp]
        self.cells: dict[str, list] = {}
        for n in self.nodes:
            self.cells[n["id"]] = [n["school"], 100.0]
        # 只有自己的學校與幾間鄰校有資料，其他都是荒地
        for n in self.nodes:
            self.cells[n["id"]] = [None, 100.0]
        self.cells[self.home] = [self.home, 100.0]
        for sid, hp in (("fcu", 30), ("cmu", 36), ("ctust2", 45), ("h191305", 28)):
            self.cells[sid] = [sid, float(hp)]

        self.conns: set[web.WebSocketResponse] = set()
        self.check_answer: dict[str, str] = {}  # ws id -> correct option id
        self.total_hits = 0
        self.captcha_count = 0

    def max_hp(self, cell_id: str) -> float:
        return 100.0

    def init_msg(self, school: str) -> dict:
        return {
            "t": "init",
            "sk": "mock-sk",
            "now": int(time.time() * 1000),
            "online": 1,
            "bySchool": {school: 1},
            "buffs": {},
            "ev": {},
            "comments": [],
            "lastWeek": None,
            "feed": [],
            "cells": [[nid, o, round(hp, 2)] for nid, (o, hp) in self.cells.items()],
            "rallies": [],
            "guard": [],
            "bon": {},
            "walls": {},
            "plants": [],
            "stks": [],
            "duels": [],
            "duelWins": {},
            "version": "3.9.0",
            "week": 100,
            "allies": {"list": [], "peace": []},
        }

    async def broadcast(self, msg: dict) -> None:
        text = json.dumps(msg, ensure_ascii=False)
        for ws in list(self.conns):
            try:
                await ws.send_str(text)
            except Exception:
                self.conns.discard(ws)

    async def send_check(self, ws: web.WebSocketResponse, school: str, reason: str = "") -> None:
        self.captcha_count += 1
        ids = random.sample(["a", "b", "c", "d"], 4)
        emo = random.sample(EMOJIS, 4)
        correct = random.choice(ids)
        opts = []
        for i, oid in enumerate(ids):
            n = 3 if oid == correct else random.randint(1, 2)
            opts.append({"id": oid, "n": n, "s": 26, "r": random.randint(-12, 12), "e": emo[i]})
        self.check_answer[str(id(ws)) + school] = correct
        title = "請選出數量最多的動物"
        print(f"[mock] → check #{self.captcha_count} (正解 {correct}) {reason}", flush=True)
        await ws.send_str(json.dumps({"t": "check", "title": title, "opts": opts}, ensure_ascii=False))

    async def on_hit(self, ws: web.WebSocketResponse, school: str, msg: dict) -> None:
        cell = msg.get("cell")
        if cell not in self.cells:
            return
        owner, hp = self.cells[cell]
        if owner == school:
            new_hp = min(self.max_hp(cell), hp + 1.6)
            self.cells[cell] = [owner, new_hp]
            await ws.send_str(json.dumps({"t": "u", "c": [[cell, owner, round(new_hp, 2)]]}))
        else:
            new_hp = hp - 3.2
            if new_hp <= 0:
                self.cells[cell] = [school, 28.0]  # 佔領後剩 28% 血 → 讓腳本有補血情境
                await ws.send_str(json.dumps({"t": "u", "c": [[cell, school, 28.0]]}))
                label = self.node_by_id[cell]["label"]
                print(f"[mock] ★ {school} 佔領了 {label} ({cell})", flush=True)
                await ws.send_str(json.dumps({"t": "mycap", "cell": cell}))
            else:
                self.cells[cell] = [owner, new_hp]
                await ws.send_str(json.dumps({"t": "u", "c": [[cell, owner, round(new_hp, 2)]]}))

        self.total_hits += 1
        if self.args.captcha_every and self.total_hits % self.args.captcha_every == 0:
            await self.send_check(ws, school, reason=f"total_hits={self.total_hits}")

    async def on_check_ans(self, ws: web.WebSocketResponse, school: str, msg: dict) -> None:
        correct = self.check_answer.get(str(id(ws)) + school)
        a = msg.get("a")
        ok = a == correct
        print(f"[mock] ← checkAns {a!r}，正解 {correct!r} → {'通過' if ok else '失敗，重送'}",
              flush=True)
        if ok:
            await ws.send_str(json.dumps({"t": "checkOk"}))
        else:
            await self.send_check(ws, school, reason="答錯重送")

    async def home_attack_loop(self, ws: web.WebSocketResponse, school: str) -> None:
        """模擬敵人偶爾打我們的主營，讓腳本有『補血』情境。"""
        if self.args.enemy_every <= 0:
            return
        try:
            while not ws.closed:
                await asyncio.sleep(self.args.enemy_every)
                owner, hp = self.cells[self.home]
                if owner == school and hp > 50:
                    hp -= 22.0
                    self.cells[self.home] = [owner, hp]
                    print(f"[mock] ⚔ 主營被攻擊 → hp {hp:.0f}", flush=True)
                    await ws.send_str(json.dumps({"t": "u", "c": [[self.home, owner, round(hp, 2)]]}))
        except Exception:
            pass


async def ws_handler(request: web.Request) -> web.WebSocketResponse:
    game: Game = request.app["game"]
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    school = game.home
    task = None
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except Exception:
                continue
            t = data.get("t")
            if t == "hello":
                school = data.get("school") or game.home
                game.conns.add(ws)
                print(f"[mock] hello school={school} uid={str(data.get('uid'))[:8]}", flush=True)
                await ws.send_str(json.dumps(game.init_msg(school), ensure_ascii=False))
                if task is None:
                    task = asyncio.create_task(game.home_attack_loop(ws, school))
            elif t == "hit":
                await game.on_hit(ws, school, data)
            elif t == "checkAns":
                await game.on_check_ans(ws, school, data)
            elif t == "school":
                print(f"[mock] school 訊息：{data.get('school')}", flush=True)
            elif t == "helloOk":
                pass
    finally:
        game.conns.discard(ws)
        if task:
            task.cancel()
    return ws


async def conf_handler(request: web.Request) -> web.Response:
    # 本地 mock 不啟用 Turnstile（ts 空字串 → 前端直接連線）
    return web.json_response({"ts": ""})


async def file_handler(request: web.Request) -> web.Response:
    name = request.match_info.get("name", "")
    safe = os.path.normpath(name).lstrip("/")
    if safe.startswith("..") or not safe:
        raise web.HTTPNotFound()
    path = os.path.join(BASE_DIR, safe)
    if not os.path.isfile(path):
        raise web.HTTPNotFound()
    return web.FileResponse(path)


async def index_handler(request: web.Request) -> web.Response:
    return web.FileResponse(os.path.join(BASE_DIR, "index.html"))


def make_app(args) -> web.Application:
    app = web.Application()
    app["game"] = Game(args)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/api/conf", conf_handler)
    app.router.add_get("/", index_handler)
    app.router.add_get("/{name:.*}", file_handler)
    return app


def main() -> None:
    p = argparse.ArgumentParser(description="schoolwar snapshot 本地測試用假後端")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--captcha-every", type=int, default=25, help="每幾下攻擊跳一次圖形驗證（0=關閉）")
    p.add_argument("--enemy-every", type=float, default=9.0, help="每隔幾秒打我們主營一下（0=關閉）")
    args = p.parse_args()
    app = make_app(args)
    print(f"[mock] http://{args.host}:{args.port}/  (靜態檔：{BASE_DIR})", flush=True)
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
