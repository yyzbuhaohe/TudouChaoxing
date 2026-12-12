# -*- coding: utf-8 -*-
"""交过就不许重做的作业要记名单，别每轮拿已批阅页空转三次。"""
import inspect

import pytest

from api import base as base_mod
from api import config as config_mod


@pytest.fixture()
def no_retake_file(tmp_path, monkeypatch):
    path = tmp_path / "no_retake_works.json"
    monkeypatch.setattr(config_mod.GlobalConst, "NO_RETAKE_PATH", str(path))
    return path


def test_mark_and_load(no_retake_file):
    base_mod._mark_no_retake("work-x", "已批阅页")
    assert "work-x" in base_mod._load_no_retake()


def test_corrupt_is_empty(no_retake_file):
    no_retake_file.write_text("nope", encoding="utf-8")
    assert base_mod._load_no_retake() == set()


def test_study_work_checks_no_retake():
    src = inspect.getsource(base_mod.Chaoxing.study_work)
    assert "_load_no_retake()" in src


def test_permission_error_is_not_retried():
    """PermissionError 是终局，必须返回 SUCCESS，不能进 retry_pending。"""
    src = inspect.getsource(base_mod.Chaoxing.study_work)
    block = src[src.index("except PermissionError as e:"):]
    assert "StudyResult.SUCCESS" in block.split("except Exception")[0]


def test_empty_question_page_marks_no_retake():
    src = inspect.getsource(base_mod.Chaoxing.study_work)
    assert "_mark_no_retake" in src
    assert "已批阅" in src
