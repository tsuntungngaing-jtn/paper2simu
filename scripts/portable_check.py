from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server.science_inputs import lookup
tests=[('摩擦因子','PC9K1E'),('测压截面','PC9K2E'),('歧管分流','PC9K3E'),('混合杯温度','PC9K4E'),('微通道压降','KandE'),('三通局阻','IdelE'),('矩形通道','LondonE'),('解验证','RoyE'),('Fluent 23.1 flux_1_child','settings_231E'),('Fluent 24.2 flux_1_child','settings_242E'),('Fluent 22.2 flux_1_child',None),('noSuchTopicXYZ',None)]
for query,want in tests:
    hits=lookup(Path.cwd(),{},query,'solver',4)['hits']
    got=hits[0]['id'] if hits else None
    if got!=want:raise ValueError((query,got,want))
print(len(tests),'checks passed')
