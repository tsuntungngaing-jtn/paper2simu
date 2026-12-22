"""Check prefix masking and synthetic faults on a read-only field archive."""
import sys, json, copy
from pathlib import Path

import archive_readonly as replay
import zipfile
from server import response_evidence as e
archive,field,plan=map(Path,sys.argv[1:])
data=json.loads(plan.read_bytes())['024']
fields=json.loads(field.read_bytes())
with zipfile.ZipFile(archive) as z:
 h=json.loads(z.read(next(k for k in z.namelist() if k.endswith('/improvement.json'))))['history']
 actual=replay.blind_sequence(h,data["adjustable"])
 for i in range(len(h)):
  changed=copy.deepcopy(h[:i+1])
  changed[-1]['point']={}
  changed[-1]['decision']='REDACTED'
  changed[-1]['events']['reopen']='HIDDEN'
  changed[-1]['scores']={}
  blind=replay.blind_sequence(changed,data["adjustable"])[-1]
  assert all(blind[k]==actual[i][k] for k in ('test','offline_proposal','planner'))
 print(len(h),'prefixes unchanged when hiding current point, scores, decision, reopen and dropping all future trials')
 # Isolated counterfactuals: preserve the archive, perturb one input at a time.
 for t in h:
  key=t['asset']
  b=json.loads(z.read(data['assets'][key]['status_key']))
  raw=fields[key]['raw']
  def check(n=b,r=raw):
   return e.compare(data['conditions'],data['metrics'],n,data['reports'],r,t['scores'],True)['issues']
  assert 'heater: native / saved' in check(r=dict(raw,qheater=raw['qheater']*.8))
  assert 'inlet_k: paper / native' in check(n=dict(b,inlet_k=b['inlet_k']+1))
  assert 'inlet_k: native / saved' in check(r=dict(raw,tin=raw['tin']+1))
 print(len(h),'per-asset perturbations each for saved heat rate, native inlet and saved inlet recognized')
