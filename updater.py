# -*- coding: utf-8 -*-
"""
Обновление программы через GitHub Releases.

Программа спрашивает у GitHub, какая версия последняя. Если новее,
скачивает MinimapWriter.exe рядом со своим exe, закрывается,
маленький .bat подменяет файл и запускает новую версию.
Настройки (config.json) лежат рядом с exe и не трогаются.
"""

import json
import os
import subprocess
import sys
import tempfile
import urllib.request

VERSION = "1.1.0"
REPO = "accmusic/minimap-writer"
ASSET_NAME = "MinimapWriter.exe"
API_URL = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_PAGE = "https://github.com/%s/releases/latest" % REPO


def is_frozen():
    return getattr(sys, "frozen", False)


def _ver(v):
    out = []
    for part in v.strip().lstrip("vV").split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def check_latest(timeout=6):
    """
    Возвращает (версия, ссылка_на_exe, описание) если есть версия новее,
    иначе None. Ошибки сети пробрасываются наружу.
    """
    req = urllib.request.Request(API_URL, headers={
        "User-Agent": "MinimapWriter-updater",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    tag = data.get("tag_name", "")
    if _ver(tag) <= _ver(VERSION):
        return None
    url = None
    for a in data.get("assets", []):
        if a.get("name") == ASSET_NAME:
            url = a.get("browser_download_url")
    if not url:
        return None
    return tag.lstrip("vV"), url, data.get("body") or ""


def cleanup_leftovers():
    """Убирает недокачанный/непримененный MinimapWriter.exe.new от прошлого обновления."""
    if is_frozen():
        try:
            os.remove(sys.executable + ".new")
        except OSError:
            pass


def download_and_restart(url, progress=lambda done, total: None):
    """Скачивает новый exe и запускает подмену. После вызова программу надо закрыть."""
    if not is_frozen():
        raise RuntimeError("Обновление работает только в версии .exe")
    exe = sys.executable
    new = exe + ".new"
    req = urllib.request.Request(url, headers={"User-Agent": "MinimapWriter-updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(new, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            progress(done, total)
    if os.path.getsize(new) < 1_000_000:
        os.remove(new)
        raise RuntimeError("Скачанный файл слишком маленький, обновление отменено")

    bat = os.path.join(tempfile.gettempdir(), "minimap_writer_update.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write(
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "set n=0\r\n"
            ":wait\r\n"
            "ping -n 2 127.0.0.1 >nul\r\n"
            "set /a n+=1\r\n"
            'move /y "%s" "%s" >nul 2>nul && goto ok\r\n'
            "if %%n%% lss 30 goto wait\r\n"
            "goto end\r\n"
            ":ok\r\n"
            'start "" "%s"\r\n'
            ":end\r\n"
            'del "%%~f0"\r\n' % (new, exe, exe)
        )
    # Новый exe не должен унаследовать переменные PyInstaller от старого процесса,
    # иначе он ищет свои файлы во временной папке старого и падает с ошибкой python312.dll
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_MEI", "_PYI"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = 0x08000000  # CREATE_NO_WINDOW
    subprocess.Popen(["cmd", "/c", bat], creationflags=flags, close_fds=True, env=env)
