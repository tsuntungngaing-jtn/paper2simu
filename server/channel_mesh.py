"""Conformal structured hexahedra. Fluent face normal points toward c0."""
from collections import defaultdict


def write_mesh(p,path):
    if "cad" in p:
        from .cad_route import generate
        return generate(p,path)
    nx,ny,nf,ns=p["cells"]
    nz=nf+ns
    b=p["base_m"]
    def node(i,j,k):
        return 1+i+(nx+1)*(j+(ny+1)*k)
    solid_end=nx*ny*ns
    ids=None
    if "program" in p:
        from .geometry_program import volume
        grid,layout,_,solid=volume(**p["program"],return_solid=True)
        if layout!=p["layout"]:
            raise ValueError("changed material layout")
        solid_end=layout["solid_cells"]
        ids=[]
        low,high=0,solid_end
        for water,metal in zip(grid.ravel(order="F"),solid.ravel(order="F")):
            if water:
                high+=1
                ids.append(high)
            elif metal:
                low+=1
                ids.append(low)
            else:
                ids.append(0)
    elif "geometry" in p:
        from .array_geometry import layout
        xy,mask=layout(p)
        solid_end+=nf*len(mask)
        ids=[]
        low,high=0,solid_end
        for k in range(nz):
            for j in range(ny):
                for i in range(nx):
                    if k<ns or (i,j) in mask:
                        low+=1
                        ids.append(low)
                    else:
                        high+=1
                        ids.append(high)
    def cell(i,j,k):
        index=i+nx*(j+ny*k)
        return ids[index] if ids else index+1
    layout=p.get("layout",{})
    zones=layout.get("zones",{})
    void_wall=p.get("program",{}).get("spec",{}).get("void_wall","outer")
    edges=p.get("program",{}).get("spec",{}).get("edges_mm",{})
    hx,ex,hy,ey=layout.get("heater_cells",[0,nx,0,ny])
    faces=defaultdict(list)
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                c=cell(i,j,k)
                if not c:
                    continue
                for axis,(pos,count,stride) in enumerate(((i,nx,1),(j,ny,nx),(k,nz,nx*ny))):
                    index=i+nx*(j+ny*k)
                    ends=(0,1) if pos==count-1 or (ids and not ids[index+stride]) else (0,)
                    for end in ends:
                        pts=[]
                        for a,t in [(0,0),(1,0),(1,1),(0,1)]:
                            xyz=[i,j,k]
                            xyz[axis]+=end
                            xyz[(axis+1)%3]+=a
                            xyz[(axis+2)%3]+=t
                            pts.append(node(*xyz))
                        if end:
                            pts.reverse()
                        if (end and pos<count-1) or (not end and pos and ids and not ids[index-stride]):
                            other=0
                            name=void_wall if c>solid_end else "baseouter"
                        elif end or pos==0:
                            other=0
                            name="outer" if c>solid_end else "baseouter"
                            if "program" in p and c>solid_end:
                                name=layout["faces"]["xyz"[axis]+"-+"[end]]
                            elif axis==0 and c>solid_end:
                                name="outlet" if end else "inlet"
                            side="xyz"[axis]+"-+"[end]
                            zone=layout.get("faces",{}).get(side)
                            if c<=solid_end and zones.get(zone,{}).get("role")=="symmetry":
                                name=zone+"-solid"
                            if axis==2 and not end and hx<=i<ex and hy<=j<ey:
                                name="heater"
                        else:
                            other=ids[i+nx*(j+ny*k)-stride] if ids else c-stride
                            name="baseint" if c<=solid_end else "liquidint"
                            if (c<=solid_end)!=(other<=solid_end):
                                name="contact"
                                if c<=solid_end:
                                    faces[name].append((*reversed(pts),other,c))
                                    continue
                        faces[name].append((*pts,c,other))
    kinds={"inlet":(10,"velocity-inlet"),"outlet":(5,"pressure-outlet"),
           "baseint":(2,"interior"),"liquidint":(2,"interior"),"contact":(3,"wall")}
    for zone,rule in zones.items():
        kinds[zone]={"inlet":(10,"velocity-inlet"),"outlet":(5,"pressure-outlet"),
                     "wall":(3,"wall"),"symmetry":(7,"symmetry")}[rule["role"]]
        if zone in layout.get("inlet_kg_s",{}):
            kinds[zone]=(20,"mass-flow-inlet")
        if rule["role"]=="symmetry":
            if zone+"-solid" in zones:
                raise ValueError("duplicate symmetry name")
            kinds[zone+"-solid"]=kinds[zone]
    cells=nx*ny*nz-layout.get("void_cells",0)
    used=None
    if layout.get("void_cells"):
        used={v for rows in faces.values() for row in rows for v in row[:4]}
        used={v:i for i,v in enumerate(sorted(used),1)}
    count=sum(map(len,faces.values()))
    with path.open("x",encoding="ascii") as out:
        def line(s):
            print(s,file=out)
        n=len(used) if used else node(nx,ny,nz)
        line('(0 "Water channel with silicon base")')
        line('(2 3)')
        line(f'(10 (0 1 {n:x} 0 3))')
        line(f'(12 (0 1 {cells:x} 0))')
        line(f'(13 (0 1 {count:x} 0))')
        line(f'(10 (1 1 {n:x} 1 3)(')
        for k in range(nz+1):
            z=b*k/ns if k<=ns else b+p["height_m"]*(k-ns)/nf
            if "z" in edges:
                z=edges["z"][k]*.001
            for j in range(ny+1):
                for i in range(nx+1):
                    if used and node(i,j,k) not in used:
                        continue
                    if edges:
                        x=edges["x"][i]*.001 if "x" in edges else p["length_m"]*i/nx
                        y=edges["y"][j]*.001 if "y" in edges else p["width_m"]*j/ny
                        line(f'{x} {y} {z}')
                    elif "geometry" in p:
                        px,py=xy(i,j)
                        line(f'{px} {py} {z}')
                    else:
                        line(f'{p["length_m"]*i/nx} {p["width_m"]*j/ny} {z}')
        line('))')
        line(f'(12 (2 1 {solid_end:x} 1 4))')
        line(f'(12 (3 {solid_end+1:x} {cells:x} 1 4))')
        names=[(2,"solid","base"),(3,"fluid","liquid")]
        first=1
        for zone,(key,rows) in enumerate(faces.items(),4):
            kind,label=kinds.get(key,(3,"wall"))
            names.append((zone,label,key))
            line(f'(13 ({zone:x} {first:x} {first+len(rows)-1:x} {kind:x} 4)(')
            for row in rows:
                if used:
                    row=tuple(used[v] for v in row[:4])+row[4:]
                line(" ".join(f"{v:x}" for v in row))
            line('))')
            first+=len(rows)
        for index,label,name in names:
            line(f'(45 ({index} {label} {name})())')
    return dict(cells=cells,faces=count,nodes=n,**(
        dict(layout=p["layout"],contact_faces=len(faces["contact"])) if ids else {}))
