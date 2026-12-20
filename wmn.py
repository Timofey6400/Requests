"""Загрузка и конвертация базы WhatsMyName (https://github.com/WebBreacher/WhatsMyName).

База — открытый список правил для сотен сайтов. Здесь она скачивается и
переводится в формат нашего sites.json (с несколькими дополнительными полями).
Результат сохраняется в wmn_sites.json рядом с программой.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import requests

WMN_URL = "https://raw.githubusercontent.com/WebBreacher/WhatsMyName/main/wmn-data.json"
PLACEHOLDER = "{account}"


def _tpl(text: str) -> str:
    """{account} -> {} (формат шаблонов этой программы)."""
    return text.replace(PLACEHOLDER, "{}")


def download(timeout: float = 60, proxy: str | None = None) -> dict:
    proxies = {"http": proxy, "https": proxy} if proxy else None
    r = requests.get(
        WMN_URL,
        timeout=timeout,
        proxies=proxies,
        headers={"User-Agent": "username-search (WhatsMyName importer)"},
    )
    r.raise_for_status()
    return r.json()


def convert(data: dict) -> dict[str, dict]:
    """Переводит данные WhatsMyName в словарь {название сайта: правило}."""
    sites: dict[str, dict] = {}
    for s in data.get("sites", []):
        if s.get("valid") is False:
            continue
        name, check = s.get("name"), s.get("uri_check")
        if not name or not check:
            continue

        pretty = s.get("uri_pretty")
        body = s.get("post_body")
        url = pretty if pretty and PLACEHOLDER in pretty else check
        if PLACEHOLDER not in url:
            continue  # нечего подставлять в ссылку на профиль
        if PLACEHOLDER not in check and not (body and PLACEHOLDER in body):
            continue  # ник некуда подставить в сам запрос

        cfg: dict = {"url": _tpl(url)}
        if url != check:
            cfg["probe"] = _tpl(check)

        e_code, m_code = s.get("e_code"), s.get("m_code")
        if isinstance(e_code, int):
            cfg["found_codes"] = [e_code]
        if isinstance(m_code, int):
            # если коды совпадают, «нет аккаунта» определяется только по тексту
            cfg["missing_codes"] = [] if m_code == e_code else [m_code]

        if s.get("e_string"):
            cfg["found_text"] = s["e_string"]
        if s.get("m_string"):
            cfg["missing_text"] = s["m_string"]
        if s.get("headers"):
            cfg["headers"] = {k: _tpl(str(v)) for k, v in s["headers"].items()}
        if body:
            cfg["post_body"] = _tpl(body)
        if s.get("strip_bad_char"):
            cfg["strip_chars"] = s["strip_bad_char"]
        if s.get("known"):
            cfg["exists"] = s["known"][0]
        if s.get("protection"):
            cfg["protection"] = list(s["protection"])

        cfg["category"] = s.get("cat") or "misc"
        cfg["follow_redirects"] = False  # коды 301/302 в базе заданы без следования редиректам
        sites[name] = cfg
    return sites


def update(path: Path, timeout: float = 60, proxy: str | None = None) -> int:
    """Скачивает базу, конвертирует и сохраняет в path. Возвращает число сайтов."""
    sites = convert(download(timeout=timeout, proxy=proxy))
    if not sites:
        raise ValueError("в скачанной базе не нашлось ни одного подходящего сайта")
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sites, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)  # атомарная замена, чтобы не оставить битый файл
    return len(sites)
