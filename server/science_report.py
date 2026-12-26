"""Generate case-specific reports and retain every scientific decision snapshot."""

import html
import json
import os
from tempfile import NamedTemporaryFile

COLUMNS = ["阶段", "责任模块", "工作", "状态", "证据或缺项", "下一步"]


def text(item):
    if item is None or item == "":
        return "—"
    if isinstance(item, dict):
        labels = {
            "value": "数值",
            "source": "出处",
            "basis": "依据",
            "kind": "类型",
            "reason": "原因",
            "unit": "单位",
            "reference": "参考",
            "definition": "定义",
            "evidence": "证据",
            "actual": "实测",
            "status": "状态",
            "action": "行动",
            "domain": "领域",
            "error": "误差",
        }
        return (
            " · ".join(text(labels.get(k, k)) + " " + text(v) for k, v in item.items())
            or "—"
        )
    if isinstance(item, list):
        return " / ".join(text(x) for x in item if x is not None) or "—"
    if not isinstance(item, str):
        item = str(item)
    return html.escape(item, quote=False).replace("|", "&#124;").replace("\n", " ")


def table(columns, rows):
    def line(items):
        return "| " + " | ".join(map(text, items)) + " |"

    return "\n".join(
        [line(columns), line(["---"] * len(columns))] + [line(row) for row in rows]
    )


def markdown(r, doc):
    pairing = doc.get("comparison")
    if not pairing or (isinstance(pairing, str) and not pairing.strip()):
        pairing = "未指定，禁止推断两轮改善"
    parts = [
        f"# {text(r['paper'])} · {text(r['case'])} 复刻报告",
        f"**指标结论 {r['verdict']}**　原生状态 {r['native_state']}　累计提交 {r['submitted']}",
        "科研跟进 " + text(r.get("review_handoff", {}).get("action")),
        *(["数值验证 " + text(r["verification"]["status"])] +
          ["- " + text(g) for g in r["verification"]["gaps"]] if r.get("verification") else []),
        "条件输入 " + text(r["conditional"]) + "　模型输入 " + text(r["model"]),
        "## 下一步",
        "\n".join("- " + text(x) for x in r["next"]),
        "## 模块进度",
        table(
            COLUMNS,
            (
                [
                    s[k]
                    for k in ("id", "owner", "module", "status", "evidence", "action")
                ]
                for s in r["stages"]
            ),
        ),
        "## 工况配对",
        text(pairing),
        "## 参数依据及备选",
        table(
            ["参数", "单位", "优先方案及出处", "备选顺序", "排除原因", "条件性"],
            (
                [
                    n,
                    i["unit"],
                    i["selected"],
                    i["alternatives"],
                    i["rejected"],
                    i["conditional"],
                ]
                for n, i in r["inputs"].items()
            ),
        ),
        "## 原文标注与可调整假设",
        "图文线索须复核原图和工况。空范围不用于连续搜索。",
        table(
            ["参数", "图文线索与核实状态", "有依据的假设区间"],
            ([n, i.get("source_trace"), i.get("variable")] for n, i in r["inputs"].items()),
        ),
        "## 检索记录",
        "检索命中仅供核页。历史经验只传递方法。",
    ]
    for name, q in r["searches"].items():
        parts += [
            "### " + text(name) + " · L" + str(q["level"]) + " · " + text(q["query"]),
            table(
                ["知识包", "原书", "证据编号", "关系", "原页或章节", "摘要"],
                (
                    [
                        h["pack"],
                        h["book"],
                        h["id"],
                        h["relation"],
                        h.get("page", h.get("pages", h.get("chapter"))),
                        h.get("summary"),
                    ]
                    for h in q["hits"]
                ),
            ),
            "页码线索（待核原页） " + text(q.get("page_leads", [])),
            "采纳记录 " + text(r["inputs"].get(name, {}).get("reference_use")),
            "经验 "
            + text(q["methods"])
            + "　异常 "
            + text(q["warnings"])
            + "　"
            + text(q.get("fallback")),
        ]
    parts += [
        "## 逐指标对标",
        table(
            [
                "指标",
                "定义",
                "单位",
                "论文",
                "原生",
                "误差（相对值用小数）",
                "口径",
                "结论",
                "原因",
            ],
            (
                [n]
                + [
                    v.get(k)
                    for k in (
                        "definition",
                        "unit",
                        "reference",
                        "actual",
                        "error",
                        "mode",
                        "status",
                        "reason",
                    )
                ]
                for n, v in r["metrics"].items()
            ),
        ),
        "## 整改队列",
        table(
            ["顺序", "领域", "措施"],
            ([j, k["domain"], k["action"]] for j, k in enumerate(r["queue"], 1)),
        ),
        "已尝试 " + text(r["attempts"]),
        "## 逐轮科研取舍",
        table(
            ["轮次", "问题分析", "假设", "知识依据", "试算", "优化目标及约束", "取舍理由", "未验证项"],
            (
                [row.get(key) for key in (
                    "round", "analysis", "hypothesis", "basis", "trial",
                    "objective", "decision", "unknown",
                )]
                for row in (doc.get("research_rounds") or [])
                if isinstance(row, dict)
            ),
        ) if isinstance(doc.get("research_rounds"), list) and doc["research_rounds"]
        else "未提供逐轮记录",
        "## 分模块复盘",
    ]
    for s in r["stages"]:
        note = doc.get("notes", {}).get(s["id"], {})
        parts += [
            "### " + s["id"] + " " + s["module"] + " · " + s["owner"],
            table(
                ["项目", "记录"],
                [
                    ["执行状态", s["status"]],
                    ["发现的问题", note.get("problem")],
                    ["依据与产物", s["evidence"]],
                    ["方案及选择理由", note.get("decision")],
                    ["备选及切换条件", note.get("fallback")],
                    ["实际操作与回执", note.get("receipt")],
                    ["尚未验证", note.get("unknown")],
                    ["下一步", s["action"]],
                ],
            ),
        ]
    return "\n\n".join(parts) + "\n"


def replace(path, data):
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as fp:
        fp.write(data)
    os.replace(fp.name, path)


def publish(folder, r, doc):
    history = folder / "history"
    history.mkdir(exist_ok=True)
    data = json.dumps(
        dict(r, notes=doc.get("notes", {})),
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )
    md = markdown(r, doc)
    with (history / (str(r["timestamp_ns"]) + ".json")).open(
        "x", encoding="utf-8"
    ) as fp:
        fp.write(data)
    replace(folder / "report.json", data)
    replace(folder / "report.md", md)
    rows = "".join(
        "<details><summary>"
        + text(s["id"] + "　" + s["owner"] + "　" + s["module"] + "　" + s["status"])
        + "</summary><p>"
        + text(s["action"])
        + "</p><pre>"
        + text(s["evidence"])
        + "</pre></details>"
        for s in r["stages"]
    )
    replace(
        folder / "index.html",
        """<!doctype html><html lang="zh"><meta charset="utf-8"><title>复刻进度</title>
<style>body{background:#f0f5f7;color:#123348;max-width:1040px;margin:4% auto;font:16px/1.65 system-ui}
details{background:white;border-left:4px solid #178574;padding:14px;margin:8px}summary{cursor:pointer;font-weight:600}
pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#006572}</style><h1>"""
        + text(r["paper"] + " / " + r["case"])
        + " · "
        + text(r["verdict"])
        + "</h1><p>"
        + text(r["next"])
        + '</p><a href="report.md">完整报告</a> · <a href="report.json">数据</a>'
        + rows
        + "</html>",
    )
