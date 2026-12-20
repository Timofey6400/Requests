#!/usr/bin/env python3
"""Поиск аккаунтов по никнейму на разных сайтах.

Примеры:
    python username_search.py torvalds
    python username_search.py torvalds -o result.json -w 20 -v
    python username_search.py --selftest
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

try:
    from tqdm import tqdm
except ImportError:  # прогресс-бар необязателен
    tqdm = None

log = logging.getLogger("username_search")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

DEFAULT_SITES_FILE = Path(__file__).with_name("sites.json")

FOUND, NOT_FOUND, UNKNOWN, ERROR, SKIPPED = (
    "found", "not_found", "unknown", "error", "skipped",
)


@dataclass
class Result:
    platform: str
    status: str  # found / not_found / unknown / error / skipped
    url: str
    note: str = ""


# ---------------------------------------------------------------- конфиг ----

def load_sites(path: Path) -> dict[str, dict]:
    try:
        with open(path, encoding="utf-8") as f:
            sites = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"Не удалось прочитать {path}: {e}")

    for name, cfg in sites.items():
        if "{}" not in cfg.get("url", ""):
            sys.exit(f"[{name}] в поле 'url' нет шаблона {{}}")
        if "probe" in cfg and "{}" not in cfg["probe"]:
            sys.exit(f"[{name}] в поле 'probe' нет шаблона {{}}")
    return sites


# ------------------------------------------------------- вежливость к сайтам ----

class DomainLimiter:
    """Минимальная пауза между запросами к одному и тому же домену."""

    def __init__(self, interval: float):
        self.interval = interval
        self._lock = threading.Lock()
        self._next: dict[str, float] = {}

    def wait(self, url: str) -> None:
        if self.interval <= 0:
            return
        host = urlparse(url).netloc
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next.get(host, 0.0))
            self._next[host] = start + self.interval
        delay = start - now
        if delay > 0:
            time.sleep(delay)


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    retry = Retry(
        total=2,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        respect_retry_after_header=True,
        raise_on_status=False,  # после повторов вернём ответ как есть
    )
    adapter = HTTPAdapter(max_retries=retry, pool_maxsize=50)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


# -------------------------------------------------------------- проверка ----

def check_site(
    session: requests.Session,
    platform: str,
    cfg: dict,
    username: str,
    timeout: float,
    limiter: DomainLimiter,
) -> Result:
    encoded = quote(username, safe="")
    profile_url = cfg["url"].format(encoded)
    probe_url = cfg.get("probe", cfg["url"]).format(encoded)

    # 1. Валидация ника под правила конкретного сайта
    regex = cfg.get("regex")
    if regex and not re.fullmatch(regex, username):
        return Result(platform, SKIPPED, profile_url, "ник не подходит под правила сайта")

    # 2. Запрос
    limiter.wait(probe_url)
    try:
        r = session.get(probe_url, timeout=timeout)
    except requests.RequestException as e:
        log.debug("[%s] ошибка запроса: %s", platform, e)
        return Result(platform, ERROR, profile_url, type(e).__name__)

    log.debug("[%s] %s -> %s (итоговый URL: %s)", platform, probe_url, r.status_code, r.url)

    # 3. Анализ ответа
    if r.status_code in cfg.get("missing_codes", [404]):
        return Result(platform, NOT_FOUND, profile_url)
    if r.status_code != 200:
        return Result(platform, UNKNOWN, profile_url, f"HTTP {r.status_code}")

    # Редирект в другое место часто означает, что профиля нет
    if cfg.get("redirect_means_missing"):
        final = unquote(r.url).rstrip("/").lower()
        expected = unquote(probe_url).rstrip("/").lower()
        if final != expected:
            return Result(platform, NOT_FOUND, profile_url, "редирект на другую страницу")

    text = r.text
    if "missing_text" in cfg and cfg["missing_text"] in text:
        return Result(platform, NOT_FOUND, profile_url)
    if "found_text" in cfg and cfg["found_text"] not in text:
        return Result(platform, NOT_FOUND, profile_url)

    return Result(platform, FOUND, profile_url)


def run_checks(
    session: requests.Session,
    jobs: list[tuple[str, dict, str]],
    workers: int,
    timeout: float,
    limiter: DomainLimiter,
    progress: bool,
) -> list[Result]:
    def work(job: tuple[str, dict, str]) -> Result:
        platform, cfg, nick = job
        return check_site(session, platform, cfg, nick, timeout, limiter)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        iterator = executor.map(work, jobs)  # порядок результатов = порядок jobs
        if progress and tqdm:
            iterator = tqdm(iterator, total=len(jobs), desc="Проверка",
                            unit="сайт", file=sys.stderr)
        return list(iterator)


# ------------------------------------------------------------- самотест ----

def run_selftest(session, sites, workers, timeout, limiter, progress) -> int:
    """Для каждого сайта проверяет заведомо существующий и заведомо несуществующий ник."""
    jobs: list[tuple[str, dict, str]] = []
    skipped_names = []
    for name, cfg in sites.items():
        if "exists" in cfg and "missing" in cfg:
            jobs.append((name, cfg, cfg["exists"]))
            jobs.append((name, cfg, cfg["missing"]))
        else:
            skipped_names.append(name)

    results = run_checks(session, jobs, workers, timeout, limiter, progress)

    failures = 0
    print("\n--- Самопроверка правил ---")
    for exists_res, missing_res in zip(results[0::2], results[1::2]):
        ok = exists_res.status == FOUND and missing_res.status == NOT_FOUND
        if ok:
            print(f"[OK]   {exists_res.platform}")
        else:
            failures += 1
            print(
                f"[FAIL] {exists_res.platform}: "
                f"существующий ник -> {exists_res.status} {exists_res.note}".rstrip()
                + f"; несуществующий -> {missing_res.status} {missing_res.note}".rstrip()
            )
    for name in skipped_names:
        print(f"[--]   {name}: нет тестовых ников (exists/missing)")

    print(f"\nПровалено: {failures} из {len(results) // 2}")
    return 1 if failures else 0


# ----------------------------------------------------------------- вывод ----

def print_report(username: str, results: list[Result]) -> None:
    print(f"\n--- Поиск информации о @{username} ---")
    for r in results:
        if r.status == FOUND:
            print(f"[+] {r.platform}: {r.url}")

    problems = [r for r in results if r.status in (UNKNOWN, ERROR)]
    if problems:
        print("\nНе удалось проверить:")
        for r in problems:
            print(f"[?] {r.platform}: {r.note}")

    skipped = [r for r in results if r.status == SKIPPED]
    if skipped:
        print("\nПропущено:")
        for r in skipped:
            print(f"[-] {r.platform}: {r.note}")

    found = sum(r.status == FOUND for r in results)
    print(f"\nНайдено: {found} из {len(results)}")


def save_json(path: str, username: str, results: list[Result]) -> None:
    data = {"username": username, "results": [asdict(r) for r in results]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Результат сохранён в {path}")


# ------------------------------------------------------------------ main ----

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Поиск аккаунтов по никнейму")
    p.add_argument("username", nargs="?", help="никнейм (если не задан, спросим)")
    p.add_argument("-w", "--workers", type=int, default=10, help="число потоков (по умолчанию 10)")
    p.add_argument("-t", "--timeout", type=float, default=8, help="таймаут запроса, сек (по умолчанию 8)")
    p.add_argument("-d", "--delay", type=float, default=0.3,
                   help="пауза между запросами к одному домену, сек (по умолчанию 0.3)")
    p.add_argument("-s", "--sites", default=str(DEFAULT_SITES_FILE), help="путь к sites.json")
    p.add_argument("-o", "--output", help="сохранить результат в JSON-файл")
    p.add_argument("--selftest", action="store_true", help="проверить правила на известных никах")
    p.add_argument("--no-progress", action="store_true", help="отключить прогресс-бар")
    p.add_argument("-v", "--verbose", action="store_true", help="подробный лог")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    sites = load_sites(Path(args.sites))
    limiter = DomainLimiter(args.delay)
    progress = not args.no_progress

    with make_session() as session:
        if args.selftest:
            return run_selftest(session, sites, args.workers, args.timeout, limiter, progress)

        username = (args.username or input("Введите никнейм: ")).strip().lstrip("@")
        if not username:
            print("Пустой никнейм.")
            return 1

        jobs = [(name, cfg, username) for name, cfg in sites.items()]
        results = run_checks(session, jobs, args.workers, args.timeout, limiter, progress)

    print_report(username, results)
    if args.output:
        save_json(args.output, username, results)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nПрервано.")
        sys.exit(130)