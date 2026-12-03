import re as _re

_OPTION_LETTERS = _re.compile(r"^[A-Za-z]+$")


def _tokens(answer):
    """把答案切成 token 列表（以 cut 的语义为准）"""
    return cut(answer) or []


def check_single(answer):
    """单选答案必须是**恰好一个**选项字母。

    以前只看 cut() 出来几项，而 cut 的规则是"第一个切得开的分隔符就收工"，
    第一个分隔符是换行 → 任何不含换行的串都是 1 项，于是 "A,B"、"ABCD" 都被判成
    合法单选，提交上去两个/四个字母，服务端照收但判错（静默丢分）。
    """
    tokens = _tokens(answer)
    if len(tokens) != 1:
        return False
    token = tokens[0].strip()
    return bool(_OPTION_LETTERS.match(token)) and len(token) == 1


def check_multiple(answer):
    """多选：把分隔符去掉后，剩下的必须全是字母（"A,B" / "A B" / "ABD" 都认）。

    单纯数 token 不够：cut() 遇到第一个切得开的分隔符就收工，"A,B" 会被当成 1 项。
    """
    letters = _re.sub(r"[^A-Za-z]", "", str(answer or ""))
    return bool(letters)


def check_judgement(answer, true_list, false_list):
    if answer in true_list:
        return 1
    elif answer in false_list:
        return 0
    else:
        return -1


def check_completion(answer):
    if len(answer) > 0:
        return True
    else:
        return False


def check_answer(answer, type, tiku):  # 只会写小杯代码，这里用个tiku感觉怪怪的，但先这么写着
    if type == 'single':
        if check_single(answer) and check_judgement(answer, tiku.true_list, tiku.false_list) == -1:
            return True
    elif type == 'multiple':
        if check_multiple(answer) and check_judgement(answer, tiku.true_list, tiku.false_list) == -1:
            return True
    elif type == 'completion':
        if check_completion(answer):
            return True
    elif type == 'judgement':
        if check_judgement(answer, tiku.true_list, tiku.false_list) != -1:
            return True
    else:  # 未知类型不匹配
        return True
    return False


def cut(answer):
    # cut_char = [',','，','|','\n','\r','\t','#','*','-','_','+','@','~','/','\\','.','&',' ']    # 多选答案切割符
    # ',' 在常规被正确划分的, 选项中出现, 导致 multi_cut 无法正确划分选项 #391
    # IndexError: Cannot choose from an empty sequence #391
    # 同时为了避免没有考虑到的 case, 应该先按照 '\n' 匹配, 匹配不到再按照其他字符匹配
    cut_char = [
        "\n",
        ",",
        "，",
        "|",
        "\r",
        "\t",
        "#",
        "*",
        "-",
        "_",
        "+",
        "@",
        "~",
        "/",
        "\\",
        ".",
        "&",
        " ",
        "、",
    ]  # 多选答案切割符
    # 注意：这里"第一个切得开的分隔符就收工"是有意的 —— 选项正文里的逗号/顿号
    # 不该被二次切开。所以"多选题答案当单选放行"这个问题不在 cut 里修，
    # 放到 check_single / check_multiple 里按 token 形状判（见上）。
    res = []
    for char in cut_char:
        res = [
            opt for opt in answer.split(char) if opt.strip()
        ]  # Filter empty strings
        if len(res) > 0:
            return res
    return None
