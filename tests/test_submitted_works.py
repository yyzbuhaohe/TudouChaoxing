# -*- coding: utf-8 -*-
"""已提交作业名单：不许每轮把同一份卷重答一遍。"""
import time

import pytest

from api import base as base_mod
from api import config as config_mod


@pytest.fixture()
def submitted_file(tmp_path, monkeypatch):
    path = tmp_path / "submitted_works.json"
    monkeypatch.setattr(config_mod.GlobalConst, "SUBMITTED_PATH", str(path))
    return path


def test_mark_then_load(submitted_file):
    base_mod._mark_submitted("work-abc")
    assert "work-abc" in base_mod._load_submitted()
    assert submitted_file.is_file()


def test_corrupt_file_is_empty(submitted_file):
    submitted_file.write_text("{not json", encoding="utf-8")
    assert base_mod._load_submitted() == {}


def test_tolerates_plain_number_format(submitted_file):
    submitted_file.write_text('{"work-x": 1796998000.0}', encoding="utf-8")
    assert base_mod._load_submitted()["work-x"] == 1796998000.0


def test_ttl_is_30_days():
    assert base_mod._SUBMITTED_TTL == 30 * 24 * 3600
    assert time.time() > 0
