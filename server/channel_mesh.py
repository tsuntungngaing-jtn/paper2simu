"""Conformal structured hexahedra. Fluent face normal points toward c0."""
from collections import defaultdict


def write_mesh(p,path):
    nx,ny,nf,ns=p["cells"]
    nz=nf+ns
    b=p["base_m"]
    def node(i,j,k):
        return 1+i+(nx+1)*(j+(ny+1)*k)
    def cell(i,j,k):
        return 1+i+nx*(j+ny*k)
    faces=defaultdict(list)
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                c=cell(i,j,k)
                for axis,(pos,count,stride) in enumerate(((i,nx,1),(j,ny,nx),(k,nz,nx*ny))):
                    for end in ([0,1] if pos==count-1 else [0]):
                        pts=[]
                        for a,t in [(0,0),(1,0),(1,1),(0,1)]:
                            xyz=[i,j,k]
                            xyz[axis]+=end
                            xyz[(axis+1)%3]+=a
                            xyz[(axis+2)%3]+=t
                            pts.append(node(*xyz))
                        if end:
                            pts.reverse()
                        if end or pos==0:
                            other=0
                            name="outer" if k>=ns else "baseouter"
                            if axis==0 and k>=ns:
                                name="outlet" if end else "inlet"
                            if axis==2 and not end:
                                name="heater"
                        else:
                            other=c-stride
                            name="baseint" if k<ns else "liquidint"
                            if axis==2 and k==ns:
                                name="contact"
                        faces[name].append((*pts,c,other))
    kinds={"inlet":(10,"velocity-inlet"),"outlet":(5,"pressure-outlet"),
           "baseint":(2,"interior"),"liquidint":(2,"interior"),"contact":(3,"wall")}
    count=sum(map(len,faces.values()))
    with path.open("x",encoding="ascii") as out:
        def line(s):
            print(s,file=out)
        n=node(nx,ny,nz)
        line('(0 "Water channel with silicon base")')
        line('(2 3)')
        line(f'(10 (0 1 {n:x} 0 3))')
        line(f'(12 (0 1 {nx*ny*nz:x} 0))')
        line(f'(13 (0 1 {count:x} 0))')
        line(f'(10 (1 1 {n:x} 1 3)(')
        for k in range(nz+1):
            z=b*k/ns if k<=ns else b+p["height_m"]*(k-ns)/nf
            for j in range(ny+1):
                for i in range(nx+1):
                    line(f'{p["length_m"]*i/nx} {p["width_m"]*j/ny} {z}')
        line('))')
        line(f'(12 (2 1 {nx*ny*ns:x} 1 4))')
        line(f'(12 (3 {nx*ny*ns+1:x} {nx*ny*nz:x} 1 4))')
        names=[(2,"solid","base"),(3,"fluid","liquid")]
        first=1
        for zone,(key,rows) in enumerate(faces.items(),4):
            kind,label=kinds.get(key,(3,"wall"))
            names.append((zone,label,key))
            line(f'(13 ({zone:x} {first:x} {first+len(rows)-1:x} {kind:x} 4)(')
            for row in rows:
                line(" ".join(f"{v:x}" for v in row))
            line('))')
            first+=len(rows)
        for index,label,name in names:
            line(f'(45 ({index} {label} {name})())')
    return dict(cells=nx*ny*nz,faces=count,nodes=n)
