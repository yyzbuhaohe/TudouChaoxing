# -*- coding: utf-8 -*-
"""回滚计数不能再被"换章"清零 —— 那是真死循环。

现场（2026-12-03，本机跑大学英语）：某个视频播完后上报被 403 拒 → 外层冷却 6 分钟
→ 整章重试 → 又从头播一遍，3.5 小时 43 次 403 只完成 7 个视频。

同类隐患更隐蔽：RollBackManager 原来这样写 ——
    add_times(): if id == rollback_id and rollback_times == 3: raise  else: rollback_times += 1
    new_job():   if id != rollback_id: rollback_id = id; rollback_times = 0
回滚的定义就是"退回上一章、做完、再回来"，回来时 new_job 把计数清零了，
于是永远到不了 3 次上限，卡在未开放章节（云端默认 notopen_action=retry）时
两章之间无限来回。
"""
import pytest

import main as main_mod
from api.exceptions import MaxRollBackExceeded


def _rollback_round(rb, stuck="ch7", back="ch6"):
    """模拟一轮：卡住的章记一次回滚 → 退回上一章（以前这里会清零）"""
    rb.add_times(stuck)
    rb.new_job(back)


def test_rollback_count_survives_chapter_switch():
    rb = main_mod.RollBackManager()
    _rollback_round(rb)          # 第 1 次
    _rollback_round(rb)          # 第 2 次
    with pytest.raises(MaxRollBackExceeded):
        _rollback_round(rb)      # 第 3 次必须抛，不能无限来回


def test_new_job_same_chapter_keeps_count():
    rb = main_mod.RollBackManager()
    rb.add_times("ch1")
    rb.add_times("ch1")
    rb.new_job("ch1")
    assert rb.rollback_times == 2


def test_new_job_other_chapter_switches_current_count_but_keeps_history():
    rb = main_mod.RollBackManager()
    rb.add_times("ch1")
    rb.add_times("ch1")
    rb.new_job("ch2")
    assert rb.rollback_times == 0          # 当前章是 ch2，它还没回滚过
    with pytest.raises(MaxRollBackExceeded):
        rb.add_times("ch1")                # ch1 的历史（2 次）仍然有效，这是第 3 次


def test_add_times_raises_on_third():
    rb = main_mod.RollBackManager()
    rb.add_times("x")
    rb.add_times("x")
    with pytest.raises(MaxRollBackExceeded):
        rb.add_times("x")
