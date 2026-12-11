# -*- coding: utf-8 -*-
"""题库没初始化时必须挡住章节测验，不能一路随机兜底。"""
from api.answer import Tiku, TikuLLM
from api.base import Chaoxing


class _Dummy(Chaoxing):
    def __init__(self, tiku):
        super().__init__(tiku=tiku)


def test_bare_base_tiku_is_not_ready():
    """裸 Tiku() 只是接口壳：name 为空、_query 是 pass。拿它答题=每题随机。"""
    assert _Dummy(Tiku())._tiku_ready() is False


def test_no_tiku_is_not_ready():
    assert _Dummy(None)._tiku_ready() is False


def test_disabled_tiku_is_not_ready():
    tiku = TikuLLM()
    tiku.DISABLE = True
    assert _Dummy(tiku)._tiku_ready() is False


def test_real_provider_is_ready():
    assert _Dummy(TikuLLM())._tiku_ready() is True


def test_study_work_skips_when_tiku_not_ready():
    import inspect
    src = inspect.getsource(Chaoxing.study_work)
    assert "self._tiku_ready()" in src
    # 旧的裸标志判断不许再当唯一闸门
    assert "if not self.tiku or getattr(self.tiku, \"DISABLE\", False):" not in src


def test_all_random_triggers_warning():
    import inspect
    src = inspect.getsource(Chaoxing._solve_questions)
    assert 'sources["random"] == total' in src
