#!/usr/bin/env python3
"""Агент роутера без роутера: устройство не из списка известных (С-307). Запуск: python3 bot/test_router_agent.py"""
import os, re, sys, tempfile

os.environ["ROUTER_URL"] = "http://127.0.0.1:79"
os.environ["ROUTER_STATE"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mac"))
import router_agent as ra

NEW, OLD = "b2:00:00:00:00:01", "50:00:00:00:00:02"


class Fake:
    """Роутер: как настоящий, отвергает запрет и скорость для незарегистрированного (проверено 2026-12-24)."""
    def __init__(self):
        self.log = []
        self.h = {NEW: {"mac": NEW, "ip": "192.168.1.151", "name": "", "hostname": 'Mac"Book Air', "active": True, "link": "up",
                        "access": "permit", "registered": False},
                  OLD: {"mac": OLD, "ip": "192.168.1.5", "name": "Old - Home network - 2026-12-05 17:59", "hostname": "Old",
                        "active": True, "link": "up", "access": "permit", "registered": True}}

    def get(self, path):
        return {"host": [dict(x) for x in self.h.values()]}

    def cli(self, *cmds):
        for c in cmds:
            self.log.append(c)
            m = re.search(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", c)
            if not m:
                continue
            h = self.h[m.group(0)]
            if c.startswith("known host"):
                assert re.fullmatch(r'known host "[^"]+" \S+', c), c
                h["registered"], h["name"] = True, c.split('"')[1]
                continue
            if not h["registered"]:
                raise RuntimeError(f"роутер не принял «{c}»: host is unregistered")
            if c.endswith(("deny", "permit")):
                h["access"] = c.split()[-1]
            elif c.startswith("no ip traffic-shape"):
                h.pop("traffic-shape", None)
            elif "traffic-shape" in c:
                h["traffic-shape"] = {"rx": int(c.split()[-1])}


n = 0


def eq(got, want, what):
    global n
    n += 1
    assert got == want, f"{what}: {got!r}, ждали {want!r}"


ra.R = f = Fake()
ok, t = ra.run("block", [NEW, "30"])
eq((ok, f.h[NEW]["access"]), (True, "deny"), "новое устройство закрыто: " + t)
eq("Частный адрес Wi-Fi" in t, True, "предупреждение про частный адрес")
eq(NEW in ra.load_timers(), True, "таймер стоит")
eq(ra.run("unblock", [NEW])[0] and f.h[NEW]["access"], "permit", "открыто обратно")
eq(NEW in ra.load_timers(), False, "таймер снят")

ra.R = f = Fake()
ok, t = ra.run("limit", ["192.168.1.151", "0.1"])
eq((ok, f.h[NEW].get("traffic-shape")), (True, {"rx": 102}), "скорость новому: " + t)
eq(ra.run("unlimit", [NEW])[0] and f.h[NEW].get("traffic-shape"), None, "ограничение снято")

ra.R = f = Fake()
eq(ra.run("unblock", [NEW])[0], True, "открыть незарегистрированное — не ошибка")
ok, t = ra.run("block", [OLD])
eq((ok, any(c.startswith("known host") for c in f.log)), (True, False), "известное заново не регистрируем")
eq("Частный адрес" in t, False, "у обычного адреса предупреждения нет")

ra.R = f = Fake()
f.cli = lambda *c: None
eq(ra.run("block", [OLD])[0], False, "роутер промолчал, запрета нет — не говорим «закрыто»")
print(f"ок, проверок: {n}")
