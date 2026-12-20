"""Тесты движка без реальной сети. Запуск:  pip install pytest  &&  pytest -q"""
import csv
import json

import pytest
import requests

import report
import username_search as core
import wmn


class FakeResponse:
    def __init__(self, status_code=200, text="", url=""):
        self.status_code = status_code
        self.text = text
        self.url = url


class FakeSession:
    """Подставная сессия: responder(method, url, kwargs) -> FakeResponse или исключение."""

    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def _call(self, method, url, **kw):
        self.calls.append((method, url, kw))
        res = self.responder(method, url, kw)
        if isinstance(res, Exception):
            raise res
        return res

    def get(self, url, **kw):
        return self._call("GET", url, **kw)

    def post(self, url, data=None, **kw):
        return self._call("POST", url, data=data, **kw)


LIMITER = core.DomainLimiter(0)


def run(cfg, response, nick="ivan"):
    session = FakeSession(lambda m, u, kw: response)
    cfg = {"url": "https://site.test/{}", **cfg}
    return core.check_site(session, "Site", cfg, nick, 5, LIMITER), session


# ------------------------------------------------------------- check_site ----

def test_found_on_200():
    res, _ = run({}, FakeResponse(200))
    assert res.status == core.FOUND
    assert res.url == "https://site.test/ivan"
    assert res.username == "ivan"


def test_not_found_on_404():
    assert run({}, FakeResponse(404))[0].status == core.NOT_FOUND


def test_unknown_on_403_mentions_protection():
    res, _ = run({"protection": ["cloudflare"]}, FakeResponse(403))
    assert res.status == core.UNKNOWN
    assert "403" in res.note and "cloudflare" in res.note


def test_missing_text_means_not_found():
    cfg = {"missing_text": "no such user"}
    assert run(cfg, FakeResponse(200, "<p>no such user</p>"))[0].status == core.NOT_FOUND
    assert run(cfg, FakeResponse(200, "<p>profile</p>"))[0].status == core.FOUND


def test_found_text_is_required():
    cfg = {"found_text": "Profile of"}
    assert run(cfg, FakeResponse(200, "Profile of ivan"))[0].status == core.FOUND
    assert run(cfg, FakeResponse(200, "Client Challenge"))[0].status == core.NOT_FOUND


def test_blocked_text_is_unknown_not_missing():
    cfg = {"blocked_text": "Client Challenge", "missing_text": "nothing"}
    assert run(cfg, FakeResponse(200, "Client Challenge"))[0].status == core.UNKNOWN


def test_wmn_style_same_codes_decided_by_text():
    # e_code == m_code == 200: «нет аккаунта» определяется только по тексту
    cfg = {"found_codes": [200], "missing_codes": [], "missing_text": "Not Found"}
    assert run(cfg, FakeResponse(200, "Not Found"))[0].status == core.NOT_FOUND
    assert run(cfg, FakeResponse(200, "hello"))[0].status == core.FOUND
    assert run(cfg, FakeResponse(404))[0].status == core.UNKNOWN  # код не из списка


def test_custom_missing_code_302():
    cfg = {"found_codes": [200], "missing_codes": [302], "follow_redirects": False}
    res, session = run(cfg, FakeResponse(302))
    assert res.status == core.NOT_FOUND
    assert session.calls[0][2]["allow_redirects"] is False


def test_regex_skips_invalid_nick_without_request():
    res, session = run({"regex": r"^[a-z]{3,5}$"}, FakeResponse(200), nick="ab")
    assert res.status == core.SKIPPED
    assert session.calls == []


def test_redirect_means_missing():
    cfg = {"redirect_means_missing": True}
    assert run(cfg, FakeResponse(200, url="https://site.test/login"))[0].status == core.NOT_FOUND
    assert run(cfg, FakeResponse(200, url="https://site.test/ivan"))[0].status == core.FOUND


def test_network_error_is_error_status():
    session = FakeSession(lambda m, u, kw: requests.ConnectionError("boom"))
    res = core.check_site(session, "Site", {"url": "https://s.test/{}"}, "x", 5, LIMITER)
    assert res.status == core.ERROR
    assert res.note == "ConnectionError"


def test_post_json_body_is_escaped_and_headers_filled():
    cfg = {
        "url": "https://site.test/u/{}",
        "probe": "https://api.test/graphql",
        "post_body": '{"name":"{}"}',
        "headers": {"Content-Type": "application/json", "Referer": "https://site.test/{}"},
    }
    session = FakeSession(lambda m, u, kw: FakeResponse(200))
    core.check_site(session, "Api", cfg, 'a"b', 5, LIMITER)
    method, url, kw = session.calls[0]
    assert method == "POST" and url == "https://api.test/graphql"
    assert json.loads(kw["data"]) == {"name": 'a"b'}  # тело остаётся валидным JSON
    assert kw["headers"]["Referer"] == "https://site.test/a%22b"


def test_strip_chars_removed_from_nick():
    res, session = run({"strip_chars": "."}, FakeResponse(200), nick="i.v.a.n")
    assert session.calls[0][1] == "https://site.test/ivan"
    assert res.username == "i.v.a.n"


# --------------------------------------------------------------- selftest ----

def test_selftest_ok_fail_and_skip():
    def responder(method, url, kw):
        return FakeResponse(200 if url.endswith("/real") else 404)

    session = FakeSession(responder)
    cfg = {"url": "https://site.test/{}", "exists": "real"}
    assert core.selftest_site(session, "S", cfg, 5, LIMITER)[0] is True

    always_200 = FakeSession(lambda m, u, kw: FakeResponse(200))
    assert core.selftest_site(always_200, "S", cfg, 5, LIMITER)[0] is False

    ok, text = core.selftest_site(session, "S", {"url": "https://s/{}"}, 5, LIMITER)
    assert ok is None and "exists" in text


# ------------------------------------------------------------------- ники ----

def test_parse_nicks():
    assert core.parse_nicks("ivan123, @petrov  ivan123;test") == ["ivan123", "petrov", "test"]
    assert core.parse_nicks("") == []


def test_generate_variants():
    assert core.generate_variants("ivan123")[:4] == ["ivan123", "ivan_123", "ivan.123", "ivan-123"]
    v = core.generate_variants("ivan_petrov")
    assert "ivan.petrov" in v and "ivanpetrov" in v and v[0] == "ivan_petrov"
    assert core.generate_variants("plain") == ["plain"]
    assert len(core.generate_variants("a1", limit=2)) == 2


# ----------------------------------------------------------- загрузка сайтов ----

def test_filter_sites_nsfw_and_categories():
    sites = {"A": {"category": "coding"}, "B": {"category": "xx NSFW xx"}, "C": {"category": "social"}}
    assert set(core.filter_sites(sites)) == {"A", "C"}
    assert set(core.filter_sites(sites, include_nsfw=True)) == {"A", "B", "C"}
    assert set(core.filter_sites(sites, categories=["SOCIAL"])) == {"C"}


def test_load_all_sites_manual_wins_over_wmn(tmp_path):
    manual = tmp_path / "sites.json"
    manual.write_text(json.dumps({"GitHub": {"url": "https://github.com/{}"}}), encoding="utf-8")
    wmn_file = tmp_path / "wmn_sites.json"
    wmn_file.write_text(json.dumps({
        "github": {"url": "https://other/{}", "category": "coding"},
        "Other": {"url": "https://other/{}", "category": "social"},
    }), encoding="utf-8")

    sites = core.load_all_sites(True, manual, wmn_file)
    assert set(sites) == {"GitHub", "Other"}
    assert sites["GitHub"]["category"] == core.MANUAL_CATEGORY
    assert sites["Other"]["source"] == "wmn"
    assert set(core.load_all_sites(False, manual, wmn_file)) == {"GitHub"}


def test_load_sites_rejects_bad_template(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"X": {"url": "https://x.test/"}}), encoding="utf-8")
    with pytest.raises(core.ConfigError):
        core.load_sites(bad)


# -------------------------------------------------------------------- WMN ----

WMN_SAMPLE = {"sites": [
    {"name": "Plain", "uri_check": "https://p.test/{account}", "e_code": 200, "e_string": "profile",
     "m_code": 404, "m_string": "gone", "known": ["bob"], "cat": "social"},
    {"name": "SameCodes", "uri_check": "https://s.test/{account}", "e_code": 200, "e_string": "",
     "m_code": 200, "m_string": "Not Found", "known": [], "cat": "xx NSFW xx"},
    {"name": "Api", "uri_check": "https://api.test/graphql", "uri_pretty": "https://api.test/u/{account}",
     "post_body": '{"q":"{account}"}', "headers": {"Content-Type": "application/json"},
     "e_code": 200, "e_string": "id", "m_code": 404, "m_string": "", "known": ["x"], "cat": "coding",
     "protection": ["cloudflare"], "strip_bad_char": "."},
    {"name": "Broken", "uri_check": "https://b.test/nothing", "e_code": 200, "m_code": 404, "cat": "misc"},
    {"name": "Dead", "valid": False, "uri_check": "https://d.test/{account}", "e_code": 200, "m_code": 404},
]}


def test_wmn_convert():
    sites = wmn.convert(WMN_SAMPLE)
    assert set(sites) == {"Plain", "SameCodes", "Api"}  # Broken и Dead отброшены

    plain = sites["Plain"]
    assert plain["url"] == "https://p.test/{}" and "probe" not in plain
    assert plain["found_codes"] == [200] and plain["missing_codes"] == [404]
    assert plain["found_text"] == "profile" and plain["missing_text"] == "gone"
    assert plain["exists"] == "bob" and plain["follow_redirects"] is False

    same = sites["SameCodes"]
    assert same["missing_codes"] == [] and "found_text" not in same and "exists" not in same

    api = sites["Api"]
    assert api["url"] == "https://api.test/u/{}" and api["probe"] == "https://api.test/graphql"
    assert api["post_body"] == '{"q":"{}"}' and api["strip_chars"] == "." and api["protection"] == ["cloudflare"]


def test_converted_rules_work_with_engine():
    cfg = wmn.convert(WMN_SAMPLE)["SameCodes"]
    session = FakeSession(lambda m, u, kw: FakeResponse(200, "Not Found"))
    assert core.check_site(session, "S", cfg, "zzz", 5, LIMITER).status == core.NOT_FOUND


# ----------------------------------------------------------------- отчёты ----

RESULTS = [
    core.Result("GitHub", core.FOUND, "https://github.com/ivan", "", "ivan", "coding"),
    core.Result("Evil<script>", core.FOUND, "https://e.test/<b>", "", "ivan", "x"),
    core.Result("Steam", core.UNKNOWN, "https://steam.test/ivan", "HTTP 429", "ivan", "gaming"),
    core.Result("Lichess", core.NOT_FOUND, "https://lichess.org/@/ivan", "", "ivan", "gaming"),
]


def test_report_csv_and_json(tmp_path):
    p = tmp_path / "r.csv"
    report.export(p, RESULTS, "ivan")
    with open(p, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    assert len(rows) == 4 and rows[0]["platform"] == "GitHub"

    p = tmp_path / "r.json"
    report.export(p, RESULTS, "ivan")
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["query"] == "ivan" and len(data["results"]) == 4


def test_report_html_escapes_and_lists_problems(tmp_path):
    p = tmp_path / "r.html"
    report.export(p, RESULTS, "iv<an>")
    page = p.read_text(encoding="utf-8")
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "iv&lt;an&gt;" in page
    assert "Steam" in page and "HTTP 429" in page
    assert "Lichess" not in page  # «не найдено» в отчёт не попадает
