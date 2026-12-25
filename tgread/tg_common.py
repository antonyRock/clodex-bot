"""Общее для чтения Telegram под аккаунтом владельца (Telethon).

Ключ программы и вид устройства — /root/.telegram-session/mtproto.json (600), сеанс — owner.session там же.
Файлы сеанса — полный доступ к аккаунту: не копировать, не коммитить, в синхронизацию не класть.
Чтение — у всех скриптов. Пишут только два, и оба — после кнопки владельца в боте: publish.py (пост в его канал)
и send_user.py (сообщение человеку или в группу). Вступать в чаты и удалять отправленное не умеет ни один.
"""
import json
from pathlib import Path
from telethon import TelegramClient

DIR = Path("/root/.telegram-session")


def client(session=None):
    c = json.loads((DIR / "mtproto.json").read_text())
    k = TelegramClient(str(session or DIR / "owner"), c["api_id"], c["api_hash"],
                       device_model=c.get("device_model", "Desktop"), system_version=c.get("system_version", "Windows 10"),
                       app_version=c.get("app_version", "5.8.3 x64"), lang_code=c.get("lang_code", "en"),
                       system_lang_code=c.get("system_lang_code", "en-US"),
                       flood_sleep_threshold=0)   # FloodWait не пересиживаем молча: сборщик останавливается и сообщает
    if c.get("lang_pack"):
        k._init_request.lang_pack = c["lang_pack"]
    return k
