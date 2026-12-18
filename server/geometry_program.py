"""Small constructive geometry language. Parse syntax only, no eval, imports or arbitrary calls."""
import ast
import hashlib
import math
import operator

import numpy as np


def require(condition,message):
    if not condition:
        raise ValueError(message)


def operations(script,parameters):
    require(isinstance(script,str) and len(script)<=48000,"invalid program size")
    env=dict(parameters)
    used=set()
    ops=[]
    arithmetic={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
    remaining=60000

    def charge():
        nonlocal remaining
        remaining-=1
        require(remaining>=0,"expression budget exceeded")

    def number(n):
        charge()
        if isinstance(n,ast.Constant) and type(n.value) in (int,float):
            v=n.value
        elif isinstance(n,ast.Name) and n.id in env:
            used.add(n.id)
            v=env[n.id]
        elif isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd)):
            v=number(n.operand)*(-1 if isinstance(n.op,ast.USub) else 1)
        elif isinstance(n,ast.BinOp) and type(n.op) in arithmetic:
            v=arithmetic[type(n.op)](number(n.left),number(n.right))
        else:
            raise ValueError("only numeric expressions and bound names at line "+str(n.lineno))
        require(type(v) in (float,int) and abs(v)<1e9,"invalid coordinate")
        return float(v)

    def assign(target,v):
        require(isinstance(target,ast.Name) and target.id not in parameters,"invalid or protected assignment")
        env[target.id]=v

    def block(nodes):
        for n in nodes:
            charge()
            if isinstance(n,ast.Assign) and len(n.targets)==1:
                assign(n.targets[0],number(n.value))
            elif isinstance(n,ast.For) and isinstance(n.iter,(ast.Tuple,ast.List)) and not n.orelse:
                for item in n.iter.elts:
                    if isinstance(n.target,ast.Tuple):
                        require(isinstance(item,(ast.List,ast.Tuple)) and len(item.elts)==len(n.target.elts),"loop shape")
                        vals=[number(v) for v in item.elts]
                        for name,v in zip(n.target.elts,vals):
                            assign(name,v)
                    else:
                        assign(n.target,number(item))
                    block(n.body)
            elif isinstance(n,ast.Expr) and isinstance(n.value,ast.Call):
                f=n.value
                require(not f.keywords and isinstance(f.func,ast.Name) and f.func.id in
                        ("fluid_box","solid_box","fluid_cylinder","solid_cylinder"),"unsupported primitive")
                args=[number(v) for v in f.args]
                require(len(args)==(6 if f.func.id.endswith("box") else 5),"wrong primitive arity")
                require(len(ops)<2000,"too many primitives")
                ops.append((f.func.id,args))
            else:
                raise ValueError("unsupported statement at line "+str(n.lineno))
    try:
        block(ast.parse(script).body)
    except (SyntaxError,ArithmeticError,RecursionError) as e:
        raise ValueError("invalid geometry expression: "+str(e)) from None
    require(ops and set(parameters)<=used,"empty program or unused parameters "+str(sorted(set(parameters)-used)))
    return ops


def groups(mask):
    """Face connectivity, never corners. Tuple indexing is (x,y,z)."""
    active=set(zip(*np.nonzero(mask)))
    components=[]
    while active:
        start=active.pop()
        todo=[start]
        found={start}
        while todo:
            q=todo.pop()
            for axis in range(len(q)):
                for step in (-1,1):
                    p=q[:axis]+(q[axis]+step,)+q[axis+1:]
                    if p in active:
                        active.remove(p)
                        found.add(p)
                        todo.append(p)
        components.append(found)
    return components


def check_bindings(spec,script,parameters,ops):
    """Perturb each declared input without touching the worker or a saved model."""
    protected=[]
    for k,value in parameters.items():
        probe=operations(script,dict(parameters,**{k:value+1e-5}))
        changed=[(name,j,args,other) for (name,args),(_,other) in zip(ops,probe)
                 for j,(x,y) in enumerate(zip(args,other)) if x!=y]
        require(changed,"no primitive depends on "+k)
        rule=spec.get("bindings",{}).get(k)
        if rule:
            require(len(changed)==rule["count"],f"{k} controls {len(changed)} arguments, expected {rule}")
            for name,j,args,other in changed:
                require(name==rule["primitive"] and j==rule["argument"]
                        and args[j]==value and other[j]==value+1e-5,
                        f"{k} changes an unrelated feature, expected {rule}")
                if name.endswith("cylinder") and j==2:
                    protected.append((name,tuple(args)))
                if "end_z" in rule:
                    require(name.endswith("cylinder") and abs(args[-1]-rule["end_z"])<1e-9,
                            f"{k} belongs to ports ending at z={rule['end_z']}")


    require(len(protected)==len(set(protected)),"duplicate bound cylinder")
    layers=spec.get("parallel_mm",[])
    posts=[a for op,a in protected if op=="solid_cylinder"]
    if layers and posts:
        # A bound post belongs to the whole physical bed, not a script-selected fragment.
        counts=[0]*len(layers)
        for x,y,d,z0,z1 in posts:
            matches=[i for i,(lo,hi) in enumerate(layers)
                     if abs(lo-z0)<1e-9 and abs(hi-z1)<1e-9]
            require(len(matches)==1,"bound post must span a complete layer")
            counts[matches[0]]+=1
        for i,(lo,hi) in enumerate(layers):
            require(counts[i]>0,"unbound post layer")
            for cut in spec.get("sections",[]):
                if lo<=cut["z"]<hi:
                    require(counts[i]==cut["islands"],"post count differs from layer section")
        for name,args in protected:
            if name=="fluid_cylinder":
                require(any(abs(args[3]-hi)<1e-9 for lo,hi in layers),
                        "bound feed must start on a bed surface")
    return protected


def verify_profiles(fluid,axes,protected,ops):
    """A bound diameter describes the finished part, including unsampled slices."""
    for name,(x,y,d,lo,hi) in protected:
        solid=name=="solid_cylinder"
        inner=0
        if solid:
            for other,a in ops:
                if other=="fluid_cylinder" and a[:2]==[x,y] and a[3]<=lo+1e-9 and a[4]>=hi-1e-9:
                    inner=max(inner,a[2])
            require(inner<d,"missing annular wall")
        def window(axis,c):
            l,r=axis.searchsorted([c-d/2-1e-10,c+d/2+1e-10])
            return slice(max(0,l-1),r+1)
        i,j=window(axes[0],x),window(axes[1],y)
        z0,z1=axes[2].searchsorted([lo-1e-10,hi-1e-10])
        r2=(axes[0][i,None]-x)**2+(axes[1][None,j]-y)**2
        disk=r2<=(d/2)**2+1e-14
        rim=np.zeros_like(disk)
        rim[1:] |= disk[:-1]
        rim[:-1] |= disk[1:]
        rim[:,1:] |= disk[:,:-1]
        rim[:,:-1] |= disk[:,1:]
        rim &= ~disk
        inside=(r2<=(inner/2)**2+1e-14) if inner else np.zeros_like(disk)
        require(not (inside & ~disk).any() and (disk & ~inside).any(),"unresolved wall")
        expected=inside if solid else disk
        cells=fluid[i,j,z0:z1]
        require(np.all(cells[disk]==expected[disk,None]) and np.all(cells[rim]==solid),
                f"bound cylinder profile changed at {x},{y}, z={lo}..{hi}, d={d}")
        if inner:
            # The discrete bore must not touch the surrounding bed across any cell face.
            require(not any((a & ~b).any() for a,b in ((inside[1:],disk[:-1]),(inside[:-1],disk[1:]),(inside[:,1:],disk[:,:-1]),(inside[:,:-1],disk[:,1:]))), 'bore touching adjacent bed')
            wall=disk & ~inside
            require(all(len(groups(m))==1 for m in (inside,wall)),"broken annular wall")


def verify_beds(fluid,axes,layers,protected):
    """Straight parallel post beds exchange through sleeved vias, never bare gaps."""
    if not layers or not any(op=="solid_cylinder" for op,_ in protected):
        return
    prev=None
    for lo,hi in sorted(layers):
        left,right=axes[2].searchsorted([lo-1e-10,hi-1e-10])
        plane=fluid[:,:,left]
        require(np.all(fluid[:,:,left:right]==plane[:,:,None]),"varying post bed cross section")
        sleeves=np.zeros_like(plane)
        count=0
        for op,(x,y,d,start,end) in protected:
            if op!="solid_cylinder" or abs(start-lo)>1e-9:
                continue
            count+=1
            disk=(axes[0][:,None]-x)**2+(axes[1][None,:]-y)**2<=(d/2)**2+1e-14
            sleeves |= disk & plane
        islands=sum(not any(i in (0,plane.shape[0]-1) or j in (0,plane.shape[1]-1)
                            for i,j in part) for part in groups(~plane))
        require(count==islands,"unbound island in post bed")
        if prev is not None:
            start,prior=prev
            gap=fluid[:,:,start:left]
            require(left>start and np.all(gap==gap[:,:,:1]),"missing or irregular separator")
            # Whole opening must match an isolated lumen on at least one side.
            allowed=groups(prior)+groups(sleeves)
            for section in groups(gap[:,:,0]):
                require(section in allowed,"unprotected cross-bed opening")
        prev=right,sleeves


def volume(spec,script,parameters):
    dims=spec["extent_mm"]
    shape=spec["grid"]
    require(len(shape)==len(dims)==3 and all(type(n)==int and n>=2 for n in shape)
            and math.prod(shape)<=2_000_000 and all(0<d<1e6 for d in dims),"invalid 3D grid")
    step=[d/n for d,n in zip(dims,shape)]
    axes=[(np.arange(n)+.5)*h for h,n in zip(step,shape)]
    fluid=np.zeros(shape,dtype=bool)
    ops=operations(script,parameters)
    protected=check_bindings(spec,script,parameters,ops)
    for name,args in ops:
        if name.endswith("box"):
            intervals=list(zip(args[::2],args[1::2]))
        else:
            x,y,d,z0,z1=args
            intervals=[(x-d/2,x+d/2),(y-d/2,y+d/2),(z0,z1)]
        cuts=[]
        for (lo,hi),bound,axis in zip(intervals,dims,axes):
            require(-1e-9<=lo<hi<=bound+1e-9,"outside block "+str((name,args)))
            a,b=axis.searchsorted([lo-1e-10,hi-1e-10])
            require(b>a,"grid misses "+str((name,args)))
            cuts.append(slice(a,b))
        view=fluid[tuple(cuts)]
        value=name.startswith("fluid")
        if name.endswith("box"):
            view[:]=value
        else:
            disk=((axes[0][cuts[0]][:,None]-x)**2+(axes[1][cuts[1]][None,:]-y)**2)<=(d/2)**2+1e-14
            require(disk.any(),"unresolved cylinder "+str(args))
            view[disk]=value
    ns=round(spec["base_mm"]/step[2])
    require(0<ns<shape[2] and abs(ns*step[2]-spec["base_mm"])<1e-9 and
            not fluid[:,:,:ns].any(),"heated base breached or unaligned")
    ports={}
    faces={}
    for i in range(3):
        for side in (0,1):
            name="xyz"[i]+"-+"[side]
            sl=[slice(None)]*3
            sl[i]=shape[i]-1 if side else 0
            surface=fluid[tuple(sl)]
            if not surface.any():
                continue
            role=next((r for r in ("inlet","outlet") if spec[r+"_face"]==name),None)
            require(role is not None,"unexpected open face "+name)
            pieces=groups(surface)
            require(len(pieces)==spec[role+"_count"],f"{role}: found {len(pieces)} patches")
            points=set()
            for q in zip(*np.nonzero(surface)):
                points.add(q[:i]+(sl[i],)+q[i:])
            ports[role]=points
            faces[name]=role
    require(len(ports)==2,"inlet or outlet missing")
    require(len(groups(fluid))==1,"disconnected or trapped fluid")
    require(len(groups(~fluid))==1,"floating solid")
    sections=[]
    for check in spec.get("sections",[]):
        k=int(check["z"]/step[2])
        require(0<=k<shape[2],"section outside grid")
        plane=fluid[:,:,k]
        islands=sum(not any(i in (0,shape[0]-1) or j in (0,shape[1]-1) for i,j in part)
                    for part in groups(~plane))
        actual=dict(z=check["z"],fluid=len(groups(plane)),islands=islands)
        require(actual==check,"section mismatch: "+str(actual)+" expected "+str(check))
        sections.append(actual)
    layers=spec.get("parallel_mm",[])
    for keep in range(-1,len(layers)) if layers else ():
        blocked=np.zeros(shape[2],dtype=bool)
        for i,(lo,hi) in enumerate(layers):
            band=(axes[2]>=lo)&(axes[2]<hi)
            require(band.any(),"no cells in required layer")
            if i!=keep:
                blocked|=band
        # Disable only lateral exchange in a bed. Preserve independent vertical vias.
        seen=set(ports["inlet"])
        stack=list(seen)
        through=False
        while stack:
            q=stack.pop()
            if q in ports["outlet"]:
                through=True
                break
            for axis in ((2,) if blocked[q[2]] else (0,1,2)):
                for direction in (-1,1):
                    j=q[axis]+direction
                    v=q[:axis]+(j,)+q[axis+1:]
                    if 0<=j<shape[axis] and v not in seen and fluid[v]:
                        seen.add(v)
                        stack.append(v)
        require(through==(keep>=0),"bypass around required layers" if keep<0 else
                f"layer {keep} has no independent supply to return route")
    verify_profiles(fluid,axes,protected,ops)
    verify_beds(fluid,axes,layers,protected)
    area=math.prod(step)/step["xyz".index(spec["inlet_face"][0])]*len(ports["inlet"])*1e-6
    data=dict(water_m3=float(fluid.sum())*math.prod(step)*1e-9,inlet_area_m2=area,
              solid_cells=int((~fluid).sum()),fluid_cells=int(fluid.sum()),faces=faces,
              sections=sections,independent_layers=len(layers),
              mask_sha256=hashlib.sha256(fluid.tobytes()).hexdigest())
    return fluid,data,ns


def compile_model(p):
    from .channel import compile_case
    g=p["program"]
    fluid,layout,ns=volume(g["spec"],g["script"],g["parameters"])
    length,width,total=[x*.001 for x in g["spec"]["extent_mm"]]
    b=g["spec"]["base_mm"]*.001
    nx,ny,nz=fluid.shape
    standard={k:p[k] for k in ("water","silicon","inlet_k","bottom_w_m2","iterations")}
    standard.update(length_m=length,width_m=width,base_m=b,height_m=total-b,
                    cells=[nx,ny,nz-ns,ns],re=1)
    data=compile_case(standard)
    v=p["velocity_m_s"]
    require(type(v) in (int,float) and math.isfinite(v) and v>0,"invalid prescribed velocity")
    require(p["viscous"] in ("laminar","realizable"),"unsupported viscous model")
    for k in ("re","dh_m"):
        data.pop(k)
    from .cad_route import choose
    route=choose(g,layout)
    area=layout["inlet_area_m2"]
    if route:
        data["cad"]=route
        area=route["analytic_mm2"]*1e-6
    return dict(data,**{"program":g,"velocity_m_s":v,"layout":layout,"viscous":p["viscous"]},
                mass_kg_s=v*area*p["water"]["rho"])
