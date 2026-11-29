# -*- coding: utf-8 -*-
"""登录态搬运：本机登录一次，把 cookie 送到云端 Secret，云端从此不走密码登录。

为什么需要它
------------
GitHub Actions 每跑一轮都是一个全新机房 IP，再配一次账号密码登录 —— 在超星
看来这就是"异地 + 新设备"，风控（9010 / 缺 mArg 空壳页 / 上报 403）基本都从
这里来。冷却、降频只是治标；把登录动作整个省掉才是治本。

做法：
    1. 本机（家里的 IP、或者你平时用的浏览器同一网络）登录一次
    2. 把登录态编码成 base64，写进仓库 Secret CHX_COOKIES
    3. 云端启动时读 Secret 落成 cookies.txt，main.py 发现 cookie 可用就直接跳过 login()

用法
----
    python cookie_sync.py --status                 # 看本机现在有没有登录态
    python cookie_sync.py --login                  # 用 config.ini 里的账号登录一次并保存
    python cookie_sync.py --export               # 打印 base64（自己贴到 Secret 里）
    python cookie_sync.py --push                   # 直接写进 GitHub Secret（要 Token）
    python cookie_sync.py --import 某文件.txt      # 从浏览器插件导出的 cookies.txt 导入
    python cookie_sync.py --check                  # 发个请求验证这份 cookie 还活着

Cookie 从哪来（三种，任选）：
    A. --login：最省事，用账号密码在本机登录一次（推荐）
    B. 浏览器插件（EditThisCookie / Cookie-Editor）导出 cookies.txt，再 --import
    C. 浏览器 F12 → Network → 任一请求的 Cookie 头，复制成 "a=1; b=2" 存文本再 --import
"""
import argparse
import os
import sys

_REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from api.cookies import (  # noqa: E402
    cookie_summary,
    delete_cookies,
    export_blob,
    has_cookie,
    mask_value,
    save_cookie_dict,
    use_cookies,
    write_cookie_text,
)

CONFIG_PATH = os.path.join(_REPO_ROOT, "config.ini")
CLOUD_PROFILE = os.path.join(_REPO_ROOT, ".cloud.json")
SECRET_NAME = "CHX_COOKIES"


# ---------------------------------------------------------------- 本机登录


def read_config_account(config_path=CONFIG_PATH):
    """从 config.ini 取账号密码；没有就返回 (None, None)。"""
    try:
        import configparser

        cfg = configparser.ConfigParser()
        cfg.read(config_path, encoding="utf-8")
        return (
            (cfg.get("common", "username", fallback="") or "").strip(),
            (cfg.get("common", "password", fallback="") or "").strip(),
        )
    except Exception:  # noqa: BLE001
        return None, None


def local_login(username=None, password=None, config_path=CONFIG_PATH, log=print):
    """在本机用账号密码登录一次，成功后 cookie 落盘。返回 (是否成功, 说明)。"""
    if not username or not password:
        cfg_user, cfg_pass = read_config_account(config_path)
        username = username or cfg_user
        password = password or cfg_pass
    if not username or not password:
        return False, "没有账号密码：config.ini 里没填，也没通过参数传进来"

    try:
        from api.base import Account, Chaoxing
    except Exception as exc:  # noqa: BLE001
        return False, f"加载 api.base 失败（依赖没装全？）：{exc}"

    log("正在用本机网络登录一次学习通…（这一步会产生一条登录记录，之后云端就不用再登录了）")
    try:
        cx = Chaoxing(account=Account(username, password))
        state = cx.login()
    except Exception as exc:  # noqa: BLE001
        return False, f"登录过程出错：{exc}"
    if not state.get("status"):
        return False, f"登录失败：{state.get('msg')}"
    if not has_cookie():
        return False, "登录返回成功，但没拿到 cookie（保存失败？检查目录写权限）"
    info = cookie_summary()
    log(f"登录成功，已保存 {info['count']} 个字段到 {info['path']}")
    return True, "登录成功"


def check_cookie(log=print):
    """发一个轻量请求验证这份 cookie 还能不能用。返回状态字符串。"""
    try:
        from api.base import Chaoxing
    except Exception as exc:  # noqa: BLE001
        return f"unknown（加载失败：{exc}）"
    if not has_cookie():
        return "none（本地没有 cookie）"
    state = Chaoxing().check_cookie()
    mapping = {
        "alive": "alive（还活着，云端可以直接复用）",
        "dead": "dead（已失效，需要重新 --login）",
        "blocked": "blocked（被风控拦了，等一下再试；别急着重新登录）",
        "unknown": "unknown（探测不出结论，可能改版或网络抖动）",
    }
    return mapping.get(state, state)


# ---------------------------------------------------------------- 云端


def _cloud_client(log=print):
    """用 .cloud.json 里记住的 owner/repo/token 建客户端。"""
    try:
        import cloud_deploy
    except Exception as exc:  # noqa: BLE001
        return None, f"加载 cloud_deploy 失败：{exc}"
    prof = cloud_deploy.load_profile(CLOUD_PROFILE) or {}
    owner = (prof.get("owner") or "").strip()
    repo = (prof.get("repo") or "").strip()
    token = (prof.get("token") or "").strip()
    if not (owner and repo and token):
        return None, (
            "没记住 GitHub 部署信息。先在配置工具⑥页点一次「GitHub 一键登录」，"
            "或者手动写 .cloud.json（owner / repo / token 三个字段）"
        )
    return cloud_deploy.GitHubDeploy(owner, repo, token, log=log), None


def push_to_cloud(owner=None, repo=None, token=None, log=print):
    """把本机 cookie 写进仓库 Secret CHX_COOKIES。返回 (是否成功, 说明)。"""
    blob = export_blob()
    if not blob:
        return False, "本机没有 cookie，先 --login"
    try:
        import cloud_deploy
    except Exception as exc:  # noqa: BLE001
        return False, f"加载 cloud_deploy 失败：{exc}"
    prof = cloud_deploy.load_profile(CLOUD_PROFILE) or {}
    owner = (owner or prof.get("owner") or "").strip()
    repo = (repo or prof.get("repo") or "").strip()
    token = (token or prof.get("token") or "").strip()
    if not (owner and repo and token):
        return False, "缺 GitHub 用户名 / 仓库名 / Token（先用配置工具⑥页登录一次）"
    client = cloud_deploy.GitHubDeploy(owner, repo, token, log=log)
    try:
        client.whoami()
        client.put_secret(SECRET_NAME, blob)
    except Exception as exc:  # noqa: BLE001
        return False, f"写入 Secret 失败：{exc}"
    log(f"已写入 Secret {SECRET_NAME}（{len(blob)} 字节 base64）-> {owner}/{repo}")
    return True, "已同步到云端"


def remote_secret_present(owner=None, repo=None, token=None):
    """云端到底有没有这个 Secret（写进去了但没看到，多半是拼错仓库名）。"""
    client, err = _cloud_client()
    if client is None:
        return False, err
    try:
        names = client.list_secrets()
    except Exception as exc:  # noqa: BLE001
        return False, f"读取 Secrets 失败：{exc}"
    return SECRET_NAME in names, ", ".join(names) or "（一个都没有）"


# ---------------------------------------------------------------- 命令行


def main(argv=None):
    ap = argparse.ArgumentParser(description="把学习通登录态搬到云端（CHX_COOKIES）")
    ap.add_argument("--status", action="store_true", help="看本机登录态摘要")
    ap.add_argument("--login", action="store_true", help="本机登录一次并保存 cookie")
    ap.add_argument("--user", default="", help="账号（默认读 config.ini）")
    ap.add_argument("--passwd", default="", help="密码（默认读 config.ini）")
    ap.add_argument("--export", action="store_true", help="打印 base64（贴到 Secret 里）")
    ap.add_argument("--push", action="store_true", help="直接写进 GitHub Secret")
    ap.add_argument("--check", action="store_true", help="验证 cookie 是否还有效")
    ap.add_argument("--import", dest="import_path", default="", help="从文件导入 cookie（netscape / k=v / JSON）")
    ap.add_argument("--clear", action="store_true", help="删掉本机 cookie")
    args = ap.parse_args(argv)

    if args.clear:
        delete_cookies()
        print("本机 cookie 已删除")
        return 0

    if args.import_path:
        try:
            with open(args.import_path, "r", encoding="utf-8", errors="ignore") as fp:
                text = fp.read()
        except OSError as exc:
            print(f"读不到 {args.import_path}：{exc}")
            return 1
        jar = write_cookie_text(text)
        if not jar:
            print("这段文本里解析不出 cookie（支持 netscape / JSON / k=v 三种写法）")
            return 1
        print(f"已导入 {len(jar)} 个字段：" + ", ".join(sorted(jar)[:8]))

    if args.login or (args.user and args.passwd):
        ok, msg = local_login(args.user, args.passwd)
        print(msg)
        if not ok:
            return 1

    if args.status:
        info = cookie_summary()
        if not info["count"]:
            print("本机没有登录态（运行 --login 生成一份）")
        else:
            print(f"文件: {info['path']}")
            print(f"字段: {info['count']} 个 -> {', '.join(info['names'])}")
            print(f"改于: {info['mtime'] or '未知'}")
            print(f"有 _uid: {'是' if info['has_uid'] else '否'}")

    if args.check:
        print("探测结果: " + check_cookie())

    if args.export:
        blob = export_blob()
        if not blob:
            print("本机没有 cookie，先 --login")
            return 1
        print("")
        print("把下面整段复制到 仓库 → Settings → Secrets → CHX_COOKIES：")
        print("")
        print(blob)
        print("")
        jar = use_cookies()
        preview = ", ".join(f"{k}={mask_value(v)}" for k, v in sorted(jar.items())[:5])
        print(f"（内容预览：{preview} …共 {len(jar)} 项）")

    if args.push:
        ok, msg = push_to_cloud()
        print(msg)
        if not ok:
            return 1
        present, detail = remote_secret_present()
        if present:
            print(f"云端已确认存在 {SECRET_NAME}，下一轮运行就会复用登录态")
        else:
            print(f"云端没看到 {SECRET_NAME}，现有 Secrets：{detail}")

    if not any([args.status, args.login, args.export, args.push, args.check,
                args.import_path, args.clear]):
        ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
