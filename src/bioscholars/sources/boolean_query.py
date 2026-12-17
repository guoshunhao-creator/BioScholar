"""解析 PubMed 风格的布尔检索式，供其他数据源转换为自己的语法

支持 AND / OR / NOT（大写）、括号、双引号词组、[tiab] 等字段标记与词尾通配符 *。
与 PubMed 一致：相邻的词之间为 AND，运算符从左到右依次结合、没有优先级之分。
"""

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

# 检索范围：没写明字段的词在哪些信息里查找
SCOPE_TITLE = "title"                  # 标题
SCOPE_TITLE_ABSTRACT = "title_abstract"   # 标题和摘要（PubMed 还包括作者关键词）
SCOPE_MESH = "mesh"                    # 标题、摘要和主题词（MeSH）
SCOPE_ALL = "all"                      # 所有元数据
SCOPE_LABELS = {
    SCOPE_TITLE: "标题",
    SCOPE_TITLE_ABSTRACT: "标题和摘要",
    SCOPE_MESH: "标题、摘要和主题词",
    SCOPE_ALL: "所有元数据",
}

_SCOPE_TOKEN = re.compile(
    r'"[^"]*"\s*\[[^\]]*\]'                        # 带字段标记的词组
    r'|(?P<phrase>"[^"]+")'
    r'|(?!(?:AND|OR|NOT)\b)[^\s"()\[\]]+'           # 带字段标记的一个或多个词
    r'(?:\s+(?!(?:AND|OR|NOT)\b)[^\s"()\[\]]+)*\s*\[[^\]]*\]'
    r'|\b(?:AND|OR|NOT)\b(?![-\w])'
    r'|(?P<word>[^\s"()\[\]]+)'
)
_TOKEN = re.compile(r'"([^"]*)"|(\[[^\]]*\])|([()])|([^\s"()\[\]]+)')
_STOPWORDS = {"and", "or", "not", "the", "of", "in", "for", "with", "to", "on", "a", "an"}
_TITLE_TAGS = {"ti", "title"}
# 这些标记按“标题或摘要”检索；其余（作者、日期、文献类型等）无法对应，忽略该词
_TEXT_TAGS = {
    "tiab", "title/abstract", "tw", "text word", "all", "all fields", "ot", "other term",
    "mh", "mesh", "mesh terms", "mesh term", "majr", "mesh major topic", "nm", "supplementary concept",
}


@dataclass
class Node:
    """检索式的一个节点：op 为 term / and / or / not"""
    op: str
    text: str = ""
    title_only: bool = False
    tagged: bool = False   # 是否写明了字段
    items: list["Node"] = field(default_factory=list)

    def terms(self) -> list["Node"]:
        """其中的全部关键词"""
        if self.op == "term":
            return [self]
        return [t for item in self.items for t in item.terms()]


def is_boolean(query: str) -> bool:
    """用户是否自己写了布尔检索式（而不是普通关键词）"""
    return bool(re.search(r"\b(AND|OR|NOT)\b|[\[\]()]", re.sub(r'"[^"]*"', '""', query)))


def apply_scope(query: str, scope: str) -> str:
    """把 PubMed 检索式中没写字段的词限定在所选范围内；已写明 [字段] 的词不变

    选“所有元数据”时原样返回，由 PubMed 自行检索所有字段并联想同义词。
    """
    if scope == SCOPE_ALL:
        return query

    if query.count('"') % 2:
        query = query.replace('"', " ")   # 引号不配对，当作普通关键词

    def tag(match: re.Match) -> str:
        phrase, word = match.group("phrase"), match.group("word")
        if phrase is None and word is None:
            return match.group(0)   # 已有字段标记，或是运算符
        if word == ":":
            return word   # 日期区间，如 "2023"[dp] : "2024"[dp]
        text = phrase or word.strip(",;，；")
        if not re.search(r"\w", text) or (word and text.lower() in _STOPWORDS):
            return "" if word else text
        if scope == SCOPE_TITLE:
            return f"{text}[Title]"
        if scope == SCOPE_MESH:
            return f"({text}[Title/Abstract] OR {text}[MeSH Terms])"
        return f"{text}[Title/Abstract]"

    return _SCOPE_TOKEN.sub(tag, query)


def all_of(terms: list[str]) -> Node:
    """要求包含全部关键词"""
    return Node("and", items=[Node("term", t) for t in terms])


def _combine(op: str, left: Optional[Node], right: Optional[Node]) -> Optional[Node]:
    if left is None or right is None:
        return left or right
    items: list[Node] = []
    for node in (left, right):
        items.extend(node.items if node.op == op else [node])
    return Node(op, items=items)


def parse_boolean(query: str) -> Optional[Node]:
    """解析检索式；没有可用的关键词时返回 None。括号不配对时尽量容错"""
    tokens = [m.groups() for m in _TOKEN.finditer(query)]
    pos = 0

    def is_word(i: int) -> bool:
        return i < len(tokens) and bool(tokens[i][3]) and tokens[i][3] not in ("AND", "OR", "NOT")

    def make_term(text: str, tag: str, quoted: bool) -> Optional[Node]:
        text = re.sub(r"[\\,;，；|!:?]+", " ", text).strip()
        name = tag.strip("[]").lower().split(":")[0].strip()
        if tag and name not in _TITLE_TAGS | _TEXT_TAGS:
            return None
        if len(text.strip("* ")) < 2 or (not quoted and not tag and text.lower() in _STOPWORDS):
            return None
        return Node("term", text, title_only=name in _TITLE_TAGS, tagged=bool(tag))

    def operand() -> Optional[Node]:
        nonlocal pos
        phrase, _, paren, word = tokens[pos]
        if paren == "(":
            pos += 1
            node = expression()
            pos += 1   # 右括号
            if pos < len(tokens) and tokens[pos][1]:
                pos += 1   # 括号后的字段标记，忽略
            return node
        if word:
            # 未加引号的多个词后面带字段标记时，整体是一个词组，如 machine learning[tiab]
            end = pos
            while is_word(end):
                end += 1
            if end < len(tokens) and tokens[end][1]:
                text = " ".join(t[3] for t in tokens[pos:end])
                tag = tokens[end][1]
                pos = end + 1
                return make_term(text, tag, False)
            pos += 1
            return make_term(word, "", False)
        pos += 1
        if phrase is None:
            return None   # 孤立的字段标记
        tag = ""
        if pos < len(tokens) and tokens[pos][1]:
            tag = tokens[pos][1]
            pos += 1
        return make_term(phrase, tag, True)

    def expression() -> Optional[Node]:
        nonlocal pos
        left: Optional[Node] = None
        while pos < len(tokens) and tokens[pos][2] != ")":
            op, negate = "and", False
            while pos < len(tokens) and tokens[pos][3] in ("AND", "OR", "NOT"):
                word = tokens[pos][3]
                if word == "NOT":
                    negate = True
                else:
                    op = word.lower()
                pos += 1
            if pos >= len(tokens) or tokens[pos][2] == ")":
                break
            right = operand()
            if right is not None and negate:
                right = Node("not", items=[right])
            left = _combine(op, left, right)
        return left

    root: Optional[Node] = None
    while pos < len(tokens):
        root = _combine("and", root, expression())
        pos += 1   # 跳过多余的右括号
    return root


def render(node: Node, term: Callable[[Node], str]) -> str:
    """输出为通用的布尔写法；term 决定单个关键词的写法"""
    if node.op == "term":
        return term(node)
    if node.op == "not":
        return f"NOT {render(node.items[0], term)}"
    text = ""
    for item in node.items:
        part = render(item, term)
        if not text:
            text = part
        elif node.op == "and" and item.op == "not":
            text += f" {part}"
        else:
            text += f" {node.op.upper()} {part}"
    return f"({text})"
