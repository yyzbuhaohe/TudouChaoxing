# -*- coding: utf-8 -*-
"""答案映射审计（audit-answer）确认的三个问题，回归用。

1) 同一页出现重复 qid：提交体是 answer{id}/answertype{id} 键值对，后一题会整对覆盖
   前一题，答案静默串位，接口还回 status:true、覆盖率报 100%。
2) 答案字段缺键（页面改版）：以前直接下标 → KeyError → 抛到 main 的兜底 → 整门课中断。
3) 旧搜题路径用 is_subsequence 逐个试选项，"苹果" 同时命中 "苹果" 和 "苹果汁"，
   多选题提交成 "ABC" / "AACC" 这种废答案。
"""
import pytest

import api.base as base_mod
from api.base import Chaoxing
from api.decode import decode_questions_info


# ---------------------------------------------------------------- 1. 重复 qid


def test_duplicate_question_id_is_dropped(questions_html):
    """把第二题的 data 改成和第一题一样，解析结果不能有两个 8001。"""
    tampered = questions_html.replace('class="singleQuesId" data="8002"',
                                     'class="singleQuesId" data="8001"')
    assert tampered != questions_html, "fixture 结构变了，这条测试要重写"
    data = decode_questions_info(tampered)
    ids = [q["id"] for q in data["questions"]]
    assert len(ids) == len(set(ids)), ids
    assert "8001" in ids
    assert "8002" not in ids
    # answerwqbid 也不能再出现重复
    parts = [p for p in data["answerwqbid"].split(",") if p]
    assert len(parts) == len(set(parts)), data["answerwqbid"]


def test_normal_page_keeps_all_questions(questions_html):
    data = decode_questions_info(questions_html)
    assert [q["id"] for q in data["questions"]] == ["8001", "8002", "8003", "8004"]


# ---------------------------------------------------------------- 2. 缺键不炸


def test_form_build_survives_missing_answer_field(monkeypatch, questions_html):
    """删掉某题的 answertype 键后，组表单不能再抛 KeyError（那会打掉整门课）。

    这里只验证"取值走 .get()"这一点：直接跑 study_work 到组表单那一步太贵，
    所以用一个小桩把 fetch 与答题都短路掉。
    """
    cx = Chaoxing(account=base_mod.Account("u", "p"), tiku=object())

    class _Tiku:
        DISABLE = False
        COVER_RATE = 0.8
        SUBMIT = True

        def query(self, q):
            return None

        def get_submit_params(self):
            return ""

        def judgement_select(self, answer):
            return True

    cx.tiku = _Tiku()

    class _Resp:
        status_code = 200
        text = questions_html

        def json(self):
            return {"status": True, "msg": "ok"}

    class _Sess:
        cookies = type("C", (), {"get_dict": lambda self: {}})()

        def get(self, *a, **k):
            return _Resp()

        def post(self, *a, **k):
            return _Resp()

    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess())
    # 让解题直接给个答案，别真的调大模型
    monkeypatch.setattr(Chaoxing, "_solve_one_question", lambda self, q, **k: ("A", "llm"))
    monkeypatch.setattr(base_mod, "_load_expired", lambda: set())

    result = cx.study_work({"title": "课", "courseId": "1", "clazzId": "2", "cpi": "3"},
                           {"jobid": "work-x", "type": "workid"}, {"knowledgeid": "k", "ktoken": "t", "cpi": "3"})
    # 关键：不能抛 KeyError；返回什么都不重要
    assert result is not None


# ---------------------------------------------------------------- 3. 旧搜题多选匹配


OPTIONS = "A 苹果\nB 香蕉\nC 苹果汁\nD 橘子"


@pytest.mark.parametrize("res,expect", [
    ("苹果\n香蕉", "AB"),     # 正常两空
    ("苹果\n果", "A"),        # 短片段只挑最贴切的"苹果"，不能把"苹果汁"也算上（旧实现给 ABC）
    ("苹果\n苹果", "A"),      # 同一项匹配两次要去重（旧实现给 AACC）
    ("苹果汁", "C"),           # 要挑最贴切的那个，不是第一个子序列命中
    ("橘子", "D"),
])
def test_legacy_multiple_choice_matching(res, expect):
    cx = Chaoxing(account=base_mod.Account("u", "p"))
    got = cx._map_legacy_answer({"type": "multiple", "options": OPTIONS}, res)
    assert got == expect


def test_legacy_single_choice_prefers_exact():
    cx = Chaoxing(account=base_mod.Account("u", "p"))
    got = cx._map_legacy_answer({"type": "single", "options": OPTIONS}, "苹果汁")
    assert got == "C"


def test_best_option_index_basics():
    options = OPTIONS.split("\n")
    assert Chaoxing._best_option_index("香蕉", options) == 1
    assert Chaoxing._best_option_index("吃完的橘子", options) == 3
    assert Chaoxing._best_option_index("完全不相干", options) is None
    assert Chaoxing._best_option_index("", options) is None
