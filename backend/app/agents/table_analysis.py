"""Bounded descriptive statistics for local CSV/TSV files, without model calls."""
from __future__ import annotations

import csv
import io
import math
from html import escape
from pathlib import Path

import numpy as np

MISSING = {"", "n/a", "na", "nan", "null", "none"}


def _format(value) -> str:
    if value is None:
        return "—"
    if not math.isfinite(value):
        return "超出范围"
    return f"{value:.6g}"


def analyze(path: Path) -> tuple[str, dict[str, str]]:
    if path.suffix.lower() not in {".csv", ".tsv"} or not path.is_file():
        raise ValueError("请选择工作区内的 CSV 或 TSV 文件。")
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("本地统计支持不超过 16 MiB 的表格。")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="gb18030")
    rows = csv.reader(io.StringIO(text), delimiter="\t" if path.suffix.lower() == ".tsv" else ",", strict=True)
    header = next(rows, [])
    if not 1 <= len(header) <= 256:
        raise ValueError("表格须含表头且不超过 256 列。")
    cols = [[] for _ in header]
    missing = [0] * len(header)
    count = 0
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            raise ValueError(f"第 {rows.line_num} 行与表头列数不一致，请检查分隔符和引号。")
        count += 1
        if count * len(header) > 1_000_000:
            raise ValueError("本地统计支持至多 100 万个单元格。")
        for idx, cell in enumerate(row):
            value = cell.strip()
            if value.casefold() in MISSING:
                missing[idx] += 1
                continue
            try:
                number = float(value)
            except ValueError:
                continue
            if math.isfinite(number):
                cols[idx].append(number)
    if not count:
        raise ValueError("表格没有数据行。")

    out = io.StringIO()
    writer = csv.writer(out)
    fields = ["字段", "类型", "非缺失", "缺失", "均值", "样本标准差", "最小值", "Q1", "中位数", "Q3", "最大值"]
    fields.append("列缺失率")
    writer.writerow(fields)
    report = ["# 本地数据概览", "", f"{count} 行 · {len(header)} 列 · 缺失 {sum(missing)} 个单元格",
              "", "空值、N/A、NA、NaN、Null、None 按缺失处理。仅对非缺失值均为有限数值的列计算统计量。标准差采用 n−1 分母。",
              "", "| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
    bars = []
    highlights = []
    numeric = 0
    for i, values in enumerate(cols):
        label = " ".join(header[i].split()) or f"列 {i+1}"
        n = count - missing[i]
        kind = "空列" if not n else "文本或混合"
        stats = [None] * 7
        if values and len(values) == n:
            kind = "数值"
            numeric += 1
            with np.errstate(over="ignore", invalid="ignore"):
                stats = [np.mean(values), np.std(values, ddof=1) if n > 1 else None,
                         *np.percentile(values, [0, 25, 50, 75, 100])]
        ratio = missing[i] / count
        data = [kind, str(n), str(missing[i]), *map(_format, stats), f"{ratio:.2%}"]
        if i < 10:
            highlights.append(f"{label[:60]}：非缺失 {n}，缺失 {missing[i]}/{count}（{ratio:.2%}）"
                              + (f"，均值 {_format(stats[0])}" if kind == "数值" else ""))
        writer.writerow([("'" if label.startswith(("=", "+", "-", "@")) else "") + label, *data])
        safe = escape(label).replace("|", r"\|")
        report.append("| " + " | ".join([safe, *data]) + " |")
        y = 62 + 28 * i
        bars.append(f'<text x="18" y="{y+13}">{i+1} · {escape(label[:14])}</text>'
                    f'<rect x="265" y="{y}" width="400" height="15" rx="3" fill="#e2e8f0"/>'
                    f'<rect x="265" y="{y}" width="{400*ratio:.2f}" height="15" rx="3" fill="#0284c7"/>'
                    f'<text x="686" y="{y+13}">{ratio:.1%}</text>')
    height = 78 + 28 * len(cols)
    chart = (f'<svg xmlns="http://www.w3.org/2000/svg" width="780" height="{height}" viewBox="0 0 780 {height}">'
             '<rect width="100%" height="100%" fill="white"/><g font-family="sans-serif" font-size="13" fill="#0f172a">'
             '<text x="18" y="34" font-size="18" font-weight="bold">各字段缺失率</text>'
             + "".join(bars) + "</g></svg>")
    summary = (f"本地统计完成。共 **{count} 行、{len(header)} 列**，其中 {numeric} 列为数值列。"
               f"全表缺失 {sum(missing)} 个单元格（{sum(missing)/(count*len(header)):.1%}）。\n\n"
               "按列核算（分母为数据行数，最多展示前 10 列）\n\n- " + "\n- ".join(highlights))
    return summary, {"profile.md": "\n".join(report), "statistics.csv": out.getvalue(), "missing.svg": chart}
