"""Offline straight-tube input. No vendor import, enrollment or release."""
import argparse
import csv
import json
import math
from pathlib import Path

from .fyp_legacy import direct, require, sha


def section(radius,n,rings,first):
    """Square core with a graded O-grid. Quads are CCW looking from +z."""
    require(type(n) is int and type(rings) is int and 2<=n<=128 and 2<=rings<=256
            and 0<first<radius*.3/rings,"invalid radial resolution")
    half=radius*.45
    points=[(half*(2*i/n-1),half*(2*j/n-1)) for j in range(n+1) for i in range(n+1)]
    def idx(i,j):
        return i+(n+1)*j
    cells=[(idx(i,j),idx(i+1,j),idx(i+1,j+1),idx(i,j+1)) for j in range(n) for i in range(n)]
    prev=([idx(i,0) for i in range(n)]+[idx(n,i) for i in range(n)]
          +[idx(n-i,n) for i in range(n)]+[idx(0,n-i) for i in range(n)])
    rays=[]
    for k in prev:
        x,y=points[k]
        r=math.hypot(x,y)
        lo,hi=1.,max(2.,(radius/first)**(1/(rings-1)))
        for _ in range(60):
            mid=(lo+hi)/2
            if first*(mid**rings-1)/(mid-1)>radius-r:
                hi=mid
            else:
                lo=mid
        rays.append((x/r,y/r,hi))
    for layer in reversed(range(rings)):
        new=[]
        for x,y,g in rays:
            r=radius-first*(g**layer-1)/(g-1)
            new.append(len(points))
            points.append((r*x,r*y))
        for i in range(len(prev)):
            cells.append((prev[i-1],new[i-1],new[i],prev[i]))
        prev=new
    edges={}
    area=0
    for c,quad in enumerate(cells,1):
        for j,a in enumerate(quad):
            b=quad[(j+1)%4]
            x,y=points[a]
            u,v=points[b]
            s,t=points[quad[j-1]]
            require((u-x)*(t-y)>(v-y)*(s-x),"inverted cell")
            area+=(x*v-y*u)/2
            if (b,a) in edges:
                require(edges[b,a][1]==0,"nonmanifold edge")
                edges[b,a][1]=c
            else:
                require((a,b) not in edges,"repeated edge")
                edges[a,b]=[c,0]
    require(sum(not d for c,d in edges.values())==4*n,"open tube section")
    return points,cells,edges,area


def mesh(cfg,path):
    length,radius=cfg["length_m"],cfg["diameter_m"]/2
    nz=cfg["axial"]
    require(0<length<math.inf and type(nz) is int and 1<=nz<=10000,"axial geometry")
    pts,cells,edges,area=section(radius,cfg["core"],cfg["rings"],cfg["first_layer_m"])
    nc,np=len(cells),len(pts)
    nw=4*cfg["core"]
    nf=(nz+1)*nc+nz*len(edges)
    require(nz*nc<=5000000,"oversize offline mesh")
    with path.open("x",encoding="ascii") as out:
        def emit(line):
            print(line,file=out)
        emit(f"(2 3)\n(10 (0 1 {np*(nz+1):x} 0 3))\n(12 (0 1 {nc*nz:x} 0))\n(13 (0 1 {nf:x} 0))")
        emit(f"(10 (1 1 {np*(nz+1):x} 1 3)(")
        for k in range(nz+1):
            for x,y in pts:
                emit(f"{x:.16g} {y:.16g} {length*k/nz:.16g}")
        emit(f"))\n(12 (2 1 {nc*nz:x} 1 4))\n(45 (2 fluid liquid)())")
        def faces(zone):
            # Fluent face normal points into c0, as in channel_mesh.
            if zone in (3,4,5):
                for k in (range(1,nz) if zone==3 else [0 if zone==4 else nz]):
                    for c,q in enumerate(cells,1):
                        ids=[a+1+k*np for a in q]
                        if k==nz:
                            yield (*reversed(ids),c+(k-1)*nc,0)
                        else:
                            yield (*ids,c+k*nc,c+(k-1)*nc if k else 0)
            if zone in (3,6):
                for k in range(nz):
                    for (a,b),(c,d) in edges.items():
                        if bool(d)==(zone==3):
                            i,j=a+1+k*np,b+1+k*np
                            yield (i,i+np,j+np,j,c+k*nc,d+k*nc if d else 0)
        first=1
        for zone,kind,label,name,count in [(3,2,"interior","inside",nf-2*nc-nw*nz),
                (4,10,"velocity-inlet","inlet",nc),(5,5,"pressure-outlet","outlet",nc),
                (6,3,"wall","heated",nw*nz)]:
            emit(f"(13 ({zone:x} {first:x} {first+count-1:x} {kind:x} 4)(")
            seen=0
            for row in faces(zone):
                emit(" ".join(format(v,"x") for v in row))
                seen+=1
            require(count==seen,"incorrect face count")
            emit(f"))\n(45 ({zone} {label} {name})())")
            first+=count
    return dict(cells=nz*nc,nodes=np*(nz+1),faces=nf,area_m2=area,
                relative_area_deficit=1-area/(math.pi*radius**2),sha256=sha(path))


def prepare(source,pin,folder):
    require(sha(direct(source))==pin,"changed tube specification")
    cfg=json.loads(source.read_bytes())
    data=direct(Path(cfg["frozen_csv"]))
    require(sha(data)==cfg["frozen_sha256"],"changed frozen cases")
    with data.open(encoding="utf-8-sig") as f:
        rows=list(csv.DictReader(f))
    require(rows and len({float(r["Re"]) for r in rows})==len(rows),"duplicate or empty cases")
    cases=[]
    for row in rows:
        u=float(row["Re"])*cfg["mu"]/(cfg["rho"]*cfg["diameter_m"])
        require(0<u<math.inf,"bad inlet")
        cases.append(dict(frozen=row,velocity_m_s=u))
    folder.mkdir(exist_ok=False)
    grid=mesh(cfg,folder/"tube.msh")
    result=dict(state="MESH_ONLY",source_sha256=pin,inputs=cfg,mesh=grid,cases=cases,
                license="NOT_CHECKED_OUT",native_case="NOT_BUILT",submissions=0)
    (folder/"inputs.json").write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf8")
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("sha256")
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    print(json.dumps(prepare(args.source.absolute(),args.sha256,args.output)["mesh"]))
