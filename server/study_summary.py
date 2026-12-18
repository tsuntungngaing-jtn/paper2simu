"""Read only committed decision records. Reporting never owns the solver."""
from pathlib import Path
import os
from tempfile import NamedTemporaryFile
from .science_report import replace
from .science_workflow import read, encode
from .study_design import archive


def publish_study(folder, record):
    history=record["history"]
    valid=[t for t in history if "residuals" in t]
    rows=[]
    for i,t in enumerate(history):
        note={}
        if i and i<=len(record.get("decisions",[])):
            path=Path(record["decisions"][i-1])
            if path.resolve().parent==folder.resolve():
                note=read(path)
        agent=note.get("agent",{})
        review=agent.get("critique",{})
        a=review.get("answer",{})
        rows.append(dict(index=i,asset=t["asset"],point=t["point"],decision=t.get("decision"),
                         scores=t.get("scores",{}),design=note.get("design"),method=note.get("method","baseline"),
                         prediction=a.get("prediction"),limitations=a.get("limitation"),
                         evidence=review.get("evidence",{}).get(a.get("citation")),
                         reason=a.get("reason"),agent_override=agent.get("applied",False)))
    if any((r["design"] or {}).get("method")=="MC_EHVI" for r in rows):
        from .pareto_study import investigate
        axes=sorted(set(valid[0]["point"])-{"property_case"}) if valid else []
        turns=investigate(valid,axes,sorted(valid[0]["residuals"])) if valid else []
        replace(folder/"mechanisms.json",encode(turns))
    if os.environ.get("P2S_BO_PYTHON") and valid:
        from .strategy22 import engine
        import time
        end=record.get("deadline_ns") or time.time_ns()
        readings={}
        for t in valid:
            if t.get("folder") and (Path(t["folder"])/"result.dat.h5").is_file():
                readings[t["asset"]]=engine(dict(mode="extrema",folder=t["folder"],asset=t["asset"]),folder,end,False)
        replace(folder/"hotspots.json",encode(readings))
    report=dict(rows=rows,pareto=archive(valid),best=(record.get("best") or {}).get("asset"),
                state=record["state"])
    replace(folder/"parameter-study.json",encode(report))
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    pdfmetrics.registerFont(TTFont("study","C:/Windows/Fonts/msyh.ttc",subfontIndex=0))
    with NamedTemporaryFile(dir=folder,suffix=".pdf",delete=False) as tmp:
        name=tmp.name
    try:
        c=Canvas(name,pagesize=(842,595))
        y=0
        def line(s,color="#123651",size=11):
            nonlocal y
            if y>548:
                c.showPage()
                y=0
            if not y:
                c.setFillColorRGB(.03,.35,.38)
                c.setFont("study",15)
                c.drawString(32,556,"Paper2Simu   /   0.7.0     参数研究      "+str(record["state"]))
                y=72
            c.setFont("study",size)
            c.setFillColor(color)
            c.drawString(32,595-y,str(s)[:68])
            y+=21
            if len(str(s))>68:
                line(str(s)[68:],color,size)
        line("最佳输入   "+str(report["best"]))
        line("未被其他有效解全面超过的轮次    "+", ".join(str(r["index"]) for r in rows if r["asset"] in report["pareto"]))
        for r in rows:
            line(f"第 {r['index']} 轮     {r['method']}     {r['decision']}","#007063",13)
            line("输入   "+str(r["point"]))
            if "property_case" in r["point"]:
                from .material_study import CASES
                line("条件物性    "+CASES[r["point"]["property_case"]])
            if (r["design"] or {}).get("method")=="MC_EHVI":
                d=r["design"]
                line("采集策略   "+d["stage"]+"   有效样本 "+str(d["observations"])+"   探索扩展 "+str(d["plateau"]))
            for k,s in r["scores"].items():
                error=s.get("error")
                e=f"{float(error):.2%}" if error is not None and s.get("mode")=="relative" else str(error)
                line(f"{k}   参考 {s.get('reference')}   实算 {s.get('actual')} {s.get('unit','')}   误差 {e}   {s.get('status')}",
                     "#007063" if s.get("status")=="PASS" else "#ac3919")
            for key,label in (("reason","判断"),("prediction","选前预测"),("limitations","限制")):
                if r[key]:
                    line(label+"   "+r[key])
            if r["evidence"]:
                e=r["evidence"]
                line("引用   "+str(e.get("book") or e.get("pack"))+"   "+str(e.get("locator") or e.get("page")))
        c.save()
        os.replace(name,folder/"parameter-study.pdf")
    finally:
        Path(name).unlink(missing_ok=True)
