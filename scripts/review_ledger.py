"""Export a task audit without starting workers or changing original checkpoints."""
from pathlib import Path
import argparse,hashlib,json,sys,shutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server.round_review import annotate
from scripts.round_pdf import render,read

def export(source,target,fields=None):
    import tempfile
    source=Path(source).resolve()
    target=Path(target).resolve()
    data=read(source)
    history=data['history']
    if 'round_reviews' not in data:
        # retrospective, never presented as original agent activity
        annotate(source.parent,{},history)
        data['round_reviews']=[dict(t.pop('review'),origin='RETROSPECTIVE') for t in history]
    data['original_hash']=hashlib.sha256(source.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as name:
        temp=Path(name)
        for ref in data.get('decisions',[]):
            item=source.parent/str(ref).replace(chr(92),'/').split('/')[-1]
            if item.suffix=='.json' and item.is_file() and not item.is_symlink() and item.name not in ('improvement.json','round-evidence.json'):
                shutil.copyfile(item,temp/item.name)
        side=source.with_name('round-evidence.json')
        if side.is_file() and not side.is_symlink():shutil.copyfile(side,temp/side.name)
        snapshot=temp/'improvement.json'
        snapshot.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
        return render(snapshot,target,fields)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('ledger',type=Path)
    p.add_argument('pdf',type=Path)
    p.add_argument('--fields',type=Path)
    args=p.parse_args()
    audit=export(args.ledger,args.pdf,args.fields)
    print(len(audit['details']),audit['gaps'])
