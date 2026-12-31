"""Службы голосом: закрытый список, перезапуск только бота. python3 bot/test_sluzhby.py"""
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sluzhby as S


class T(unittest.TestCase):
    def run_(self, *a, out="active\n"):
        with mock.patch.object(S.subprocess, "run", return_value=mock.Mock(stdout=out)) as r, mock.patch("builtins.print") as p:
            code = S.main(list(a))
        return code, p.call_args[0][0], [c[0][0] for c in r.call_args_list]

    def test_restart_only_bot(self):
        code, text, calls = self.run_("restart", "бот")
        self.assertEqual((code, calls[0]), (0, ["systemctl", "restart", "tg-bot.service"]))
        for x in ("колонка", "nginx", "ssh", "бот; reboot"):
            code, _, calls = self.run_("restart", x)
            self.assertEqual((code, calls), (1, []))

    def test_restart_failed(self):
        self.assertEqual(self.run_("restart", "бот", out="failed\n")[0], 1)

    def test_log(self):
        code, text, calls = self.run_("log", "бот", "999", out="ок\nключ 1234567890:AAbbccddeeffgghhiijjkkllmm\npassword=qwertyuiop\n")
        self.assertIn("40", calls[0])
        self.assertNotIn("AAbbcc", text)
        self.assertNotIn("qwerty", text)
        for bad in (["log", "xray"], ["log", "почта"], ["log", "бот", "-f"], ["log"], []):
            self.assertEqual(self.run_(*bad)[2], [])


if __name__ == "__main__":
    unittest.main()
