#!/usr/bin/env python3
"""Слежка за сайтами на роутере без роутера (С-311): запись запросов, «открыли YouTube», history, кнопка в боте.
Запуск: python3 bot/test_router_sites.py"""
import json, os, stat, sys, tempfile, time

os.environ["ROUTER_URL"] = "http://127.0.0.1:79"
os.environ["ROUTER_STATE"] = tempfile.mkdtemp()
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "mac"))
sys.path.insert(0, HERE)
import router_agent as ra
import routerwatch as rw

NEW, OLD, TV = "b2:00:00:00:00:01", "50:00:00:00:00:02", "aa:00:00:00:00:03"
n = 0


def eq(got, want, what):
    global n
    n += 1
    assert got == want, f"{what}: {got!r}, ждали {want!r}"


class Fake:
    def __init__(self, mac=NEW):
        self.h = [{"mac": mac, "ip": "192.168.1.151", "name": "", "hostname": "Laptop", "active": True, "link": "up",
                   "access": "permit", "registered": False},
                  {"mac": TV, "ip": "192.168.1.7", "name": "TV - Home network - 2026-12-05 17:59", "hostname": "tv",
                   "active": True, "link": "up", "access": "permit", "registered": True}]

    def get(self, path):
        return {"host": [dict(x) for x in self.h]}

    def cli(self, *c):
        return []


# --- строки tcpdump ---
L = [
    "1767000000.123456 b2:00:00:00:00:01 > 50:ff:20:00:00:09, ethertype IPv4 (0x0800), length 77: 192.168.1.151.60536 > 192.168.1.1.53: 41018+ A? www.YouTube.com. (33)",
    "1767000001.5 b2:00:00:00:00:01 > 50:ff:20:00:00:09, ethertype IPv4 (0x0800), length 88: 192.168.1.151.1 > 192.168.1.1.53: 7+ [1au] AAAA? rr3---sn-abc.googlevideo.com. (44)",
    "1767000002.000001 b2:00:00:00:00:01 > 50:ff:20:00:00:09, ethertype IPv6 (0x86dd), length 97: fe80::1.5353 > fe80::2.53: 9+ HTTPS? i.ytimg.com. (29)",
    "1767000003.0 b2:00:00:00:00:01 > 50:ff:20:00:00:09, ethertype IPv4 (0x0800), length 70: 1.1 > 1.53: 10+ Type65? mos.ru. (24)",
]
eq(ra.parse_query(L[0]), (1767000000, NEW, "www.youtube.com"), "A, регистр")
eq(ra.parse_query(L[1])[2], "rr3---sn-abc.googlevideo.com", "AAAA с [1au]")
eq(ra.parse_query(L[2])[2], "i.ytimg.com", "HTTPS по IPv6")
eq(ra.parse_query(L[3])[2], "mos.ru", "Type65")
eq(ra.parse_query("1767000000.1 b2:00:00:00:00:01 > 50:ff:20:00:00:09, ethertype IPv4: 1.53 > 2.1: 41018 1/0/0 A 1.2.3.4 (49)"), None,
   "ответ сервера — не запрос")
eq(ra.parse_query("tcpdump: listening on br0"), None, "служебная строка")
eq([ra.what_of(d) for d in ("youtu.be", "m.youtube.com", "youtubei.googleapis.com", "notyoutube.com", "googleapis.com")],
   ["YouTube", "YouTube", "YouTube", "", ""], "что считать YouTube")
eq([ra.base_domain(d) for d in ("rr3---sn-abc.googlevideo.com", "school.mos.ru", "news.bbc.co.uk", "ya.ru")],
   ["googlevideo.com", "mos.ru", "bbc.co.uk", "ya.ru"], "короткий адрес")

# --- watch on: по имени; частный адрес сменился — узнаём по имени ---
real_path, ra.tcpdump_path = ra.tcpdump_path, lambda: ""   # как на роутере без tcpdump
ra.R = Fake()
ok, t = ra.run("watch", ["on", "Laptop"])
eq(ok, True, "watch on: " + t)
eq(ra.load_watch()["devices"], {"Laptop": [NEW, "laptop"]}, "запомнил MAC и имя")
eq("tcpdump" in t, True, "без tcpdump — предупреждение")
ra.R = Fake(mac="b2:00:00:00:00:99")
eq(ra.watched_macs(), {"b2:00:00:00:00:99": "Laptop"}, "новый частный адрес — по имени")
ra.R = Fake()
eq(ra.watched_macs(), {NEW: "Laptop"}, "телевизор не слушаем")

# --- запросы: журнал, одно сообщение за 30 минут ---
ra.sniff["macs"] = {NEW: "Laptop"}
now = int(time.time())
b = (now - 39 * 60) // 60 * 60   # с начала минуты: иначе запросы b и b+20 с попадали в разные минуты
ra.on_query(b, NEW, "www.youtube.com")
ra.on_query(b + 10, NEW, "www.youtube.com")             # повтор через 10 с — не пишем
ra.on_query(b + 20, NEW, "rr1---sn-x.googlevideo.com")   # YouTube через 20 с — без второго сообщения
ra.on_query(b + 300, NEW, "school.mos.ru")
ra.on_query(b + 310, NEW, "gateway.icloud.com")          # фон системы — в history не показываем
ra.on_query(b + 320, TV, "www.youtube.com")              # не из списка — ничего
ok, t = ra.run("events", [])
ev = json.loads(t)
eq((ok, len(ev), ev[0]["name"], ev[0]["mac"], ev[0]["what"]), (True, 1, "Laptop", NEW, "YouTube"), "одно событие")
eq(json.loads(ra.run("events", [])[1]), [], "событие отдаётся один раз")
ra.on_query(b + 29 * 60, NEW, "m.youtube.com")
eq(json.loads(ra.run("events", [])[1]), [], "через 29 минут — без сообщения")
ra.on_query(b + 31 * 60, NEW, "youtu.be")
eq(len(json.loads(ra.run("events", [])[1])), 1, "через 31 минуту — снова")
recs = ra.read_dns(now - 3600)
eq(len(recs), 6, "в журнале: 4 запроса + 2 поздних, без повтора и телевизора")

# --- history ---
ra.TZ_OFF = 3 * 3600
ok, t = ra.run("history", ["Laptop", "45"])
hm = lambda ts: time.strftime("%H:%M", time.gmtime(ts + 3 * 3600))
eq(ok, True, "history: " + t)
eq(f"{hm(b)} 📺 youtube.com, 📺 googlevideo.com" in t, True, "время и YouTube: " + t)
eq(f"{hm(b + 300)} mos.ru" in t, True, "другие сайты")
eq("icloud" in t, False, "фон системы скрыт")
eq(f"{hm(b + 31 * 60)} 📺 youtu.be" in t, True, "позднее открытие")
ok, t = ra.run("history", ["Laptop", "10"])
eq(("youtu.be" in t, "mos.ru" in t), (True, False), "за 10 минут — только последнее: " + t)
ok, t = ra.run("history", ["Laptop", "5"])
eq("сайтов не открывал" in t, True, "за 5 минут пусто: " + t)
ok, t = ra.run("history", ["tv"])
eq((ok, "не слежу" in t), (False, True), "за телевизором не следим: " + t)

# --- старые журналы удаляются ---
old = os.path.join(ra.DNS_DIR, time.strftime("%Y-%m-%d", time.gmtime(now - 9 * 86400)) + ".tsv")
open(old, "w").write("1\tx\ty\tz\n")
ra.prune_dns()
eq(os.path.exists(old), False, "старше 7 дней — удалён")
eq(len(ra.read_dns(now - 3600)), 6, "свежий на месте")

# --- запись через tcpdump (поддельный): фильтр по MAC, чтение строк ---
d = tempfile.mkdtemp()
fake = os.path.join(d, "tcpdump")
argf = os.path.join(d, "args")
open(fake, "w").write(f'#!/bin/sh\necho "$@" > {argf}\n'
                      f'echo "{now} {NEW} > 50:ff:20:00:00:09, ethertype IPv4 (0x0800), length 77: 1.1 > 1.53: 5+ A? ya.ru. (23)"\n'
                      "sleep 30\n")
os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
os.environ["TCPDUMP"] = fake
ra.tcpdump_path = real_path
ra.watch_tick(force=True)
for _ in range(50):
    if any(r[3] == "ya.ru" for r in ra.read_dns(now - 10)):
        break
    time.sleep(0.1)
eq(any(r[3] == "ya.ru" for r in ra.read_dns(now - 10)), True, "строка tcpdump дошла до журнала")
eq(f"ether src {NEW}" in open(argf).read() and "udp dst port 53" in open(argf).read(), True, "фильтр — только устройства из списка")
eq(ra.sniff["proc"].poll(), None, "запись идёт")
ok, t = ra.run("watch", ["list"])
eq((ok, f"сейчас {NEW}" in t, "⚠️" in t), (True, True, False), "watch list: " + t)
ok, t = ra.run("watch", ["off", "laptop"])
eq((ok, ra.load_watch()["devices"], ra.sniff["proc"]), (True, {}, None), "watch off — запись остановлена: " + t)

# --- бот: текст, кнопки ---
e = {"ts": time.mktime((2026, 12, 25, 16, 5, 0, 0, 0, -1)), "mac": NEW, "name": "Laptop", "what": "YouTube", "icon": "📺"}
eq(rw.text(e, now=e["ts"] + 60), "📺 Laptop открыл YouTube, 16:05", "текст сообщения")
eq(rw.parse_button(rw.kb_block(NEW)["inline_keyboard"][0][0]["callback_data"]), ("block", NEW), "кнопка «Закрыть»")
eq(rw.parse_button(rw.kb_unblock(NEW)["inline_keyboard"][0][0]["callback_data"]), ("unblock", NEW), "кнопка «Вернуть»")
eq(rw.parse_button("rw:b:; rm -rf /"), None, "чужое в кнопке не выполняем")
eq(len(rw.kb_block(NEW)["inline_keyboard"][0][0]["callback_data"].encode()) <= 64, True, "кнопка влезает в Telegram")
eq((rw.fresh(e, now=e["ts"] + 600), rw.fresh(e, now=e["ts"] + 4 * 3600)), (True, False), "старое задним числом не шлём")
print(f"ок, проверок: {n}")
