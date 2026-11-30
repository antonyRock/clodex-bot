#!/usr/bin/env python3
"""Один раз: войти в Telegram владельца и создать сеанс.

login.py +7XXXXXXXXXX — запустить в фоне; код из Telegram и облачный пароль скрипт ждёт в файле
/root/.telegram-session/code.txt (агент спрашивает их у владельца в VS Code — НЕ в Telegram:
пересланный в Telegram код Telegram сразу гасит). Пароль нигде не сохраняется, файл удаляется после чтения.
"""
import asyncio, os, sys, time
from telethon.errors import SessionPasswordNeededError
from tg_common import client, DIR

CODE = DIR / "code.txt"


def wait(what, minutes=20):
    CODE.unlink(missing_ok=True)
    print("WAIT", what, flush=True)
    end = time.time() + minutes * 60
    while time.time() < end:
        if CODE.exists():
            v = CODE.read_text().strip()
            CODE.unlink()
            return v
        time.sleep(2)
    sys.exit("timeout")


async def main(phone):
    k = client()
    await k.connect()
    if not await k.is_user_authorized():
        await k.send_code_request(phone)
        try:
            await k.sign_in(phone, wait("code").replace(" ", "").replace("-", ""))
        except SessionPasswordNeededError:
            for _ in range(3):   # пароль часто набирают не в той раскладке — даём ещё попытку
                try:
                    await k.sign_in(password=wait("password"))
                    break
                except Exception as e:
                    print("BAD_PASSWORD", type(e).__name__, flush=True)
    me = await k.get_me()
    print("LOGGED_IN", me.first_name, me.username, flush=True)
    await k.disconnect()
    os.chmod(DIR / "owner.session", 0o600)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
