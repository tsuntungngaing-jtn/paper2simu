"""Render one or more recorded plans. No solver or CLI requests."""
from pathlib import Path
import sys,json,html
import pymupdf as pdf

def render(paths,output):
    doc=pdf.open()
    for path in paths:
        record=json.loads(Path(path).read_bytes())
        if record.get("state")!="RECORDED":raise ValueError("incomplete plan")
        for row in record["rows"]:
            i=row["request"]["issue"]
            a=row["reply"]
            def esc(x):return html.escape(str(x))
            lines=[("问题",i['question']),("初检知识卡"," / ".join(h['id'] or "无编号" for h in i['knowledge']['hits']) or "未命中"),
                ("复查检索词",a['query']),("复查命中"," / ".join(h.get('id') or "无编号" for h in row['followup']['hits']) or "未命中"),
                ("建议引用",a['card_id'] or "未采纳为修改依据"),("假设",a["hypothesis"]),("替代解释",a["alternative"]),
                ("适用依据",a["basis"]),("固定项",a["fixed"]),("最小试验",a["model_test"]),("预期",a["prediction"]),
                ("否定条件",a["falsifier"]),("下一步",a["next_check"])]
            for start in range(0,len(lines),7):
                page=doc.new_page(width=595,height=842)
                page.draw_rect((0,0,595,9),color=None,fill=(.02,.39,.42))
                title="条件试算建议" if row['decision']=="CONDITIONAL_PROPOSAL" else "待核实"
                body='<div class="cap">PAPER2SIMU  /  R4 &nbsp;·&nbsp; '+esc(row['request']['case'])+'</div><h1>'+title+'　'+esc(i["field"])+'</h1><p>首算前评审 · 不授予求解权限 · 未产生原生结果</p>'
                body+=''.join('<div class="item"><b>'+k+'</b><br>'+esc(v)+'</div>' for k,v in lines[start:start+7])
                fit=page.insert_htmlbox((37,36,558,784),body,css="*{font-family:sans-serif;color:#183448} .cap,b{color:#006966;font-size:11pt} h1{font-size:19pt} p{color:#526979;font-size:10pt} .item{font-size:11pt;line-height:1.45;margin-top:12pt;border-top:1px solid #d2e0e2;padding-top:6pt}",scale_low=.72)
                if fit[0]<0:raise ValueError("page overflow, review source JSON")
                page.insert_text((39,811),"PLAN  "+record["key"][:24]+"   /   "+str(len(doc)),fontsize=9)
    if not len(doc) or Path(output).exists():raise ValueError("empty report or destination exists")
    doc.subset_fonts()
    doc.save(output,garbage=4,deflate=True)

if __name__=="__main__":render(sys.argv[2:],sys.argv[1])
