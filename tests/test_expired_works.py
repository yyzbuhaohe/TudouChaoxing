# -*- coding: utf-8 -*-
"""过期作业名单：别再每轮白做一遍。

实测代价：复变函数有一个 25 题的测验，截止了，但程序每轮都完整答一遍
（25 道题 × 3 票 = 75 次大模型调用）然后在提交那一步被拒「此作业已过期」。
两天里白烧了两轮。记下来跳过就行。
"""
import json

import pytest

import api.base as base_mod
import api.config as config_mod


@pytest.fixture
def expired_path(tmp_path, monkeypatch):
    path = tmp_path / "expired_works.json"
    monkeypatch.setattr(config_mod.GlobalConst, "EXPIRED_PATH", str(path))
    return path


def test_mark_and_load_roundtrip(expired_path):
    base_mod._mark_expired("work-abc", "此作业已过期！")
    assert "work-abc" in base_mod._load_expired()
    data = json.loads(expired_path.read_text(encoding="utf-8"))
    assert "过期" in data["work-abc"]["reason"]


def test_load_expired_handles_missing_and_broken_file(expired_path):
    assert base_mod._load_expired() == set()
    expired_path.write_text("不是 json", encoding="utf-8")
    assert base_mod._load_expired() == set()


def test_mark_expired_ignores_empty_jobid(expired_path):
    base_mod._mark_expired("", "x")
    assert not expired_path.exists()


class _StubTiku:
    DISABLE = False
    COVER_RATE = 0.8


def test_study_work_skips_expired_job(expired_path, monkeypatch):
    base_mod._mark_expired("work-dead", "此作业已过期！")
    calls = []

    cx = base_mod.Chaoxing(account=base_mod.Account("u", "p"), tiku=_StubTiku())
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: calls.append(1))
    result = cx.study_work({"title": "课"}, {"jobid": "work-dead"}, {})
    assert result == base_mod.Chaoxing.StudyResult.SUCCESS
    assert calls == []          # 一个请求都没发
