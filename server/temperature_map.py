"""Fluent single-partition HDF5 cell and boundary extrema. Only matching pairs."""
import numpy as np
from pathlib import Path
import json

def chunks(group,size):
    v=np.full(size,np.nan)
    for d in group.values():
        low=int(d.attrs['minId'][0])-1
        high=int(d.attrs['maxId'][0])
        if low<0 or high>size or high-low!=d.size or not np.isnan(v[low:high]).all():
            raise ValueError("bad or overlapping HDF5 extent")
        v[low:high]=d[:].reshape(-1)
    return v

def track(folder):
    import h5py,hashlib
    p=Path(folder)
    for name,sha in json.loads((p/'saved.json').read_bytes()).items():
        if hashlib.sha256((p/name).read_bytes()).hexdigest()!=sha:
            raise ValueError("changed native pair")
    with h5py.File(p/'result.cas.h5','r') as c,h5py.File(p/'result.dat.h5','r') as d:
        mesh=c['meshes/1']
        def zones(group):
            z=mesh[group+'/zoneTopology']
            return [(k,int(l)-1,int(h)) for k,l,h in zip(z['name'][0].decode().split(';'),z['minId'],z['maxId'])]
        faces=zones('faces')
        cells=zones('cells')
        nf=max(h for _,_,h in faces)
        nc=max(h for _,_,h in cells)
        xyz=mesh['nodes/coords/1'][:]*1000
        polys=mesh['faces/nodes/1']
        size=polys['nnodes'][:].astype(int)
        ids=polys['nodes'][:].astype(int)-1
        if len(size)!=nf or size.sum()!=len(ids) or ids.min()<0 or ids.max()>=len(xyz):
            raise ValueError("unsupported connectivity")
        loc=np.add.reduceat(xyz[ids],np.r_[0,size.cumsum()[:-1]],axis=0)/size[:,None]
        # A tetrahedron centroid is the mean of its four triangular face centroids.
        acc=np.zeros((nc,3))
        count=np.zeros(nc,dtype=int)
        for side in ('c0','c1'):
            values=chunks(mesh['faces/'+side],nf)
            good=np.isfinite(values)&(values>0)
            ix=values[good].astype(int)-1
            np.add.at(acc,ix,loc[good])
            np.add.at(count,ix,1)
        if not np.all(count==4) or not np.all(size==3):
            raise ValueError("only tetrahedral meshes supported")
        root=d['results/1/phase-1']
        out={}
        for part,groups,coords in [('faces',faces,loc),('cells',cells,acc/4)]:
            t=chunks(root[part+'/SV_T'],len(coords))
            for name,l,h in groups:
                if np.isnan(t[l:h]).all():continue
                if not np.isfinite(t[l:h]).all():raise ValueError("partial zone")
                z={}
                for tag,fun in [('hot',np.argmax),('cold',np.argmin)]:
                    i=l+int(fun(t[l:h]))
                    z[tag]=dict(id=i+1,K=float(t[i]),xyz_mm=coords[i].tolist())
                out[part+'/'+name]=z
        actual={k:v[0] for item in json.loads((p/'readback.json').read_bytes())['raw'] for k,v in item.items()}
        for tag,key in [('hot','tmax'),('cold','tmin')]:
            if abs(out['faces/heater'][tag]['K']-actual[key])>1e-3:
                raise ValueError("heater readback mismatch")
        return out

if __name__=='__main__':
    import sys
    print(json.dumps(track(sys.argv[1]),allow_nan=False))
