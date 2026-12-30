import math
import re
from collections import Counter
from io import BytesIO
from pathlib import Path

MAX_UPLOAD = 8 * 1024 * 1024
MAX_DOCUMENT_CHARS = 180_000
MAX_CHUNKS = 350
CHUNK_LENGTH = 800
QUERIES = {
    "method": ("question", "hypothesis", "comparison", "controls"),
    "data": ("dataset", "split", "task_type"),
    "metrics": ("question", "metrics", "hypothesis"),
    "repro": ("training", "constraints", "controls"),
}


def chunk_text(pages):
    chunks = []
    chars = 0
    for label, body in pages:
        clean = re.sub(r"\s+", " ", body).strip()
        chars += len(clean)
        if chars > MAX_DOCUMENT_CHARS:
            raise ValueError("正文超过 18 万字符，请按章节拆分后导入")
        for start in range(0, len(clean), CHUNK_LENGTH-100):
            part = clean[start:start+CHUNK_LENGTH]
            chunks.append((f"{label} · {start+1}–{start+len(part)} 字", part))
            if start+CHUNK_LENGTH >= len(clean):
                break
        if len(chunks) > MAX_CHUNKS:
            raise ValueError("文档片段过多，请分批导入")
    if not chunks:
        raise ValueError("没有读取到正文，扫描版 PDF 可先通过 OCR 生成文字版")
    return chunks


def parse_document(name, data):
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        if not data.lstrip().startswith(b"%PDF-"):
            raise ValueError("文件不是可识别的 PDF")
        pdf = PdfReader(BytesIO(data))
        if pdf.is_encrypted or len(pdf.pages) > 150:
            raise ValueError("请输入未加密且不超过 150 页的 PDF")
        return suffix[1:], chunk_text((f"第 {i} 页", page.extract_text() or "") for i, page in enumerate(pdf.pages, 1))
    if suffix == ".docx":
        from docx import Document

        doc = Document(BytesIO(data))
        paragraphs = ((f"第 {i} 段", p.text) for i, p in enumerate(doc.paragraphs, 1))
        tables = [(f"第 {i} 表", "\n".join(" | ".join(cell.text for cell in row.cells) for row in table.rows))
                  for i, table in enumerate(doc.tables, 1)]
        return suffix[1:], chunk_text([*paragraphs, *tables])
    if suffix in {".txt", ".md", ".csv", ".tsv"}:
        try:
            body = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            body = data.decode("gb18030")
        return suffix[1:], chunk_text([("正文", body)])
    raise ValueError("支持 PDF、DOCX、TXT、Markdown、CSV 和 TSV")


# Research shorthand and English terms that often appear in Chinese-language plans.
SEARCH_TERMS = {
    "归一化 标准化 缺失值填充 先划分再拟合": ("normalization", "standardization", "imputation", "preprocessing"),
    "测试集 验证集 数据泄漏": ("held-out", "test fold", "test set", "data leakage"),
    "单因素消融 对照组 控制变量": ("ablation", "confounding", "control variable"),
    "统计比较与重复 不确定性 配对": ("uncertainty", "confidence interval", "same examples", "paired"),
    "复现记录 随机种子 运行配置": ("reproducibility", "random seed", "runtime configuration", "再做一遍", "重新运行", "重跑"),
}


def tokens(value):
    words = re.findall(r"[a-z][a-z0-9_.-]*|[\u3400-\u9fff]+", value.lower())
    return Counter(
        token for word in words
        for token in ([word] if word.isascii() or len(word) == 1 else
                      [word[i:i + 2] for i in range(len(word) - 1)])
    )


def expanded_query(query):
    expanded = query.lower()
    for chinese, aliases in SEARCH_TERMS.items():
        if any(re.search(r"\b" + re.escape(alias) + r"\b", expanded) for alias in aliases):
            expanded += " " + chinese
    return expanded


def keyword_ranks(query, chunks, limit):
    wanted = tokens(expanded_query(query))
    document_terms = [
        (chunk["id"], tokens(f'{chunk["name"]} {chunk["locator"]} {chunk["text"]}'))
        for chunk in chunks
    ]
    frequencies = Counter(term for _, counts in document_terms for term in wanted if term in counts)
    scores = []
    for chunk_id, counts in document_terms:
        score = sum(math.log1p(len(chunks) / frequencies[term]) * min(counts[term], 2) * min(amount, 2)
                    for term, amount in wanted.items() if term in counts)
        if score:
            scores.append((score / math.sqrt(sum(counts.values())), chunk_id))
    scores.sort(key=lambda item: (-item[0], item[1]))
    return [chunk_id for _, chunk_id in scores[:limit]]
