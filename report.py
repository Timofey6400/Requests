"""Экспорт результатов поиска: JSON, CSV (для Excel) и HTML-отчёт."""
from __future__ import annotations

import csv
import html
import json
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from string import Template

FIELDS = ["username", "platform", "category", "status", "url", "note"]
FOUND = "found"
PROBLEMS = ("unknown", "error")


def _rows(results) -> list[dict]:
    return [asdict(r) if is_dataclass(r) else dict(r) for r in results]


def to_json(path, results, label: str = "") -> None:
    data = {
        "query": label,
        "generated": datetime.now().isoformat(timespec="seconds"),
        "results": _rows(results),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def to_csv(path, results, label: str = "") -> None:
    # utf-8-sig, чтобы Excel сразу правильно показал кириллицу
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore", delimiter=";")
        writer.writeheader()
        writer.writerows(_rows(results))


_HTML = Template("""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Отчёт: $title</title>
<style>
:root { color-scheme: light dark; --bg:#fff; --fg:#1f2328; --muted:#57606a;
        --line:#d0d7de; --panel:#f6f8fa; --link:#0969da; --ok:#1a7f37; --warn:#9a6700; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#0d1117; --fg:#e6edf3; --muted:#8b949e; --line:#30363d;
          --panel:#161b22; --link:#58a6ff; --ok:#3fb950; --warn:#d29922; } }
body { background:var(--bg); color:var(--fg); margin:0; padding:32px 20px;
       font:15px/1.5 -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width:860px; margin:0 auto; }
h1 { margin:0 0 4px; font-size:26px; }
h2 { margin:32px 0 10px; font-size:19px; }
.muted { color:var(--muted); }
table { width:100%; border-collapse:collapse; background:var(--panel);
        border:1px solid var(--line); border-radius:8px; overflow:hidden; }
th, td { text-align:left; padding:9px 12px; border-bottom:1px solid var(--line); }
th { color:var(--muted); font-weight:600; font-size:13px; }
tr:last-child td { border-bottom:none; }
a { color:var(--link); word-break:break-all; }
.ok { color:var(--ok); font-weight:600; }
.warn { color:var(--warn); }
ul { padding-left:20px; }
</style>
</head>
<body><main>
<h1>Отчёт: $title</h1>
<p class="muted">Сформирован $date · проверено записей: $checked · найдено: <span class="ok">$found</span></p>
$body
</main></body>
</html>
""")


def _e(value) -> str:
    return html.escape(str(value), quote=True)


def _link(url: str) -> str:
    if url.startswith(("http://", "https://")):
        return f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">{_e(url)}</a>'
    return _e(url)


def to_html(path, results, label: str = "") -> None:
    rows = _rows(results)
    nicks: list[str] = []
    for r in rows:
        nick = r.get("username") or ""
        if nick not in nicks:
            nicks.append(nick)

    parts: list[str] = []
    for nick in nicks:
        mine = [r for r in rows if (r.get("username") or "") == nick]
        found = sorted((r for r in mine if r["status"] == FOUND),
                       key=lambda r: ((r.get("category") or "").lower(), r["platform"].lower()))
        problems = [r for r in mine if r["status"] in PROBLEMS]

        parts.append(f"<h2>@{_e(nick)} — найдено: {len(found)}</h2>")
        if found:
            parts.append("<table><tr><th>Сайт</th><th>Категория</th><th>Ссылка</th></tr>")
            for r in found:
                parts.append(
                    f"<tr><td>{_e(r['platform'])}</td><td class='muted'>{_e(r.get('category', ''))}</td>"
                    f"<td>{_link(r['url'])}</td></tr>"
                )
            parts.append("</table>")
        else:
            parts.append("<p class='muted'>Ничего не найдено.</p>")

        if problems:
            parts.append(f"<p class='warn'>Не удалось проверить: {len(problems)}</p><ul>")
            for r in problems:
                parts.append(f"<li>{_e(r['platform'])} <span class='muted'>— {_e(r.get('note', ''))}</span></li>")
            parts.append("</ul>")

    page = _HTML.substitute(
        title=_e(label or "поиск по никнейму"),
        date=datetime.now().strftime("%d.%m.%Y %H:%M"),
        checked=len(rows),
        found=sum(1 for r in rows if r["status"] == FOUND),
        body="\n".join(parts),
    )
    Path(path).write_text(page, encoding="utf-8")


def export(path, results, label: str = "") -> None:
    """Формат выбирается по расширению: .csv, .html/.htm, иначе JSON."""
    ext = Path(path).suffix.lower()
    if ext == ".csv":
        to_csv(path, results, label)
    elif ext in (".html", ".htm"):
        to_html(path, results, label)
    else:
        to_json(path, results, label)
