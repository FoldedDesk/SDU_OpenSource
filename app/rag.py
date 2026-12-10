"""基于中文词项 BM25 的本地知识库检索；不加载嵌入模型或重排模型。"""
import hashlib
import math
import re
from collections import Counter
from pathlib import Path

from app.core import ROOT, Account, require_role
from app.service import STAFF


def tokens(text: str) -> list[str]:
    """输入中文/英文查询或文段，返回中文双字词项及英文词；空文本返回空列表。"""
    result = []
    for word in re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+", text.lower()):
        if "\u3400" <= word[0] <= "\u9fff":
            result.extend(word[index:index + 2] for index in range(max(1, len(word) - 1)))
        else:
            result.append(word)
    return result


class KnowledgeBase:
    """只索引配置白名单内的 Markdown，检索前按登录岗位选取可访问语料。"""

    def __init__(self, config: dict, root: Path = ROOT):
        """输入配置与仓库根目录，构建内存索引；越界路径、空语料或非法分块配置启动失败。"""
        self.config = config["rag"]
        size, overlap = self.config["chunk_chars"], self.config["overlap_chars"]
        if not 100 <= size <= 2000 or not 0 <= overlap < size or not 1 <= self.config["top_k"] <= 8:
            raise ValueError("知识库分块或召回配置不合法")
        self.chunks = []
        for visibility in ("customer", "staff"):
            for source in self.config[f"{visibility}_sources"]:
                path = (root / source).resolve()
                if not path.is_relative_to((root / "docs").resolve()) or path.suffix != ".md":
                    raise ValueError("知识库只允许 docs 白名单中的 Markdown")
                content = path.read_text(encoding="utf-8")
                heading = path.stem
                # 以段落为边界保留行号；超长段落使用重叠窗口，原文不改写。
                for paragraph in re.finditer(r"\S[\s\S]*?(?=\n\s*\n|\Z)", content):
                    text = paragraph.group().strip()
                    if text.startswith("#") and "\n" not in text:
                        heading = text.lstrip("# ")
                        continue
                    if len(text) < 12:
                        continue
                    for offset in range(0, len(text), size - overlap):
                        excerpt = text[offset:offset + size]
                        if offset and len(excerpt) <= overlap:
                            break
                        line = content.count("\n", 0, paragraph.start() + offset) + 1
                        identifier = hashlib.sha256(f"{source}:{line}:{excerpt}".encode()).hexdigest()[:12]
                        terms = Counter(tokens(excerpt))
                        self.chunks.append({"id": identifier, "source": source, "title": path.stem,
                                            "heading": heading, "line": line, "text": excerpt,
                                            "visibility": visibility, "terms": terms, "length": sum(terms.values())})
        if not self.chunks:
            raise ValueError("知识库未包含可检索内容")

    def visible(self, actor: Account) -> list[dict]:
        """输入服务端身份，返回允许检索的分块；未知内部岗位拒绝访问。"""
        if actor.role != "customer":
            require_role(actor, STAFF)
        return [chunk for chunk in self.chunks if chunk["visibility"] == "customer" or actor.role in STAFF]

    def status(self, actor: Account) -> dict:
        """返回当前身份可访问的索引规模；不暴露其他岗位的文档名称或正文。"""
        chunks = self.visible(actor)
        return {"architecture": "rag", "retrieval": "bm25", "extra_models": [],
                "documents": len({chunk["source"] for chunk in chunks}), "chunks": len(chunks)}

    def search(self, query: str, actor: Account) -> list[dict]:
        """按可见语料计算 BM25，返回最多 top_k 个原文片段及定位；无匹配返回空列表。"""
        terms = set(tokens(query))
        chunks = self.visible(actor)  # 先隔离语料，再计算词频、排序和返回片段，客户不参与内部语料检索。
        if not terms or not chunks:
            return []
        average = sum(chunk["length"] for chunk in chunks) / len(chunks) or 1
        frequencies = {term: sum(term in chunk["terms"] for chunk in chunks) for term in terms}
        ranked = []
        for chunk in chunks:
            matching = terms & chunk["terms"].keys()
            if len(matching) < min(2, len(terms)):
                continue
            score = 0.0
            for term in matching:
                frequency = chunk["terms"][term]
                inverse = math.log(1 + (len(chunks) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
                score += inverse * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * chunk["length"] / average))
            ranked.append((score, chunk))
        ranked.sort(key=lambda item: (-item[0], item[1]["source"], item[1]["line"]))
        results = []
        for index, (score, chunk) in enumerate(ranked[:self.config["top_k"]], start=1):
            results.append({key: chunk[key] for key in ("id", "source", "title", "heading", "line", "text")}
                           | {"citation": f"K{index}", "score": round(score, 4)})
        return results
