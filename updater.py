# -*- coding: utf-8 -*-
"""
Обновление программы через GitHub Releases.

Программа спрашивает у GitHub, какая версия последняя. Если новее,
скачивает установщик MinimapWriter-Setup.exe во временную папку, закрывается,
установщик тихо ставит новую версию поверх старой и запускает её.
Настройки (config.json) лежат рядом с exe и установщиком не трогаются.
(С 1.1.0 программа - папка с exe, а не один exe: так меньше ложных
срабатываний антивирусов.)
"""

import json
import os
import subprocess
import sys
import tempfile
import urllib.request

VERSION = "1.1.0"
REPO = "accmusic/minimap-writer"
ASSET_NAME = "MinimapWriter-Setup.exe"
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


def app_dir():
    return os.path.dirname(os.path.abspath(sys.executable))


def is_installed():
    """Стоит ли программа через установщик (рядом есть деинсталлятор)."""
    return os.path.exists(os.path.join(app_dir(), "unins000.exe"))


def download_and_restart(url, progress=lambda done, total: None):
    """Скачивает установщик и запускает обновление. После вызова программу надо закрыть."""
    if not is_frozen():
        raise RuntimeError("Обновление работает только в установленной версии")
    setup = os.path.join(tempfile.gettempdir(), "MinimapWriter-Setup-update.exe")
    req = urllib.request.Request(url, headers={"User-Agent": "MinimapWriter-updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(setup, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            progress(done, total)
    if os.path.getsize(setup) < 1_000_000:
        os.remove(setup)
        raise RuntimeError("Скачанный файл слишком маленький, обновление отменено")

    exe = sys.executable
    if is_installed():
        # тихая установка поверх, потом запуск новой версии
        run = ('"%s" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS\r\n'
               'start "" "%s"\r\n' % (setup, exe))
    else:
        # переносная версия: открываем обычный установщик
        run = 'start "" "%s"\r\n' % setup
    bat = os.path.join(tempfile.gettempdir(), "minimap_writer_update.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write("@echo off\r\nchcp 65001 >nul\r\nping -n 3 127.0.0.1 >nul\r\n" + run +
                'del "%s" >nul 2>nul\r\ndel "%%~f0"\r\n' % ("" if not is_installed() else setup))
    # Новый процесс не должен унаследовать переменные PyInstaller от старого
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_MEI", "_PYI"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = 0x08000000  # CREATE_NO_WINDOW
    subprocess.Popen(["cmd", "/c", bat], creationflags=flags, close_fds=True, env=env)
