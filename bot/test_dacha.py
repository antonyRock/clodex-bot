"""Дача: режимы и отчёт на поддельном облаке. python3 bot/test_dacha.py"""
import copy, json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dacha as D

D.PAUSE = 0


def th(i, name, t, lo="5.0", hi="7.0", auto=0, sw="on", online=True):
    return {"deviceid": i, "name": name, "online": online, "extra": {"uiid": 181}, "params": {
        "currentTemperature": t, "switch": sw, "autoControlEnabled": auto, "autoControl": [{"deviceType": "temperature",
        "effTime": {"days": [0, 1]}, "targets": [{"high": hi, "reaction": {"switch": "off"}}, {"low": lo, "reaction": {"switch": "on"}}]}]}}


def plug(i, name, sw="on", online=True):
    return {"deviceid": i, "name": name, "online": online, "extra": {"uiid": 190}, "params": {"switches": [{"switch": sw, "outlet": 0}]}}


class Fake:
    """Облако: дома, запись параметров, сбои по списку, просроченный ключ."""
    def __init__(self):
        self.homes = {"Дом": [th("a", "Кухня", "24.7"), th("b", "Спальня", "25.8"), plug("w", "Бойлер"), plug("n", "Интернет")],
                      "Второй": [{"deviceid": "m", "name": "Зал", "online": True, "extra": {"uiid": 15}, "params": {
                          "currentTemperature": "4.3", "switch": "off", "mainSwitch": "on", "deviceType": "temperature",
                          "targets": [{"targetHigh": "6", "reaction": {"switch": "off"}}, {"targetLow": "3", "reaction": {"switch": "on"}}]}},
                          {"deviceid": "k", "name": "Кабинет", "online": True, "extra": {"uiid": 15}, "params": {
                          "currentTemperature": "19", "switch": "on", "mainSwitch": "on", "deviceType": "temperature",
                          "targets": [{"targetHigh": "22", "reaction": {"switch": "off"}}, {"targetLow": "20", "reaction": {"switch": "on"}}]}},
                          plug("mb", "Бойлер")]}
        self.sets, self.fail, self.expired, self.logins = [], {}, False, 0

    def http(self, url, data=None, headers=None):
        path, body = url.split("coolkit.cc")[1], json.loads(data) if data else None
        if path == "/v2/user/login":
            self.logins += 1
            self.expired = False
            return {"error": 0, "data": {"at": "k"}} if body["password"] == "p" else {"error": 10001}
        if self.expired:
            raise D.Relogin()
        if path == "/v2/family":
            return {"error": 0, "data": {"familyList": [{"id": n, "name": n} for n in self.homes]}}
        if path.startswith("/v2/device/thing?"):
            n = D.urllib.parse.parse_qs(path.split("?")[1])["familyid"][0]
            return {"error": 0, "data": {"thingList": [{"itemData": copy.deepcopy(d)} for d in self.homes[n]]}}
        self.sets.append((body["id"], body["params"]))
        if self.fail.get(body["id"], 0) > 0:
            self.fail[body["id"]] -= 1
            return {"error": 4002}
        next(d for h in self.homes.values() for d in h if d["deviceid"] == body["id"])["params"].update(body["params"])
        return {"error": 0}


class T(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.conf = os.path.join(self.dir.name, "e.env")
        open(self.conf, "w").write("EWL_LOGIN=a@b.c\nEWL_PASS=p\nEWL_HOME=Дом\nEWL_HOME2=Второй\nEWL_HOME2_WINTER=Зал=3-6\n")
        self.f = Fake()
        for p in (mock.patch.object(D, "CONF", self.conf), mock.patch.object(D, "http", self.f.http)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.dir.cleanup)

    def run_(self, *a):
        with mock.patch("builtins.print") as p:
            code = D.main(list(a))
        return code, p.call_args[0][0]

    def test_modes(self):
        for name, (lo, hi, sw) in {"зимний": (5, 7, "off"), "комфорт": (23, 24, "on"), "прогрев": (26, 27, "on")}.items():
            code, text = self.run_("mode", name)
            self.assertEqual(code, 0, text)
            self.assertTrue(all(D.limits(d) == (lo, hi, True) for d in self.f.homes["Дом"][:2]))
            self.assertEqual(D.outlet(self.f.homes["Дом"][2]), sw)
            self.assertIn("2 из 2", text)
            self.assertIn(f"Режим: {name.capitalize()}", text)

    def test_only_heaters_and_boiler(self):
        self.run_("mode", "Зимний")
        self.assertEqual({i for i, _ in self.f.sets}, {"a", "b", "w"})   # розетка интернета и второй дом не тронуты
        self.assertEqual(self.f.sets[0][1]["autoControl"][0]["effTime"], {"days": [0, 1]})
        self.assertEqual(self.f.sets[0][1]["autoControl"][0]["targets"][0]["high"], "7.0")

    def test_repeat_is_silent(self):
        self.run_("mode", "зимний")
        n = len(self.f.sets)
        self.assertEqual(self.run_("mode", "зимний")[0], 0)
        self.assertEqual(len(self.f.sets), n)

    def test_dry(self):
        code, text = self.run_("mode", "комфорт", "проба")
        self.assertEqual((code, self.f.sets), (0, []))
        self.assertIn("Кухня: 23–24, «Авто» включить", text)

    def test_retry_and_failure(self):
        self.f.fail = {"a": 1}
        self.assertEqual(self.run_("mode", "комфорт")[0], 0)
        self.f.fail = {"a": 9}
        code, text = self.run_("mode", "зимний")
        self.assertEqual(code, 1)
        self.assertIn("1 из 2", text)
        self.assertIn("Кухня — не приняло (код 4002)", text)

    def test_offline_and_custom(self):
        self.f.homes["Дом"][0]["online"] = False
        self.f.homes["Дом"][1]["params"]["autoControl"] *= 2
        code, text = self.run_("mode", "зимний")
        self.assertEqual(code, 1)
        self.assertIn("Кухня — не в сети", text)
        self.assertIn("Спальня — своя программа", text)
        self.assertEqual([i for i, _ in self.f.sets], ["w"])

    def test_own_limits(self):
        with open(self.conf, "a") as f:
            f.write("EWL_HOME_COMFORT=Спальня=24-26\n")
        self.f.homes["Дом"].append(th("c", "Чулан", "20", online=False))
        code, text = self.run_("mode", "комфорт")
        self.assertEqual([D.limits(d) for d in self.f.homes["Дом"][:2]], [(23, 24, True), (24, 26, True)])
        self.assertIn("выключать выше 24 °C; Спальня 24–26", text)
        self.assertIn("Режим: Комфорт", self.run_("report")[1])   # молчащий чулан режим не прячет
        self.run_("mode", "зимний")
        self.assertEqual(D.limits(self.f.homes["Дом"][1]), (5, 7, True))   # другие режимы — общие границы
        self.assertIn("Режим: Зимний", self.run_("report")[1])
        self.run_("mode", "комфорт", "мама")
        self.assertEqual(D.limits(self.f.homes["Второй"][0]), (23, 24, True))
        with open(self.conf, "a") as f:
            f.write("EWL_HOME_COMFORT=Спальня=24-60\n")
        self.f.sets.clear()
        with self.assertRaisesRegex(D.Err, "неверные границы"):
            D.main(["mode", "комфорт"])
        self.assertEqual(self.f.sets, [])

    def test_own_limits_names_with_brackets(self):
        """Имена комнат со скобками и пробелами («Туалет (2 этаж)») разбираются, кавычки в настройках не мешают."""
        with open(self.conf, "a") as f:
            f.write('EWL_HOME_COMFORT="Спальня=24-26, Туалет (2 этаж)=25-26,Туалет (М)=25-26"\n')
        self.f.homes["Дом"] += [th("t2", "Туалет (2 этаж)", "23.7"), th("tm", "Туалет (м)", "23.8")]
        code, text = self.run_("mode", "комфорт", "проба")
        self.assertEqual(self.f.sets, [])   # проба ничего не меняет
        self.run_("mode", "комфорт")
        lim = {d["name"]: D.limits(d) for d in self.f.homes["Дом"] if d["deviceid"] in ("a", "b", "t2", "tm")}
        self.assertEqual(lim, {"Кухня": (23, 24, True), "Спальня": (24, 26, True),
                               "Туалет (2 этаж)": (25, 26, True), "Туалет (м)": (25, 26, True)})
        self.assertIn("Режим: Комфорт", self.run_("report")[1])

    def test_mama(self):
        code, text = self.run_("mode", "зимний", "мама")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.f.sets, [("k", {"mainSwitch": "off", "deviceType": "normal", "switch": "off"})])   # Зал уже 3–6
        self.assertIn("2 из 2", text)
        self.f.sets.clear()
        self.assertEqual(self.run_("mode", "комфорт", "мама")[0], 0)
        self.assertEqual({i for i, _ in self.f.sets}, {"k", "m"})   # ни бойлера, ни своего дома
        self.assertTrue(all(D.limits(d) == (23, 24, True) for d in self.f.homes["Второй"][:2]))
        self.assertEqual(self.run_("mode", "зимний", "мама")[0], 0)
        self.assertEqual(D.limits(self.f.homes["Второй"][0]), (3, 6, True))

    def test_mama_renamed_room(self):
        self.f.homes["Второй"][0]["name"] = "Другое"
        with self.assertRaisesRegex(D.Err, "Не нашёл комнаты с водой: зал"):
            D.main(["mode", "зимний", "мама"])
        self.assertEqual(self.f.sets, [])

    def test_boiler_offline(self):
        self.f.homes["Дом"][2]["online"] = False
        code, text = self.run_("mode", "зимний")
        self.assertEqual(code, 1)
        self.assertIn("❗️ Бойлер — не в сети", text)
        self.assertNotIn("🚿 Бойлер выключен\n", text)

    def test_report(self):
        text = self.run_("report")[1]
        self.assertIn("Греют: 2 из 2", text)
        self.assertIn("все реле", text)
        self.assertNotIn("Второй", text)
        self.assertIn("Зал — 4,3 °C (3–6)", self.run_("report", "все")[1])
        for d in self.f.homes["Дом"]:
            d["online"] = False
        self.assertIn("нет интернета или света", self.run_("report")[1])

    def dogon(self):
        with mock.patch.object(D, "tell") as t, mock.patch("builtins.print"):
            self.assertEqual(D.main(["dogon"]), 0)
        return "\n".join(c[0][0] for c in t.call_args_list)

    def test_dogon(self):
        a, b, w = self.f.homes["Дом"][:3]
        a["online"] = w["online"] = False
        text = self.run_("mode", "комфорт")[1]
        self.assertTrue(text.startswith("❗️"))
        self.assertIn("приказ «Комфорт» не получили:**\n❗️ Кухня — не в сети\n❗️ Бойлер — не в сети\nОтправлю сам", text)
        self.assertEqual(text.count("не получили"), 1)   # в ответе на режим — один раз
        rep = self.run_("report")[1]
        self.assertIn("❗️ Кухня — не в сети", rep)
        self.assertNotIn("«Авто» выключено", rep)
        self.assertEqual(os.stat(self.conf + ".pending").st_mode & 0o777, 0o600)
        self.f.sets.clear()
        self.assertEqual((self.dogon(), self.f.sets), ("", []))   # ещё не в сети — молчит
        b["params"]["autoControlEnabled"] = 0   # получил приказ, потом выключили руками — не трогаем
        a["online"] = True
        w["params"]["switches"][0]["switch"] = "off"
        text = self.dogon()
        self.assertIn("дошёл — Кухня\n❗️ Ещё ждут: Бойлер", text)
        self.assertEqual([i for i, _ in self.f.sets], ["a"])
        self.assertEqual(D.limits(a), (23, 24, True))
        w["online"] = True
        self.assertIn("дошёл — Бойлер", self.dogon())
        self.assertEqual(D.outlet(w), "on")
        self.assertFalse(os.path.exists(self.conf + ".pending"))
        self.assertIn("«Авто» выключено, сами не включатся, даже если похолодает: Спальня", self.run_("report")[1])
        with mock.patch.object(D, "Cloud") as c:   # ждать некого — в облако не ходим
            self.assertEqual(self.dogon(), "")
            c.assert_not_called()

    def test_dogon_last_order_wins(self):
        a = self.f.homes["Дом"][0]
        a["online"] = False
        self.run_("mode", "прогрев")
        self.run_("mode", "зимний")
        a["online"] = True
        self.dogon()
        self.assertEqual(D.limits(a), (5, 7, True))

    def test_dogon_unconfirmed_and_broken(self):
        self.f.fail = {"a": 3}
        self.run_("mode", "комфорт")
        self.assertEqual(self.dogon(), "")   # снова не приняло — ждёт дальше
        self.assertIn("Кухня", self.dogon())
        self.run_("mode", "прогрев")
        with mock.patch.object(D.Cloud, "set", side_effect=D.Err("обрыв")):
            with self.assertRaises(D.Err):
                D.main(["mode", "зимний"])
        self.dogon()   # обрыв на середине: доводим последний режим
        self.assertTrue(all(D.limits(d) == (5, 7, True) for d in self.f.homes["Дом"][:2]))
        self.assertEqual(D.outlet(self.f.homes["Дом"][2]), "off")

    def test_dogon_cloud_down_and_renamed(self):
        a = self.f.homes["Дом"][0]
        a["online"] = False
        self.run_("mode", "комфорт")
        with mock.patch.object(D.Cloud, "homes", side_effect=D.Err("нет связи")):
            self.assertEqual(self.dogon(), "")
        a["online"], a["name"] = True, "Веранда"
        self.f.sets.clear()
        self.assertEqual((self.dogon(), self.f.sets), ("", []))

    def test_dogon_expires(self):
        a = self.f.homes["Дом"][0]
        a["online"] = False
        for mode, stays in (("комфорт", False), ("зимний", True)):
            self.run_("mode", mode)
            p = D.pending()
            p["Дом"]["ts"] -= D.WAIT + 1
            with open(self.conf + ".pending", "w") as f:
                json.dump(p, f)
            self.assertEqual("за 3 дня" in self.dogon(), not stays)
            self.assertEqual("Дом" in D.pending(), stays)

    def test_dogon_mama(self):
        self.f.homes["Второй"][1]["online"] = False
        self.run_("mode", "зимний", "мама")
        self.f.homes["Второй"][1]["online"] = True
        self.f.sets.clear()
        self.assertIn("Кабинет", self.dogon())
        self.assertEqual(self.f.sets, [("k", {"mainSwitch": "off", "deviceType": "normal", "switch": "off"})])

    def test_room(self):
        self.assertIn("Кухня: держит 23–24 °C", self.run_("room", "кухне", "on")[1])
        self.assertEqual({i for i, _ in self.f.sets}, {"a"})   # соседние реле и бойлер не тронуты
        self.assertIn("защищает воду", self.run_("room", "кухня", "off")[1])
        self.assertEqual(D.limits(self.f.homes["Дом"][0]), (5, 7, True))
        self.run_("room", "Спальня", "22")
        self.assertEqual(D.limits(self.f.homes["Дом"][1]), (21, 22, True))
        self.f.sets.clear()
        self.assertIn("Проба", self.run_("room", "Спальня", "on", "проба")[1])
        self.assertEqual(self.f.sets, [])
        for bad in (["room", "веранда", "on"], ["room", "кухня", "40"], ["room", "кухня", "может"]):
            with self.assertRaises(D.Err):
                D.main(bad)
        self.assertEqual(self.f.sets, [])

    def test_room_mama(self):
        self.run_("room", "кабинет", "off", "мама")   # воды нет — выключается совсем
        self.assertEqual(self.f.sets, [("k", {"mainSwitch": "off", "deviceType": "normal", "switch": "off"})])
        self.run_("room", "зал", "on", "мама")
        self.assertEqual(D.limits(self.f.homes["Второй"][0]), (23, 24, True))
        self.run_("room", "зал", "off", "мама")       # комната с водой — остаётся защита
        self.assertEqual(D.limits(self.f.homes["Второй"][0]), (3, 6, True))

    def test_room_beats_pending(self):
        a = self.f.homes["Дом"][0]
        a["online"] = False
        self.run_("mode", "зимний")
        with self.assertRaisesRegex(D.Err, "не в сети"):
            D.main(["room", "кухня", "on"])
        self.assertIn("Дом", D.pending())             # приказ не ушёл — прежний режим ждёт дальше
        a["online"] = True
        self.run_("room", "кухня", "on")
        self.dogon()
        self.assertEqual(D.limits(a), (23, 24, True))

    def test_room_ambiguous(self):
        self.f.homes["Дом"] += [th("t2", "Туалет (2 этаж)", "8"), th("tm", "Туалет (М)", "8")]
        with self.assertRaisesRegex(D.Err, "несколько"):
            D.main(["room", "туалет", "on"])
        self.run_("room", "туалет 2 этаж", "on")
        self.assertEqual({i for i, _ in self.f.sets}, {"t2"})

    def test_token(self):
        self.run_("report")
        self.run_("report")
        self.assertEqual(self.f.logins, 1)
        self.f.expired = True
        self.assertEqual(self.run_("report")[0], 0)
        self.assertEqual(self.f.logins, 2)
        self.assertEqual(os.stat(self.conf + ".token").st_mode & 0o777, 0o600)

    def test_errors(self):
        self.assertEqual(self.run_("mode", "жара")[0], 2)
        self.assertEqual(self.run_("report", "x")[0], 2)
        open(self.conf, "w").write("EWL_LOGIN=a@b.c\nEWL_PASS=bad\nEWL_HOME=Дом\n")
        with self.assertRaisesRegex(D.Err, "почту и пароль") as e:
            D.main(["report"])
        self.assertNotIn("bad", str(e.exception))


if __name__ == "__main__":
    unittest.main()
