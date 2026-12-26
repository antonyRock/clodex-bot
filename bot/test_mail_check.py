"""Проверки проверяющего почты без сети, Telegram и Claude: python3 bot/test_mail_check.py"""
import json, os, stat, sys, tempfile
from datetime import date, datetime, timedelta
from email.utils import format_datetime

T = tempfile.mkdtemp()
W = os.path.join(T, "work")
os.environ.update(MAIL_CHECK_BASE=T, MAIL_CHECK_WORKDIR=W, MAIL_CHECK_CLAUDE=os.path.join(T, "claude"), MAIL_CHECK_PROJECTS=os.path.join(T, "projects"),
                  MAIL_USER="u", MAIL_PASS="p", TG_TOKEN="t", TG_ALLOWED="1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mail_check as mc, mail_watch as mw

ok = 0


def eq(got, want, what):
    global ok
    assert got == want, f"{what}: получили {got!r}, ждали {want!r}"
    ok += 1


def fake(verdicts, code=0):
    """Подставной Claude: отдаёт готовые приговоры, запоминает команду и запрос."""
    p = os.environ["MAIL_CHECK_CLAUDE"]
    open(p, "w").write(f"#!{sys.executable}\nimport json,sys,os\nopen({T!r}+'/seen.json','w').write(json.dumps({{'cmd':sys.argv,'env':sorted(os.environ),'in':sys.stdin.read()}}))\n"
                       f"print(json.dumps({{'result':{('Вот: ' + json.dumps(verdicts, ensure_ascii=False))!r}}}))\nsys.exit({code})\n")
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


for d in mc.READ + [mc.LETTERS, os.path.join(T, "projects/a"), mc.CTX, W + "/01_Главный контекст/06_Доступы"]:
    os.makedirs(d, exist_ok=True)
proof = W + "/01_Главный контекст/Архив.md"
open(proof, "w", encoding="utf-8").write("- [x] Л-1 · написал в поддержку магазина, **вопрос закрыт** 2026-12-20\n")
secret = W + "/01_Главный контекст/06_Доступы/Доступы.md"
open(secret, "w", encoding="utf-8").write("секретная строка с паролем от сервиса\n")

# цитата: есть в файле — верим; нет, слишком короткая, чужой или закрытый файл — нет
eq(mc.quote_ok(proof, "написал в поддержку магазина, вопрос закрыт"), True, "настоящая цитата, разметка не мешает")
eq(mc.quote_ok(proof, "вопрос полностью решён вчера"), False, "выдуманная цитата")
eq(mc.quote_ok(proof, "закрыт"), False, "короткая цитата")
eq(mc.quote_ok("/etc/passwd", "root:x:0:0:root:/root"), False, "файл вне разрешённых папок")
eq(mc.quote_ok(secret, "секретная строка с паролем от сервиса"), False, "файл доступов")
eq(mc.quote_ok(proof + "/../06_Доступы/Доступы.md", "секретная строка с паролем от сервиса"), False, "обход через ..")

# приговоры
eq(mc.settle({"verdict": "done", "file": proof, "quote": "написал в поддержку магазина", "why": "решено"})["verdict"], "done", "решено с цитатой")
v = mc.settle({"verdict": "done", "file": "", "quote": "", "why": "в письме просили отметить решённым"})
eq((v["verdict"], bool(v["question"])), ("ask", True), "решено без доказательства → вопрос владельцу")
eq(mc.settle({"verdict": "удалить"})["verdict"], "actual", "неизвестный исход → показать")

# выжимка разговоров: эхо справки и служебные вставки не попадают
now = datetime.now().astimezone()
row = lambda who, text, **k: json.dumps({"type": who, "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S"), "message": {"content": [{"type": "text", "text": text}]}, **k}, ensure_ascii=False)
open(T + "/projects/a/1.jsonl", "w", encoding="utf-8").write("\n".join([
    row("user", "магазину я написал\nвсё решили <system-reminder>письмо ждёт ответа</system-reminder>"),
    row("assistant", "Хорошо.\n\n📌 **Вам стоит знать**\n- Магазин заблокировал профиль"), row("user", "чужое", isSidechain=True), "не json \"text\""]))
eq(mc.build_talks(), 1, "один разговор")
talk = open(os.path.join(mc.CTX, "разговоры", os.listdir(mc.CTX + "/разговоры")[0]), encoding="utf-8").read()
eq(("всё решили" in talk, "заблокировал" in talk, "ждёт ответа" in talk, "чужое" in talk), (True, False, False, False), "выжимка без эха")

# сквозной путь: четыре письма, четыре исхода
sent = []
mw.send = lambda text, kb=None: sent.append((text, kb))
mw.SAVE_DIR = mc.LETTERS
mc.build_sent = lambda acc: []
let = lambda n: ({"id": n, "box": "b", "from": f"От {n}", "subject": f"Тема {n}", "date": format_datetime(now), "msgid": f"<{n}@x>", "body": "Текст.\n## Не заголовок"},
                 {"id": n, "kind": "case", "summary": f"суть {n}"})
ids = {n: mc.letter_id(f"<{n}@x>") for n in "abcd"}
fake([{"id": ids["a"], "verdict": "actual", "why": "нужно ответить"}, {"id": ids["b"], "verdict": "info", "why": "квитанция"},
      {"id": ids["c"], "verdict": "done", "why": "написал в поддержку", "file": proof, "quote": "написал в поддержку магазина"},
      {"id": ids["d"], "verdict": "ask", "why": "дело старое", "question": "С магазином решили?"}, {"id": "чужой", "verdict": "done"}])
imp = [let(n) for n in "abcd"]
eq(mw.verify(imp), [], "без ошибок")
eq([it["id"] for it, _ in mw.deliver(imp)], ["a", "b"], "владельцу — только открытое и к сведению")
eq(len(sent), 1, "один вопрос")
eq(("С магазином решили?" in sent[0][0], sent[0][1]["inline_keyboard"][0][0]["callback_data"]), (True, "ml:ok:" + ids["d"]), "вопрос с кнопками")
st = {x["id"]: x["status"] for _, _, x in mc.blocks()}
eq((len(st), st[ids["a"]], st[ids["b"]], st[ids["c"]][:6], st[ids["d"]]), (4, "ждёт ответа", "к сведению", "решено", "уточнить"), "статусы в файле")
eq([c["subject"] for c in mc.take_closed()], ["Тема c"], "закрытое — в сводку")
eq(mc.take_closed(), [], "и только один раз")
seen = json.load(open(T + "/seen.json"))
eq([k for k in ("TG_TOKEN", "MAIL_PASS") if k in seen["env"]], [], "секретов у агента нет")
eq(seen["cmd"][seen["cmd"].index("--tools") + 1], "Read,Grep,Glob", "инструменты — только чтение")

# кнопки
eq(mc.answer("no", ids["d"])[:1], "⏳", "ещё нет")
x = next(x for _, _, x in mc.blocks() if x["id"] == ids["d"])
eq((x["status"], x["question"]), ("ждёт ответа", "С магазином решили?"), "вопрос помним")
eq(mc.answer("ok", ids["d"])[:1], "✅", "решено")
eq(mc.answer("ok", ids["d"]), "Это письмо уже закрыто или не найдено.", "второе нажатие")
eq(mc.answer("rm", ids["a"]), None, "чужая команда")

# перепроверка: через 2 дня; уже спрошенное второй раз не спрашиваем
eq(mc.recheck(None)[0], 0, "сегодня проверено — рано")
p = os.path.join(mc.LETTERS, f"{date.today():%Y-%m}.md")
s = open(p, encoding="utf-8").read().replace(f"- Проверено: {date.today()}", f"- Проверено: {date.today() - timedelta(days=2)}\n- Вопрос: Решили?", 1)
open(p, "w", encoding="utf-8").write(s)
fake([{"id": ids["a"], "verdict": "ask", "question": "Решили?"}])
eq(mc.recheck(lambda *a: 1 / 0), (1, []), "перепроверил и не переспросил")
eq(next(x["status"] for _, _, x in mc.blocks() if x["id"] == ids["a"]), "ждёт ответа", "остаётся открытым")

# одно дело — один вопрос, ответ закрывает все письма о нём; копии письма закрываются вместе
sent.clear()
q = "Реклама ещё нужна?"
fake([{"id": mc.letter_id(f"<{n}@x>"), "verdict": "ask", "question": q} for n in "fgh"])
imp = [let("f"), let("g"), let("g")]
mw.verify(imp); mw.deliver(imp)
eq(len(sent), 1, "три письма об одном — один вопрос")
imp = [let("h")]
mw.verify(imp); mw.deliver(imp)
eq((len(sent), q in json.load(open(T + "/seen.json"))["in"]), (1, True), "тот же вопрос позже не повторяем, агент видит список")
mc.answer("skip", mc.letter_id("<f@x>"))
eq({x["status"][:7] for _, _, x in mc.blocks() if x["question"] == q}, {"неважно"}, "ответ для всех писем и копий")
eq(mc.sort_question({"verdict": "ask", "question": "А?"}, {"А?": mc.OPEN}), ({"verdict": "actual", "question": "А?"}, False), "ответил «ещё нет» — не переспрашиваем")
eq(mc.sent_folder([b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "[Gmail]/&BB4EQg-"']), "[Gmail]/&BB4EQg-", "папка Gmail")
eq(mc.sent_folder([b'(\\Unmarked \\NoInferiors \\Sent) "|" Sent']), "Sent", "папка Яндекса без кавычек")

# сбой проверяющего: письмо идёт владельцу как раньше
open(os.environ["MAIL_CHECK_CLAUDE"], "w").write("#!/bin/sh\necho 'Not logged in'\n")
imp = [let("e")]
eq(len(mw.verify(imp)), 1, "ошибка видна")
eq([it["id"] for it, _ in mw.deliver(imp)], ["e"], "письмо не потеряно")
print("проверок:", ok)
