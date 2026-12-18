import sys,json
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server.assumption_search import retain,loss
d=json.loads(Path(sys.argv[1]).read_bytes())
a,b=d['before'],d['after']
for t in (a,b):
    t['residuals']=loss(t['scores'])
pdfmetrics.registerFont(TTFont('cn','C:/Windows/Fonts/msyh.ttc'))
c=Canvas(sys.argv[2],pagesize=(842,595))
def text(x,y,s,size=11,col='#173653'):
    while pdfmetrics.stringWidth(str(s),'cn',size)>800-x and size>6:size-=.5
    c.setFillColor(HexColor(col));c.setFont('cn',size);c.drawString(x,595-y,str(s))
def page():
    text(36,36,'PAPER2SIMU    /    0.7.0      +      参数研究     •     '+d['title'],14)
    text(36,61,d['context'],10)
page()
y=99
for k,v in a['point'].items():
    if y>480:c.showPage();page();y=99
    text(36,y,k);text(235,y,str(v)+'     →     '+str(b['point'][k]),12,'#007767' if v!=b['point'][k] else '#53687a');y+=23
if y>311:c.showPage();page();y=99
def header(y):
    for x,s in zip([36,175,275,370,465,550,644],['指标','论文','基准','更新','原误差','新误差','新误差 / 容差']):
        text(x,y,s)
header(y+20);y+=51
for k,t in a['scores'].items():
    if y>465:c.showPage();page();header(98);y=130
    u=b['scores'][k]
    if any(t.get(i)!=u.get(i) for i in ['reference','mode','abs_tol']):raise ValueError('changed target')
    def err(r):
        z=abs(float(r['residuals'][k]))
        return f'{15*z:.3f}%' if t['mode']!='absolute' else f"{z*float(t['abs_tol']):.4g}"
    for x,s in zip([36,175,275,370,465,550],[d.get('labels',{}).get(k,k),t['reference'],f"{float(t['actual']):.6g}",f"{float(u['actual']):.6g}",err(a),err(b)]):text(x,y,s)
    z=abs(float(b['residuals'][k]))
    c.setFillColor(HexColor('#008878' if z<1 else '#cc562f'));c.rect(644,595-y, min(150,15*z),9,fill=1,stroke=0)
    c.line(659,595-y-3,659,595-y+12);y+=33
text(36,510,'保留更新' if retain(a,b) else '回退至基准',17)
text(222,510,'黑线为容差，条形最长显示 10 倍。逐项按未舍入误差判断。')
text(36,539,d.get('reason',''))
text(36,565,'记录    '+str(a['asset'])+'   →   '+str(b['asset']),8)
c.save()
