#!/usr/bin/env python3
"""Поиск аккаунтов по никнейму: движок и консольная версия.

Примеры:
    python username_search.py ivan123
    python username_search.py ivan123 petrov -o result.html     # несколько ников, HTML-отчёт
    python username_search.py ivan123 --variants                # + варианты ника
    python username_search.py --update-wmn                      # скачать базу WhatsMyName
    python username_search.py ivan123 --wmn                     # искать и по базе WhatsMyName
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
from dataclasses import dataclass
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


def app_dir() -> Path:
    """Папка программы (для .exe — папка рядом с exe-файлом)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


DEFAULT_SITES_FILE = app_dir() / "sites.json"
WMN_CACHE_FILE = app_dir() / "wmn_sites.json"
DEFAULT_MISSING_NICK = "zxqwv9182734"  # заведомо несуществующий ник для самопроверки
MANUAL_CATEGORY = "Мои правила"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

FOUND, NOT_FOUND, UNKNOWN, ERROR, SKIPPED = (
    "found", "not_found", "unknown", "error", "skipped",
)


class ConfigError(Exception):
    """Ошибка в sites.json или другом файле с правилами."""


@dataclass
class Result:
    platform: str
    status: str  # found / not_found / unknown / error / skipped
    url: str
    note: str = ""
    username: str = ""
    category: str = ""


# ---------------------------------------------------------------- правила ----

def fill(template: str, value: str) -> str:
    """Подставляет значение вместо {} (в отличие от str.format, терпит другие скобки)."""
    return template.replace("{}", value)


def is_nsfw(category: str) -> bool:
    return "nsfw" in (category or "").lower()


def load_sites(path: Path, source: str = "manual") -> dict[str, dict]:
    try:
        with open(path, encoding="utf-8") as f:
            sites = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ConfigError(f"Не удалось прочитать {path}: {e}") from e
    if not isinstance(sites, dict):
        raise ConfigError(f"{path}: ожидался JSON-объект {{название: правило}}")

    for name, cfg in sites.items():
        if not isinstance(cfg, dict) or "{}" not in cfg.get("url", ""):
            raise ConfigError(f"[{name}] в поле 'url' нет шаблона {{}}")
        cfg.setdefault("category", MANUAL_CATEGORY if source == "manual" else "misc")
        cfg["source"] = source
    return sites


def load_all_sites(
    use_wmn: bool = True,
    sites_file: Path | None = None,
    wmn_file: Path | None = None,
) -> dict[str, dict]:
    """Свои правила (sites.json) + база WhatsMyName, если она скачана.

    При совпадении названий побеждают свои правила.
    """
    manual = load_sites(Path(sites_file or DEFAULT_SITES_FILE))
    sites = dict(manual)
    wmn_path = Path(wmn_file or WMN_CACHE_FILE)
    if use_wmn and wmn_path.exists():
        try:
            wmn_sites = load_sites(wmn_path, source="wmn")
        except ConfigError as e:
            log.warning("База WhatsMyName пропущена: %s", e)
            wmn_sites = {}
        taken = {n.lower() for n in manual}
        for name, cfg in wmn_sites.items():
            if name.lower() not in taken:
                sites[name] = cfg
    return sites


def filter_sites(sites: dict, categories: list[str] | None = None,
                 include_nsfw: bool = False) -> dict:
    if categories:
        wanted = {c.lower() for c in categories}
        return {n: c for n, c in sites.items() if (c.get("category") or "").lower() in wanted}
    if include_nsfw:
        return dict(sites)
    return {n: c for n, c in sites.items() if not is_nsfw(c.get("category", ""))}


# ------------------------------------------------------------------- ники ----

def parse_nicks(text: str) -> list[str]:
    """«ivan123, @petrov  test» -> ['ivan123', 'petrov', 'test']"""
    out: list[str] = []
    for part in re.split(r"[\s,;]+", text or ""):
        nick = part.strip().lstrip("@")
        if nick and nick not in out:
            out.append(nick)
    return out


def generate_variants(nick: str, limit: int = 8) -> list[str]:
    """Типичные варианты написания: ivan123 -> ivan_123, ivan.123, ivan-123 и т. п."""
    seps = "_.-"
    cands = [nick]
    m = re.fullmatch(r"([A-Za-z]+)(\d+)", nick)
    if m:  # разделитель между буквами и цифрами
        cands += [f"{m[1]}{s}{m[2]}" for s in seps]
    if any(s in nick for s in seps):  # замена или удаление существующих разделителей
        parts = [p for p in re.split(r"[_.\-]+", nick) if p]
        if len(parts) > 1:
            cands.append("".join(parts))
            cands += [s.join(parts) for s in seps]
    seen: set[str] = set()
    out = []
    for v in cands:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out[:limit]


def expand_variants(nicks: list[str], limit: int = 8) -> list[str]:
    out: list[str] = []
    for n in nicks:
        for v in generate_variants(n, limit):
            if v not in out:
                out.append(v)
    return out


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


def make_session(proxy: str | None = None) -> requests.Session:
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
    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})
    return session


# -------------------------------------------------------------- проверка ----

def _request(session, cfg: dict, url: str, raw_nick: str, encoded: str, timeout: float):
    headers = {k: fill(str(v), encoded) for k, v in (cfg.get("headers") or {}).items()} or None
    follow = cfg.get("follow_redirects", True)
    body = cfg.get("post_body")
    if body:
        content_type = " ".join(v for k, v in (headers or {}).items() if k.lower() == "content-type")
        # в JSON ник вставляем с экранированием, в остальных случаях — как в URL
        value = json.dumps(raw_nick)[1:-1] if "json" in content_type.lower() else encoded
        return session.post(url, data=fill(body, value).encode("utf-8"), headers=headers,
                            timeout=timeout, allow_redirects=follow)
    return session.get(url, headers=headers, timeout=timeout, allow_redirects=follow)


def _check(session, platform: str, cfg: dict, username: str,
           timeout: float, limiter: DomainLimiter) -> Result:
    clean = username
    if cfg.get("strip_chars"):
        clean = "".join(ch for ch in username if ch not in cfg["strip_chars"])
    encoded = quote(clean, safe="")
    profile_url = fill(cfg["url"], encoded)
    probe_url = fill(cfg.get("probe", cfg["url"]), encoded)

    # 1. Валидация ника под правила конкретного сайта
    regex = cfg.get("regex")
    if regex and not re.fullmatch(regex, username):
        return Result(platform, SKIPPED, profile_url, "ник не подходит под правила сайта")
    if not clean:
        return Result(platform, SKIPPED, profile_url, "ник пуст после очистки символов")

    # 2. Запрос
    limiter.wait(probe_url)
    try:
        r = _request(session, cfg, probe_url, clean, encoded, timeout)
    except requests.RequestException as e:
        log.debug("[%s] ошибка запроса: %s", platform, e)
        note = type(e).__name__
        if isinstance(e, (requests.exceptions.InvalidSchema, requests.exceptions.ProxyError)):
            note += f": {str(e)[:80]}"
        return Result(platform, ERROR, profile_url, note)

    log.debug("[%s] %s -> %s", platform, probe_url, r.status_code)

    # 3. Анализ ответа
    status = r.status_code
    found_codes = set(cfg.get("found_codes", [200]))
    missing_codes = set(cfg.get("missing_codes", [404])) - found_codes
    if status in missing_codes:
        return Result(platform, NOT_FOUND, profile_url)
    if status not in found_codes:
        note = f"HTTP {status}"
        if cfg.get("protection"):
            note += " (защита: " + ", ".join(cfg["protection"]) + ")"
        return Result(platform, UNKNOWN, profile_url, note)

    # Редирект в другое место часто означает, что профиля нет
    if cfg.get("redirect_means_missing"):
        if unquote(r.url).rstrip("/").lower() != unquote(probe_url).rstrip("/").lower():
            return Result(platform, NOT_FOUND, profile_url, "редирект на другую страницу")

    if any(cfg.get(k) for k in ("blocked_text", "missing_text", "found_text")):
        text = r.text
        if cfg.get("blocked_text") and cfg["blocked_text"] in text:
            return Result(platform, UNKNOWN, profile_url, "антибот-защита сайта")
        if cfg.get("missing_text") and cfg["missing_text"] in text:
            return Result(platform, NOT_FOUND, profile_url)
        if cfg.get("found_text") and cfg["found_text"] not in text:
            return Result(platform, NOT_FOUND, profile_url)

    return Result(platform, FOUND, profile_url)


def check_site(session, platform: str, cfg: dict, username: str,
               timeout: float, limiter: DomainLimiter) -> Result:
    res = _check(session, platform, cfg, username, timeout, limiter)
    res.username = username
    res.category = cfg.get("category", "")
    return res


def selftest_site(session, platform: str, cfg: dict, timeout: float,
                  limiter: DomainLimiter) -> tuple[bool | None, str]:
    """Проверяет правило на известном и заведомо несуществующем нике.

    Возвращает (True / False / None, пояснение); None — тестового ника нет.
    """
    if "exists" not in cfg:
        return None, "нет тестового ника (exists)"
    a = check_site(session, platform, cfg, cfg["exists"], timeout, limiter)
    b = check_site(session, platform, cfg, cfg.get("missing", DEFAULT_MISSING_NICK), timeout, limiter)
    ok = a.status == FOUND and b.status == NOT_FOUND
    details = (f"существующий → {a.status} {a.note}".rstrip()
               + f"; несуществующий → {b.status} {b.note}".rstrip())
    return ok, details


def run_checks(session, jobs: list[tuple[str, dict, str]], workers: int, timeout: float,
               limiter: DomainLimiter, progress: bool) -> list[Result]:
    def work(job):
        platform, cfg, nick = job
        return check_site(session, platform, cfg, nick, timeout, limiter)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        iterator = executor.map(work, jobs)  # порядок результатов = порядок jobs
        if progress and tqdm:
            iterator = tqdm(iterator, total=len(jobs), desc="Проверка", unit="сайт", file=sys.stderr)
        return list(iterator)


def run_selftest(session, sites: dict, workers: int, timeout: float,
                 limiter: DomainLimiter, progress: bool) -> int:
    items = list(sites.items())

    def work(item):
        name, cfg = item
        return name, selftest_site(session, name, cfg, timeout, limiter)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        iterator = executor.map(work, items)
        if progress and tqdm:
            iterator = tqdm(iterator, total=len(items), desc="Самопроверка", unit="сайт", file=sys.stderr)
        results = list(iterator)

    ok_n = fail_n = skip_n = 0
    print("\n--- Самопроверка правил ---")
    for name, (ok, details) in results:
        if ok is None:
            skip_n += 1
        elif ok:
            ok_n += 1
            if len(items) <= 30:
                print(f"[OK]   {name}")
        else:
            fail_n += 1
            print(f"[FAIL] {name}: {details}")
    print(f"\nOK: {ok_n} · FAIL: {fail_n} · без тестового ника: {skip_n}")
    return 1 if fail_n else 0


# ----------------------------------------------------------------- вывод ----

def print_report(nicks: list[str], results: list[Result]) -> None:
    for nick in nicks:
        mine = [r for r in results if r.username == nick]
        print(f"\n--- Поиск информации о @{nick} ---")
        for r in mine:
            if r.status == FOUND:
                print(f"[+] {r.platform}: {r.url}")
        problems = [r for r in mine if r.status in (UNKNOWN, ERROR)]
        if problems:
            print(f"\nНе удалось проверить: {len(problems)}")
            for r in problems[:20]:
                print(f"[?] {r.platform}: {r.note}")
            if len(problems) > 20:
                print(f"    … и ещё {len(problems) - 20}")
        print(f"\nНайдено: {sum(r.status == FOUND for r in mine)} из {len(mine)}")


# ------------------------------------------------------------------ main ----

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Поиск аккаунтов по никнейму")
    p.add_argument("usernames", nargs="*", help="один или несколько ников")
    p.add_argument("-w", "--workers", type=int, default=10, help="число потоков (по умолчанию 10)")
    p.add_argument("-t", "--timeout", type=float, default=8, help="таймаут запроса, сек (по умолчанию 8)")
    p.add_argument("-d", "--delay", type=float, default=0.3,
                   help="пауза между запросами к одному домену, сек (по умолчанию 0.3)")
    p.add_argument("-s", "--sites", default=str(DEFAULT_SITES_FILE), help="путь к sites.json")
    p.add_argument("-o", "--output", help="сохранить результат (.json, .csv или .html)")
    p.add_argument("--wmn", action="store_true", help="добавить правила из базы WhatsMyName")
    p.add_argument("--update-wmn", action="store_true", help="скачать/обновить базу WhatsMyName")
    p.add_argument("--variants", action="store_true", help="проверять и варианты ника (ivan_123 и т. п.)")
    p.add_argument("--category", action="append", help="только эта категория (можно несколько раз)")
    p.add_argument("--nsfw", action="store_true", help="включить категорию NSFW (по умолчанию выключена)")
    p.add_argument("--proxy", help="прокси: http://host:port или socks5://host:port")
    p.add_argument("--selftest", action="store_true", help="проверить правила на известных никах")
    p.add_argument("--no-progress", action="store_true", help="отключить прогресс-бар")
    p.add_argument("-v", "--verbose", action="store_true", help="подробный лог")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s: %(message)s")

    if args.update_wmn:
        import wmn
        try:
            count = wmn.update(WMN_CACHE_FILE, proxy=args.proxy)
        except Exception as e:
            print(f"Не удалось обновить базу WhatsMyName: {type(e).__name__}: {e}")
            return 1
        print(f"База WhatsMyName обновлена: {count} сайтов -> {WMN_CACHE_FILE}")
        args.wmn = True
        if not args.usernames and not args.selftest:
            return 0

    try:
        sites = load_all_sites(use_wmn=args.wmn, sites_file=Path(args.sites))
    except ConfigError as e:
        print(e)
        return 1
    if args.wmn and not WMN_CACHE_FILE.exists():
        print("База WhatsMyName не найдена. Сначала выполните: python username_search.py --update-wmn")
        return 1
    sites = filter_sites(sites, args.category, args.nsfw)
    if not sites:
        print("Нет сайтов для проверки (проверьте --category).")
        return 1

    limiter = DomainLimiter(args.delay)
    progress = not args.no_progress

    with make_session(args.proxy) as session:
        if args.selftest:
            return run_selftest(session, sites, args.workers, args.timeout, limiter, progress)

        nicks = parse_nicks(" ".join(args.usernames)) or parse_nicks(input("Введите никнейм(ы): "))
        if not nicks:
            print("Пустой никнейм.")
            return 1
        if args.variants:
            nicks = expand_variants(nicks)

        jobs = [(name, cfg, nick) for nick in nicks for name, cfg in sites.items()]
        results = run_checks(session, jobs, args.workers, args.timeout, limiter, progress)

    print_report(nicks, results)
    if args.output:
        import report
        report.export(args.output, results, ", ".join(nicks))
        print(f"\nРезультат сохранён в {args.output}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nПрервано.")
        sys.exit(130)
