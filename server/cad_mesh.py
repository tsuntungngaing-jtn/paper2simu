"""Conformal Fluent ASCII mesh from a native solid and its internal passage complement."""
from collections import defaultdict
import math
import numpy as np


def triangulate(step,dims,diameter,solid_volume,segments=20):
    import gmsh
    gmsh.initialize([],readConfigFiles=False)
    try:
        model=gmsh.model
        occ=model.occ
        gmsh.option.setNumber("General.NumThreads",1)
        gmsh.option.setNumber("General.Terminal",0)
        gmsh.option.setString("Geometry.OCCTargetUnit","MM")
        solids=occ.importShapes(str(step))
        if len(solids)!=1 or solids[0][0]!=3:
            raise ValueError("expected a single native solid")
        box=occ.addBox(0,0,0,*dims)
        entities,mapping=occ.fragment([(3,box)],solids)
        base=mapping[1]
        water=list(set(mapping[0])-set(base))
        if len(base)!=1 or len(water)!=1 or set(entities)!=set(mapping[0]):
            raise ValueError("separated, trapped or exterior volume")
        sw=occ.getMass(*base[0])
        liquid=occ.getMass(*water[0])
        if not (math.isclose(sw,solid_volume,rel_tol=1e-6) and
                math.isclose(sw+liquid,math.prod(dims),rel_tol=1e-6)):
            raise ValueError("native, STEP or domain volumes disagree")
        occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax",min(diameter*.55,min(dims)/6))
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature",segments)
        gmsh.option.setNumber("Mesh.MinimumCirclePoints",segments)
        gmsh.option.setNumber("Mesh.ElementOrder",1)
        model.mesh.generate(3)
        ids,coords,_=model.mesh.getNodes()
        index=np.zeros(int(ids.max())+1,dtype=int)
        index[ids]=np.arange(len(ids))
        def cells(tag):
            kinds,_,nodes=model.mesh.getElements(3,tag)
            if list(kinds)!=[4]:
                raise ValueError("expected first-order tetrahedra")
            return index[nodes[0]].reshape(-1,4)
        return coords.reshape(-1,3),cells(base[0][1]),cells(water[0][1]),liquid
    finally:
        gmsh.finalize()


def write(path,points,solid,water,spec,target):
    cells=np.vstack((solid,water))
    ns=len(solid)
    x,y,z,w=points[cells].transpose(1,0,2)
    if np.any(np.einsum('ij,ij->i',np.cross(y-x,z-x),w-x)<=0):
        raise ValueError("inverted tetrahedron")
    # Each ordered triangle normal points to its first cell.
    pending={}
    faces=defaultdict(list)
    for c,(a,b,d,e) in enumerate(cells.tolist(),1):
        for tri in ((a,b,d),(a,e,b),(a,d,e),(b,e,d)):
            key=tuple(sorted(tri))
            other=pending.pop(key,None)
            if other is None:
                pending[key]=c
            elif c>ns>=other:
                faces["contact"].append((*tri,c,other))
            else:
                faces["baseint" if c<=ns else "liquidint"].append((*tri,c,other))
    dims=spec["extent_mm"]
    for key,c in pending.items():
        a,b,d=key
        tri=points[list(key)]
        # Recover winding for exterior faces by orientation toward the opposite vertex.
        side=None
        for j,extent in enumerate(dims):
            for end in (0,1):
                if np.max(np.abs(tri[:,j]-extent*end))<1.e-6:
                    side="xyz"[j]+"-+"[end]
                    break
            if side:break
        if not side:
            raise ValueError("unpaired internal face")
        normal=np.cross(tri[1]-tri[0],tri[2]-tri[0])
        if (normal[j]>0)==bool(end):
            b,d=d,b
        if c<=ns:
            zone="heater" if side=="z-" else "baseouter"
        else:
            zone={spec[r+"_face"]:r for r in ("inlet","outlet")}.get(side)
            if not zone:
                raise ValueError("unexpected fluid boundary "+side)
        faces[zone].append((a,b,d,c,0))
    areas={}
    for role in ("inlet","outlet","heater","contact"):
        rows=faces[role]
        if not rows:
            raise ValueError("missing "+role)
        tri=points[np.array(rows)[:,:3]]
        areas[role]=float(np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1).sum()/2)
        if role in ("inlet","outlet"):
            adj=defaultdict(set)
            for a,b,d,_,_ in rows:
                adj[a].update((b,d));adj[b].update((a,d));adj[d].update((a,b))
            count=0
            while adj:
                stack=[next(iter(adj))]
                count+=1
                while stack:stack.extend(adj.pop(stack.pop(),()))
            if count!=spec[role+"_count"]:
                raise ValueError("wrong port count")
    error=abs(areas["inlet"]/target-1)
    if error>=spec.get("cad_area_tol",.02):
        raise ValueError(f"curved mesh inlet still inaccurate {error}")
    kinds={"inlet":(10,"velocity-inlet"),"outlet":(5,"pressure-outlet"),
           "baseint":(2,"interior"),"liquidint":(2,"interior")}
    total=sum(map(len,faces.values()))
    with path.open("x",encoding="ascii") as f:
        def line(s):print(s,file=f)
        line("(2 3)")
        line(f"(10 (0 1 {len(points):x} 0 3))")
        line(f"(12 (0 1 {len(cells):x} 0))")
        line(f"(13 (0 1 {total:x} 0))")
        line(f"(10 (1 1 {len(points):x} 1 3)(")
        np.savetxt(f,points*.001,fmt="%.14g")
        line("))")
        line(f"(12 (2 1 {ns:x} 1 2))")
        line(f"(12 (3 {ns+1:x} {len(cells):x} 1 2))")
        names=[(2,"solid","base"),(3,"fluid","liquid")]
        first=1
        for i,(name,rows) in enumerate(faces.items(),4):
            kind,label=kinds.get(name,(3,"wall"))
            names.append((i,label,name))
            line(f"(13 ({i:x} {first:x} {first+len(rows)-1:x} {kind:x} 3)(")
            for a,b,d,c,o in rows:
                line(f"{a+1:x} {b+1:x} {d+1:x} {c:x} {o:x}")
            line("))")
            first+=len(rows)
        for i,label,name in names:
            line(f"(45 ({i} {label} {name})())")
    return dict(cells=len(cells),solid_tets=ns,fluid_tets=len(water),faces=total,nodes=len(points),
                contact_faces=len(faces["contact"]),areas_mm2=areas,inlet_relative_error=error)
