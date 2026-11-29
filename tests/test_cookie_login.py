# -*- coding: utf-8 -*-
"""cookie 复用登录（治本方案）的回归测试。

覆盖三层：
    1. api/cookies.py  —— 格式兼容（JSON / 老 pickle / 三种文本写法）
    2. api/base.py     —— 探测判定 + ensure_login 的四种分支
    3. make_config.py  —— 云端从 Secret CHX_COOKIES 落盘 cookies.txt

全部离线，一个真实请求都不发。
"""
import base64
import importlib.util
import json
import pickle
from pathlib import Path

import pytest

import api.base as base_mod
import api.cookies as cookies
import api.config as config_mod


# ---------------------------------------------------------------- 夹具


@pytest.fixture
def cookie_path(tmp_path, monkeypatch):
    """把 cookies.txt 指到临时目录，避免读写仓库里真实的登录态。"""
    path = tmp_path / "cookies.txt"
    monkeypatch.setattr(config_mod.GlobalConst, "COOKIES_PATH", str(path))
    return path


SAMPLE = {"_uid": "404579532", "_d": "1794741415835", "fid": "2237", "uf": "abc123"}


# ---------------------------------------------------------------- 1. 存取


def test_save_and_load_roundtrip(cookie_path):
    assert cookies.save_cookie_dict(SAMPLE) is True
    assert cookie_path.exists()
    assert cookies.use_cookies() == SAMPLE
    assert cookies.has_cookie() is True


def test_use_cookies_returns_empty_dict_when_missing(cookie_path):
    """以前返回 None，init_session 里 cookies.update(None) 会炸 —— 必须是空字典。"""
    got = cookies.use_cookies()
    assert got == {}
    assert isinstance(got, dict)
    assert cookies.has_cookie() is False


def test_legacy_pickle_is_still_readable(cookie_path):
    """老版本存的是 pickle，升级后第一次启动不能把登录态读丢。"""
    import requests

    jar = requests.cookies.RequestsCookieJar()
    for k, v in SAMPLE.items():
        jar.set(k, v)
    with open(cookie_path, "wb") as fp:
        pickle.dump(jar, fp)

    assert cookies.use_cookies() == SAMPLE
    # 读到老格式会顺手升级成 JSON，下次就不用再 unpickle
    assert cookie_path.read_text(encoding="utf-8").lstrip().startswith("{")


def test_has_cookie_needs_a_real_field(cookie_path):
    cookies.save_cookie_dict({"JSESSIONID": "x"})
    assert cookies.has_cookie() is False
    cookies.save_cookie_dict({"uf": "abc"})
    assert cookies.has_cookie() is True


def test_missing_file_is_not_an_error(cookie_path):
    assert cookies.cookie_summary()["count"] == 0
    assert cookies.export_blob() == ""
    assert cookies.delete_cookies() is True


# ---------------------------------------------------------------- 2. 文本解析


def test_parse_json_text():
    assert cookies.parse_cookie_text(json.dumps(SAMPLE)) == SAMPLE


def test_parse_netscape_text():
    text = (
        "# Netscape HTTP Cookie File\n"
        ".chaoxing.com\tTRUE\t/\tFALSE\t1794741415\t_uid\t404579532\n"
        ".chaoxing.com\tTRUE\t/\tFALSE\t1794741415\t_d\t1794741415835\n"
    )
    assert cookies.parse_cookie_text(text) == {"_uid": "404579532", "_d": "1794741415835"}


def test_parse_header_text():
    assert cookies.parse_cookie_text("_uid=404579532; _d=1794741415835") == {
        "_uid": "404579532",
        "_d": "1794741415835",
    }


def test_parse_multiline_kv_text():
    assert cookies.parse_cookie_text("_uid=1\nfid=2237\n") == {"_uid": "1", "fid": "2237"}


def test_parse_base64_roundtrip():
    blob = cookies.blob_from_dict(SAMPLE)
    assert cookies.parse_cookie_text(blob) == SAMPLE


def test_parse_base64_with_wrapped_lines():
    """Secret 里粘贴时很容易带上换行，解码前要能去掉。"""
    blob = cookies.blob_from_dict(SAMPLE)
    wrapped = "\n".join(blob[i:i + 40] for i in range(0, len(blob), 40))
    assert cookies.parse_cookie_text(wrapped) == SAMPLE


def test_parse_garbage_returns_empty():
    assert cookies.parse_cookie_text("这不是 cookie") == {}
    assert cookies.parse_cookie_text("") == {}


def test_write_cookie_text_writes_file(cookie_path):
    cookies.write_cookie_text("_uid=1; _d=2")
    assert cookies.use_cookies() == {"_uid": "1", "_d": "2"}


def test_mask_value_hides_middle():
    masked = cookies.mask_value("abcdefghijklmn")
    assert masked.startswith("abcd") and masked.endswith("klmn")
    assert set(masked[4:-4]) == {"*"}


# ---------------------------------------------------------------- 3. 探测与登录决策


class _FakeResp:
    def __init__(self, status_code=200, url="https://mooc2-ans.chaoxing.com/x", text=""):
        self.status_code = status_code
        self.url = url
        self.text = text


class _FakeSession:
    def __init__(self, resp, jar=None):
        self.cookies = {"_uid": "1"} if jar is None else jar
        self._resp = resp

    def get(self, *args, **kwargs):
        if isinstance(self._resp, Exception):
            raise self._resp
        return self._resp


def _probe(monkeypatch, resp, jar=None):
    monkeypatch.setattr(base_mod, "has_cookie", lambda: True)
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _FakeSession(resp, jar))
    return base_mod.Chaoxing().check_cookie()


def test_check_cookie_alive(monkeypatch):
    resp = _FakeResp(url="https://mooc2-ans.chaoxing.com/mooc2-ans/visit/interaction",
                     text="<title>我的课程</title>")
    assert _probe(monkeypatch, resp) == base_mod.Chaoxing.COOKIE_ALIVE


def test_check_cookie_dead_on_passport_redirect(monkeypatch):
    resp = _FakeResp(url="https://passport2.chaoxing.com/login?refer=x", text="用户登录")
    assert _probe(monkeypatch, resp) == base_mod.Chaoxing.COOKIE_DEAD


def test_check_cookie_blocked_on_202(monkeypatch):
    """被风控拦不能当成 cookie 失效，否则会多打一次异地登录。"""
    resp = _FakeResp(status_code=202, url="https://passport2.chaoxing.com/antispiderShowVerify.ac")
    assert _probe(monkeypatch, resp) == base_mod.Chaoxing.COOKIE_BLOCKED


def test_check_cookie_unknown_on_network_error(monkeypatch):
    assert _probe(monkeypatch, ConnectionError("boom")) == base_mod.Chaoxing.COOKIE_UNKNOWN


def test_check_cookie_none_without_cookie(monkeypatch):
    monkeypatch.setattr(base_mod, "has_cookie", lambda: False)
    assert base_mod.Chaoxing().check_cookie() == base_mod.Chaoxing.COOKIE_NONE


def _stub_login(monkeypatch, state):
    calls = []

    def fake_login(self):
        calls.append(1)
        return state

    monkeypatch.setattr(base_mod.Chaoxing, "login", fake_login)
    return calls


@pytest.mark.parametrize("cookie_state,expect_login", [
    ("alive", False),
    ("unknown", False),
    ("blocked", False),   # 被拦时再登录只会更糟；交给风控退避
    ("dead", True),
    ("none", True),
])
def test_ensure_login_decisions(monkeypatch, cookie_state, expect_login):
    monkeypatch.setattr(base_mod.Chaoxing, "check_cookie", lambda self: cookie_state)
    calls = _stub_login(monkeypatch, {"status": True, "msg": "ok"})
    cx = base_mod.Chaoxing()
    state = cx.ensure_login()
    assert state["status"] is True
    assert bool(calls) is expect_login
    assert cx.login_mode == ("password" if expect_login else "cookie")


def test_ensure_login_returns_password_failure(monkeypatch):
    monkeypatch.setattr(base_mod.Chaoxing, "check_cookie", lambda self: "none")
    _stub_login(monkeypatch, {"status": False, "msg": "账号或密码不对"})
    state = base_mod.Chaoxing().ensure_login()
    assert state == {"status": False, "msg": "账号或密码不对"}


def test_refresh_session_does_not_relogin_with_valid_cookie(monkeypatch):
    monkeypatch.setattr(base_mod.Chaoxing, "check_cookie", lambda self: "alive")
    calls = _stub_login(monkeypatch, {"status": True, "msg": "ok"})
    assert base_mod.Chaoxing().refresh_session() is True
    assert calls == []


def test_login_survives_html_response(monkeypatch):
    """被风控时登录接口回的是验证码 HTML，以前 resp.json() 直接抛栈。"""

    class _Resp:
        status_code = 202
        url = "https://passport2.chaoxing.com/antispiderShowVerify.ac"
        text = "<html>请拖动滑块</html>"

        def json(self):
            raise ValueError("Expecting value")

    class _Sess:
        def post(self, *a, **k):
            return _Resp()

    monkeypatch.setattr("requests.session", lambda: _Sess())
    state = base_mod.Chaoxing(account=base_mod.Account("u", "p")).login()
    assert state["status"] is False
    assert "风控" in state["msg"]


# ---------------------------------------------------------------- 4. 云端落盘


def _load_make_config(repo_root):
    path = Path(repo_root) / ".github" / "workflows" / "make_config.py"
    spec = importlib.util.spec_from_file_location("make_config_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def make_config(repo_root):
    return _load_make_config(repo_root)


def test_make_config_writes_cookies_from_secret(make_config, cookie_path, monkeypatch, tmp_path):
    blob = base64.b64encode(json.dumps(SAMPLE).encode()).decode()
    monkeypatch.setenv("CHX_USER", "18500000000")
    monkeypatch.setenv("CHX_PASS", "pw")
    monkeypatch.setenv("CHX_COOKIES", blob)
    for name in ("INPUT_COURSE_LIST", "CHX_COURSE", "CHX_LLM_KEY"):
        monkeypatch.delenv(name, raising=False)

    jar = make_config.install_cookies(blob)
    assert jar == SAMPLE
    assert cookie_path.exists()
    assert json.loads(cookie_path.read_text(encoding="utf-8")) == SAMPLE


def test_make_config_survives_broken_cookie_blob(make_config, cookie_path, monkeypatch):
    monkeypatch.setenv("CHX_USER", "18500000000")
    monkeypatch.setenv("CHX_PASS", "pw")
    # 解析不出来只警告，不能整个 Run 挂掉
    assert make_config.install_cookies("这不是 base64 也不是 json") == {}
    assert not cookie_path.exists()


def test_make_config_summary_reports_login_mode(make_config, cookie_path, monkeypatch):
    monkeypatch.setenv("CHX_USER", "18500000000")
    monkeypatch.setenv("CHX_PASS", "pw")
    monkeypatch.setenv("CHX_COOKIES", cookies.blob_from_dict(SAMPLE))
    for name in ("INPUT_COURSE_LIST", "CHX_COURSE", "CHX_LLM_KEY"):
        monkeypatch.delenv(name, raising=False)

    text, summary = make_config.build_config()
    assert "复用 cookie" in summary["登录方式"]
    assert "username = 18500000000" in text


def test_make_config_without_cookie_says_password_login(make_config, cookie_path, monkeypatch):
    monkeypatch.setenv("CHX_USER", "18500000000")
    monkeypatch.setenv("CHX_PASS", "pw")
    monkeypatch.delenv("CHX_COOKIES", raising=False)
    for name in ("INPUT_COURSE_LIST", "CHX_COURSE", "CHX_LLM_KEY"):
        monkeypatch.delenv(name, raising=False)
    _, summary = make_config.build_config()
    assert "密码登录" in summary["登录方式"]
