"""Проверки писем с вложениями — без сети и без Telegram: python3 bot/test_mailsend.py
Главное: прикладываются только файлы из папки Claude_AI, лимиты понятны, уходит ровно то, что показано,
русские имена файлов доходят целыми, ответ в переписку сохраняет нить."""
import email, os, sys, tempfile
from email import policy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mailsend

tmp = tempfile.mkdtemp()
base = f"{tmp}/base"
mailsend.WORKDIR = base
os.makedirs(f"{base}/Фото")
os.makedirs(f"{base}/06_Доступы")
os.makedirs(f"{base}/.stversions")
ok = 0


def eq(got, want, what):
    global ok
    if got != want:
        sys.exit(f"ОШИБКА: {what}\n  получено: {got!r}\n  ожидалось: {want!r}")
    ok += 1


def put(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


jpg1 = put(f"{base}/Фото/Ошибка автозапуска 1.jpg", b"\xff\xd8\xff\xe0" + os.urandom(3000))
jpg2 = put(f"{base}/Фото/Ошибка автозапуска 2.JPG", b"\xff\xd8\xff\xe0" + os.urandom(5000))
pdf = put(f"{base}/Фото/акт.pdf", b"%PDF-1.4 test")
odd = put(f"{base}/Фото/данные.qqzz", b"raw")
put(f"{base}/06_Доступы/Доступы.md", b"secret")
put(f"{base}/.stversions/old.jpg", b"x")
outside = put(f"{tmp}/вне.jpg", b"x")


def block(files=(), reply=""):
    head = "To: me@example.com\nSubject: Автозапуск\n" + (f"In-Reply-To: {reply}\n" if reply else "")
    head += "".join(f"File: {p}\n" for p in files)
    return f"Готово.\nEMAIL_DRAFT\n{head}---\nЗдравствуйте!\nСкриншоты во вложении.\nEND_EMAIL\nЖду «да»."


def roundtrip(d):
    msg = mailsend.build(d, "Отправитель", "me@example.com")
    return email.message_from_bytes(msg.as_bytes(), policy=policy.default)


# без блока — ничего не трогаем
eq(mailsend.extract("просто ответ"), ("просто ответ", None, None), "нет блока")

# 0 вложений — как раньше: простое письмо
text, d, err = mailsend.extract(block())
eq((text, err, d["files"]), ("Готово.\n\nЖду «да».", None, []), "0 вложений: блок вырезан, ошибок нет")
eq("📎" in mailsend.card(d), False, "0 вложений: в карточке нет списка файлов")
got = roundtrip(d)
eq((got.is_multipart(), got.get_content().strip()), (False, "Здравствуйте!\nСкриншоты во вложении."), "0 вложений: обычное письмо")

# 1 вложение
_, d, err = mailsend.extract(block([jpg1]))
eq((err, [f["name"] for f in d["files"]]), (None, ["Ошибка автозапуска 1.jpg"]), "1 вложение")
got = roundtrip(d)
att = list(got.iter_attachments())
eq([(a.get_filename(), a.get_content_type()) for a in att], [("Ошибка автозапуска 1.jpg", "image/jpeg")], "1 вложение: имя и тип")
eq(att[0].get_content(), open(jpg1, "rb").read(), "1 вложение: байты целы")
eq(got.get_body(("plain",)).get_content().strip(), "Здравствуйте!\nСкриншоты во вложении.", "1 вложение: текст на месте")

# 2 вложения + ответ в переписку
_, d, err = mailsend.extract(block([jpg1, jpg2], reply="<abc@mail.example>"))
eq(err, None, "2 вложения: без ошибок")
c = mailsend.card(d)
eq(("📎 Вложения (2, вместе 8 КБ):" in c, "• Ошибка автозапуска 1.jpg — 3 КБ" in c, "• Ошибка автозапуска 2.JPG — 5 КБ" in c),
   (True, True, True), "2 вложения: список с размерами в карточке")
got = roundtrip(d)
att = list(got.iter_attachments())
eq([a.get_filename() for a in att], ["Ошибка автозапуска 1.jpg", "Ошибка автозапуска 2.JPG"], "2 вложения: русские имена")
eq([a.get_content_type() for a in att], ["image/jpeg", "image/jpeg"], "2 вложения: тип по расширению, регистр не важен")
eq([a.get_content() for a in att], [open(jpg1, "rb").read(), open(jpg2, "rb").read()], "2 вложения: байты целы")
eq((got["In-Reply-To"], got["References"]), ("<abc@mail.example>", "<abc@mail.example>"), "ответ: нить сохраняется")
eq(got["Subject"], "Автозапуск", "тема на русском")

# тип по расширению; незнакомое — как двоичный файл
_, d, _ = mailsend.extract(block([pdf, odd]))
eq([a.get_content_type() for a in roundtrip(d).iter_attachments()], ["application/pdf", "application/octet-stream"], "типы файлов")

# повтор одного файла — одно вложение
_, d, err = mailsend.extract(block([jpg1, jpg1]))
eq((err, len(d["files"])), (None, 1), "повтор файла — один раз")

# пути вне Claude_AI, доступы, скрытые папки, обход через «..» и ссылку, относительный путь — отклоняются
link = f"{base}/Фото/ссылка.jpg"
os.symlink(outside, link)
for bad, what in [(outside, "вне Claude_AI"), (f"{base}/06_Доступы/Доступы.md", "доступы"),
                  (f"{base}/.stversions/old.jpg", "скрытая папка"), (f"{base}/Фото/../../вне.jpg", "обход через .."),
                  (link, "ссылка наружу"), ("Фото/акт.pdf", "относительный путь"), ("/etc/passwd", "системный файл")]:
    _, d, err = mailsend.extract(block([jpg1, bad]))
    eq((d["files"], "приложить нельзя" in (err or "")), ([], True), f"отклонено: {what}")

# файла нет
_, d, err = mailsend.extract(block([f"{base}/Фото/нет.jpg"]))
eq(err, "файл не найден: нет.jpg", "файла нет — понятная ошибка")

# больше 5 файлов
many = [put(f"{base}/Фото/{i}.png", b"p") for i in range(6)]
_, d, err = mailsend.extract(block(many))
eq((d["files"], err), ([], "вложений 6, можно не больше 5"), "больше 5 файлов")
_, d, err = mailsend.extract(block(many[:5]))
eq((err, len(d["files"])), (None, 5), "ровно 5 файлов можно")

# больше 20 МБ вместе
big1 = put(f"{base}/Фото/big1.jpg", b"\0" * (12 * 1024 * 1024))
big2 = put(f"{base}/Фото/big2.jpg", b"\0" * (9 * 1024 * 1024))
_, d, err = mailsend.extract(block([big1, big2]))
eq((d["files"], err), ([], "вложения вместе 21,0 МБ, можно не больше 20,0 МБ"), "превышение лимита — понятная ошибка")
_, d, err = mailsend.extract(block([big1]))
eq(err, None, "12 МБ — можно")

# файл поменялся после показа черновика — письмо не собирается
_, d, _ = mailsend.extract(block([jpg1, jpg2]))
put(jpg2, b"\xff\xd8 changed")
try:
    mailsend.build(d, "Отправитель", "me@example.com")
    sys.exit("ОШИБКА: изменённый файл ушёл бы в письме")
except ValueError as e:
    eq("изменился или пропал" in str(e), True, "изменённый файл останавливает отправку")
os.remove(jpg1)
try:
    mailsend.build(d, "Отправитель", "me@example.com")
    sys.exit("ОШИБКА: пропавший файл не остановил письмо")
except ValueError:
    ok += 1

# старый черновик без поля files (сохранён до обновления) — отправляется как раньше
eq(roundtrip({"to": "me@example.com", "subject": "т", "body": "текст"}).is_multipart(), False, "старый черновик")

print(f"ok: {ok} проверок")
