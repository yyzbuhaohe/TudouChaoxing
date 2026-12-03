# -*- coding: utf-8 -*-
"""外围审计（audit-periphery）确认的几条，回归用。

P-1 一键配置.bat 在 cp936 控制台下找不到中文文件名 → 主入口直接不可用
P-2 配置工具写 config.ini 不转义 % → 主程序启动抛 InterpolationSyntaxError
P-13 cut() 第一个分隔符就 return → 多选题答案被当成合法单选放行
P-14 字体表路径跟着 CWD 走 → 换目录启动就解不出字，题干变乱码照发模型
"""
import configparser
import os
import re

import pytest

import api.answer_check as ac
import api.cxsecret_font as font


# ---------------------------------------------------------------- P-1


def test_launcher_bat_switches_codepage_before_touching_chinese_names():
    """bat 里出现的第一个中文字面量之前，必须先 chcp 65001。

    否则中文文件名会被按 GBK 读成乱码，"if not exist" 永远失败，
    主入口直接报「找不到 GUI 文件」。（同时看看别再硬编码中文文件名）
    """
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "一键配置.bat")
    raw = open(path, "rb").read()
    text = raw.decode("utf-8")
    assert "chcp 65001" in text.lower()
    chcp_at = text.lower().index("chcp 65001")
    # 硬编码的中文文件名应当在 chcp 之后、且现在已经改成通配符解析
    assert "*.pyw" in text
    assert chcp_at < text.index("*.pyw")
    # 正文（去掉注释后）不应再出现中文 pyw 文件名
    body = "\n".join(l for l in text.splitlines() if not l.strip().lower().startswith("rem"))
    assert "配置工具.pyw" not in body


# ---------------------------------------------------------------- P-2


def test_gui_ini_escape_keeps_percent_readable(tmp_path):
    """密码里有 % 时：写进去要转义，读出来还是原来的一个 %。"""
    from importlib import util

    gui_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "配置工具.pyw")
    spec = util.spec_from_file_location("gui_under_test", gui_path)
    mod = util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    ini = tmp_path / "config.ini"
    ini.write_text("[common]\nusername = u\n", encoding="utf-8")
    mod.write_ini_values(str(ini), "common", {"password": "ab%cd"})
    text = ini.read_text(encoding="utf-8")
    assert "ab%%cd" in text

    cfg = configparser.ConfigParser()
    cfg.read(str(ini), encoding="utf-8")
    assert cfg.get("common", "password") == "ab%cd"


# ---------------------------------------------------------------- P-13


@pytest.mark.parametrize("answer", ["A,B", "A,B,C", "A，B", "ABCD"])
def test_multiple_choice_answer_is_not_a_valid_single(answer):
    assert ac.check_single(answer) is False


@pytest.mark.parametrize("answer", ["A,B", "A B", "ABD", "A"])
def test_multiple_choice_tokens_pass(answer):
    assert ac.check_multiple(answer) is True


# ---------------------------------------------------------------- P-14


def test_font_resource_path_is_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = font.resource_path(os.path.join("resource", "font_map_table.json"))
    assert os.path.isabs(p)
    assert os.path.exists(p), p
