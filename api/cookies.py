# -*- coding: utf-8 -*-
"""登录态（cookie）的存取与搬运。

为什么有这一层
--------------
超星对「同一个账号从陌生 IP 用密码登录」极其敏感，GitHub Actions 每跑一轮
都是一个全新机房 IP + 一次密码登录，在服务端看来就是异地新设备登录 —— 这是
风控（9010 / 缺 mArg 空壳页）最主要的触发点。代码里减速、冷却只是治标；
把登录动作本身省掉才是治本：拿一份真实浏览器 / 家里 IP 换来的 cookie，
云端直接复用。

格式
----
主格式是 JSON 字典 {"name": "value"}，纯文本：
  * 好编码成 base64 塞进 GitHub Secret（pickle 做不到，还会因 Python 版本不同读不出来）
  * 好肉眼排查，出问题直接看文件里有哪几个字段
老的 pickle 文件（2026-11 之前的版本）仍然能读，读到就顺手转成 JSON 存回去。

三个用途
--------
  1. 本机程序启动时复用上次的登录态      -> use_cookies()
  2. 本机登录一次 -> 导出 base64 传云端   -> export_blob()
  3. 云端读 Secret CHX_COOKIES -> 落盘    -> write_cookie_text()
"""
import base64
import binascii
import json
import os
import pickle
import time

from api.config import GlobalConst as gc


class _LazyLogger:
    """只在真要用的时候才去导入 api.logger（它会挂文件 sink，建 chaoxing.log）。"""

    def __getattr__(self, item):
        try:
            from api.logger import logger as _l
        except Exception:  # noqa: BLE001
            import logging
            _l = logging.getLogger(__name__)
        return getattr(_l, item)


logger = _LazyLogger()

# 只认这几个 cookie 名 —— 超星登录态就靠它们，其它是统计/埋点用的，带了反而像爬虫
KEY_COOKIES = ("_uid", "_d", "fid", "uf", "vc3", "UID", "JUTE_BKT", "_ck_domain")


def _path() -> str:
    return gc.COOKIES_PATH


# ---------------------------------------------------------------- 基本读写


def save_cookie_dict(data: dict) -> bool:
    """把 cookie 字典落盘（JSON）。失败返回 False，不抛异常。

    文件用 0600，别让同机其它用户读到登录态。
    """
    try:
        text = json.dumps(dict(data), ensure_ascii=False, indent=0, sort_keys=True)
        # 先写临时文件再原子替换：本机一边刷课、一边在配置工具里重新登录时，
        # 写一半被读到就是半截 JSON —— 会被当成"没有 cookie"，进而触发一次密码登录，
        # 那正是这套 cookie 机制要避免的动作。
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(text)
            fp.flush()
            try:
                os.fsync(fp.fileno())
            except OSError:
                pass
        os.replace(tmp, _path())
        try:
            os.chmod(_path(), 0o600)
        except OSError:
            pass  # Windows 上 chmod 只是摆设，失败无所谓
        return True
    except (OSError, TypeError, ValueError):
        return False


def save_cookies(_session) -> bool:
    """保存 requests 会话里的 cookie。兼容老调用方（api/base.py: login）。"""
    try:
        jar = getattr(_session, "cookies", None)
        if jar is None:
            return False
        return save_cookie_dict({c.name: c.value for c in jar})
    except Exception:  # noqa: BLE001 - 存 cookie 失败不该打断登录
        return False


def _read_pickle(path: str) -> dict:
    """读老格式。只兜底用，读不出来就当没有。"""
    try:
        with open(path, "rb") as fp:
            jar = pickle.load(fp)
        return {c.name: c.value for c in jar}
    except Exception:  # noqa: BLE001
        return {}


def use_cookies() -> dict:
    """读出 cookie 字典；没有 / 读不动就返回空字典（绝不给 None）。

    以前这里返回 None，init_session 里 `cookies.update(None)` 会炸，
    只在"有文件"时才不炸 —— 属于隐雷，这里一并堵掉。
    """
    path = _path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fp:
            raw = fp.read().strip()
    except OSError:
        return {}
    except UnicodeDecodeError:
        # 老格式是 pickle（二进制），按文本读会炸 —— 直接交给 pickle 分支
        raw = ""
    except ValueError as exc:  # 极端情况：文件被别处写坏
        logger.warning(f"cookies.txt 读取异常，按没有 cookie 处理: {exc}")
        return {}
    if not raw:
        data = _read_pickle(path)
        if data:
            save_cookie_dict(data)  # 读到老格式就顺手升级
        return data
    # 先按 JSON 读（新格式）
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if k}
        except ValueError:
            pass
    # 再按老 pickle 读，读到了就顺手升级成 JSON
    data = _read_pickle(path)
    if data:
        save_cookie_dict(data)
        return data
    return {}


def has_cookie() -> bool:
    """本地有没有可用的登录态文件（只看文件内容，不验证是否还有效）。"""
    data = use_cookies()
    # _uid 或者 _d 有一个就算数：有的版本只给 _d，有的只给 _uid
    return bool(data.get("_uid") or data.get("_d") or data.get("uf"))


def cookie_summary() -> dict:
    """给界面/日志看的摘要：几个字段、改于何时、是不是空的。"""
    path = _path()
    data = use_cookies()
    info = {
        "path": path,
        "count": len(data),
        "names": sorted(data.keys()),
        "has_uid": bool(data.get("_uid")),
        "mtime": None,
    }
    try:
        info["mtime"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(path)))
    except OSError:
        pass
    return info


def delete_cookies() -> bool:
    try:
        if os.path.exists(_path()):
            os.remove(_path())
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- 文本解析


def parse_cookie_text(text: str) -> dict:
    """把各种写法的 cookie 文本解析成字典。

    依次尝试：
      1. base64（Secret 里的形态，可能还带换行/空格）
      2. JSON 字典
      3. Netscape cookies.txt（浏览器插件导出，制表符分隔）
      4. HTTP 头形态 "a=1; b=2"
      5. key=value 一行一个

    解析不出来返回空字典，由调用方决定报什么错。
    """
    raw = (text or "").strip()
    if not raw:
        return {}
    # 1. base64：去掉所有空白再解
    compact = "".join(raw.split())
    if len(compact) >= 16 and all(c.isalnum() or c in "+/=_-" for c in compact):
        try:
            decoded = base64.b64decode(compact + "=" * (-len(compact) % 4)).decode("utf-8", "ignore").strip()
            if decoded and decoded != raw:
                got = parse_cookie_text(decoded)
                if got:
                    return got
        except (binascii.Error, ValueError):
            pass
    # 2. JSON
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if k}
        except ValueError:
            pass
    # 3. Netscape
    if "\t" in raw:
        jar = {}
        for line in raw.splitlines():
            line = line.strip()
            # 浏览器导出时 HttpOnly 的 cookie 前面会加 "#HttpOnly_"，那不是注释。
            # 以前一律当注释跳过，于是 _uid/_d 这种关键字段全丢，has_cookie() 直接 False。
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7:
                jar[parts[5]] = parts[6]
            elif len(parts) >= 2:
                jar[parts[0]] = parts[1]
        if jar:
            return jar
    # 4/5. a=1; b=2  或  一行一个 a=1
    jar = {}
    for piece in raw.replace("\n", ";").split(";"):
        piece = piece.strip()
        if not piece or "=" not in piece:
            continue
        name, _, value = piece.partition("=")
        name, value = name.strip(), value.strip().strip('"')
        if name:
            jar[name] = value
    return jar


def write_cookie_text(text: str) -> dict:
    """解析一段 cookie 文本并落盘。返回写入的字典（失败是空字典）。"""
    data = parse_cookie_text(text)
    if not data:
        return {}
    save_cookie_dict(data)
    return data


# ---------------------------------------------------------------- 导出


def blob_from_dict(data: dict) -> str:
    """把 cookie 字典编码成 base64（Secret CHX_COOKIES 的内容格式）。"""
    if not data:
        return ""
    text = json.dumps(dict(data), ensure_ascii=False, sort_keys=True)
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def export_blob() -> str:
    """把本机 cookie 编码成 base64，用来塞 GitHub Secret CHX_COOKIES。"""
    return blob_from_dict(use_cookies())


def mask_value(value: str) -> str:
    """日志里露 cookie 值要打码：只留头尾，够确认没串号就行。"""
    value = str(value or "")
    if len(value) <= 8:
        return "*" * len(value)
    return value[:4] + "*" * (len(value) - 8) + value[-4:]
