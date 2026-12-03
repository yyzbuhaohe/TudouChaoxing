# -*- coding: utf-8 -*-
"""题库缓存：先校验、再落盘；命中缓存也要校验。

外围审计（audit-periphery P-3）实测：
    第一次 query -> None（check_answer 正确拒了），但 cache.json 里已经写进了错答案；
    第二次同一个题干直接命中缓存返回，校验压根没跑 —— 错答案被永久固化。
"""
import json

import pytest

import api.answer as answer_mod


class _Tiku(answer_mod.Tiku):
    """最小可用的 provider：_query 返回固定答案，方便验证缓存与校验的先后。"""

    name = "stub"

    def __init__(self, cached_answer):
        self._conf = {}
        self.DISABLE = False
        self.SUBMIT = True
        self.COVER_RATE = 0.8
        self.true_list = ["正确", "对"]
        self.false_list = ["错误", "错"]
        self.calls = 0
        self._answer = cached_answer

    def _query(self, q_info):
        self.calls += 1
        return self._answer


@pytest.fixture
def cache_file(tmp_path, monkeypatch):
    """把 CacheDAO 的默认路径指到临时目录。

    注意不能只改 CacheDAO.DEFAULT_CACHE_FILE —— 它已经作为默认参数绑定在
    __init__ 的定义上了，改类属性没用（第一版就是这么写错的）。
    """
    path = tmp_path / "cache.json"

    class _DAO(answer_mod.CacheDAO):
        def __init__(self, file=None):
            super().__init__(file or str(path))

    monkeypatch.setattr(answer_mod, "CacheDAO", _DAO)
    return path


def test_wrong_answer_is_not_cached(cache_file):
    """单选返回「正确」这种题型不符的答案：不能落盘。"""
    tiku = _Tiku("正确")
    q = {"title": "以下哪个是协议（单选题）", "type": "single", "options": "A TCP\nB 苹果"}
    assert tiku.query(dict(q)) is None
    data = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    assert data.get(q["title"]) is None, data


def test_good_answer_is_cached(cache_file):
    tiku = _Tiku("A")
    q = {"title": "以下哪个是协议（单选题）", "type": "single", "options": "A TCP\nB 苹果"}
    assert tiku.query(dict(q)) == "A"
    data = json.loads(cache_file.read_text(encoding="utf-8"))
    assert data.get(q["title"]) == "A"


def test_bad_cached_answer_is_dropped_on_hit(cache_file):
    """历史脏缓存（旧 bug 写进去的）：命中时要校验，不合法就删掉并重新查。"""
    q = {"title": "以下哪个是协议（单选题）", "type": "single", "options": "A TCP\nB 苹果"}
    cache_file.write_text(json.dumps({q["title"]: "正确"}, ensure_ascii=False), encoding="utf-8")
    tiku = _Tiku("A")
    assert tiku.query(dict(q)) == "A"
    assert tiku.calls == 1                      # 走了真实查询，没直接信缓存
    data = json.loads(cache_file.read_text(encoding="utf-8"))
    assert data.get(q["title"]) == "A"          # 脏数据被好数据替换
