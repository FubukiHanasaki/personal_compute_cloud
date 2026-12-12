import re

HEADINGS = {
    "问题与操作": ("题目描述", "问题描述", "题意", "问题与操作", "description"),
    "输入对象": ("输入", "输入格式", "输入描述", "输入对象", "input"),
    "输出目标": ("输出", "输出格式", "输出描述", "输出目标", "output"),
    "约束": ("约束", "数据范围", "数据规模", "限制", "说明/提示", "constraints"),
}


def statement_input(text):
    """Mirror the statement fields used in the offline corpus when headings exist."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").strip()
    fields = {}
    section = None
    fenced = False
    for line in text.splitlines():
        if line.strip().startswith(("~~~", "```")):
            fenced = not fenced
        match = None if fenced else re.match(r"^#{1,6}\s+(.+)", line)
        if match:
            name = match[1].strip(" ：:").lower()
            section = next((k for k, names in HEADINGS.items() if name in names), None)
        elif section:
            fields.setdefault(section, []).append(line)
    if not "".join(fields.get("问题与操作", [])).strip():
        return text
    return "\n\n".join(
        name + "：\n" + "\n".join(fields[name]).strip()
        for name in HEADINGS
        if name in fields and "".join(fields[name]).strip()
    )
