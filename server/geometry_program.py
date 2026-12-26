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


def verify_beds(fluid,solid,axes,layers,protected):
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
                            for i,j in part) for part in groups(solid[:,:,left]))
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


def solid_domain(spec,fluid,edges,extra):
    if "solid_boxes_mm" not in spec:
        require("void_boundary" not in spec and "solid_source" not in spec,"missing solid domain")
        return ~fluid
    require(spec.get("void_boundary")=="adiabatic-wall" and spec.get("boundaries")
            and "heater_cells" in extra and str(spec.get("solid_source") or "").strip(),
            "explicit material domain requires source, boundaries, heater and void wall")
    solid=np.zeros_like(fluid)
    for box in spec["solid_boxes_mm"]:
        require(len(box)==6,"invalid solid box")
        cuts=[]
        for e,lo,hi in zip(edges,box[::2],box[1::2]):
            a,b=[int(np.abs(e-x).argmin()) for x in (lo,hi)]
            require(a<b and abs(e[a]-lo)<1e-9 and abs(e[b]-hi)<1e-9,"unaligned solid box")
            cuts.append(slice(a,b))
        solid[tuple(cuts)]=True
    solid &= ~fluid
    a,b,c,d=extra["heater_cells"]
    require(solid[a:b,c:d,:int(np.argmin(abs(edges[2]-spec["base_mm"])))].all(),
            "heater not supported by solid base")
    widths=[np.diff(e) for e in edges]
    area=widths[0][:,None]*widths[1]
    extra["solid_m3"]=float((solid*area[:,:,None]*widths[2]).sum())*1e-9
    extra["void_cells"]=int((~(fluid|solid)).sum())
    contact=0.
    exposed=0.
    contact_axes={}
    empty=~(fluid|solid)
    symmetry={}
    for axis,key in enumerate("xyz"):
        u,v=[w for i,w in enumerate(widths) if i!=axis]
        weights=u[:,None]*v
        f=np.moveaxis(fluid,axis,0)
        s=np.moveaxis(solid,axis,0)
        v=np.moveaxis(empty,axis,0)
        exposed+=float((((f[1:] & v[:-1]) | (v[1:] & f[:-1])).sum(axis=0)*weights).sum())
        interfaces=(f[1:] & s[:-1]) | (s[1:] & f[:-1])
        area_mm2=float((interfaces.sum(axis=0)*weights).sum())
        contact_axes[key]=area_mm2*1e-6
        contact+=area_mm2
        for suffix,idx in (("-",0),("+",-1)):
            rule=spec["boundaries"].get(key+suffix,{})
            if rule.get("role")=="symmetry":
                symmetry[rule["zone"]]=float((s[idx]*weights).sum())*1e-6
    require(contact>0,"no coupled thermal path")
    extra.update(contact_axis_m2=contact_axes,contact_m2=contact*1e-6,solid_symmetry_m2=symmetry,fluid_void_m2=exposed*1e-6)
    return solid


def volume(spec,script,parameters,*,return_solid=False):
    dims=spec["extent_mm"]
    shape=spec["grid"]
    require(len(shape)==len(dims)==3 and all(type(n)==int and n>=2 for n in shape)
            and math.prod(shape)<=2_000_000 and all(0<d<1e6 for d in dims),"invalid 3D grid")
    step=[d/n for d,n in zip(dims,shape)]
    axes=[(np.arange(n)+.5)*h for h,n in zip(step,shape)]
    edges=[np.linspace(0,d,n+1) for n,d in zip(shape,dims)]
    for key,values in spec.get("edges_mm",{}).items():
        require(key in ("x","y","z"),"unknown grid axis")
        i="xyz".index(key)
        e=np.asarray(values,dtype=float)
        require(e.shape==(shape[i]+1,) and e[0]==0 and e[-1]==dims[i]
                and (np.diff(e)>0).all(),"invalid grid edges")
        edges[i]=e
        axes[i]=(e[:-1]+e[1:])/2
    widths=[np.diff(e) for e in edges]
    extra={}
    if "heater_mm" in spec:
        box=spec["heater_mm"]
        require(len(box)==4,"heater rectangle")
        indices=[]
        for e,v in zip([edges[0]]*2+[edges[1]]*2,box):
            j=int(np.abs(e-v).argmin())
            require(abs(e[j]-v)<1e-10,"unaligned heater")
            indices.append(j)
        a,b,c,d=indices
        require(a<b and c<d,"empty heater")
        extra.update(heater_cells=indices,heater_m2=(box[1]-box[0])*(box[3]-box[2])*1e-6)
    zones={}
    rules=spec.get("boundaries")
    if rules is not None:
        require(isinstance(rules,dict) and not set(spec).intersection(
            {"inlet_face","outlet_face","inlet_count","outlet_count"}),"conflicting boundaries")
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
    ns=int(np.argmin(abs(edges[2]-spec["base_mm"])))
    require(0<ns<shape[2] and abs(edges[2][ns]-spec["base_mm"])<1e-9 and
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
            if rules is None:
                role=next((r for r in ("inlet","outlet") if spec[r+"_face"]==name),None)
                zone=role
                count=spec.get(str(role)+"_count")
            else:
                require(name in rules,"undeclared open face "+name)
                rule=rules[name]
                role,zone,count=rule["role"],rule["zone"],rule["count"]
                import re
                require(set(rule)=={"role","zone","count"} and role in ("inlet","outlet","wall","symmetry")
                        and type(count)==int and re.fullmatch("[a-z][a-z0-9-]{0,40}",zone)
                        and zone not in zones and zone not in {"base","liquid","contact","contact-shadow",
                        "heater","baseint","liquidint","baseouter","outer"},"invalid boundary")
                u,v=[w for j,w in enumerate(widths) if j!=i]
                zones[zone]=dict(role=role,count=count,area_m2=float((surface*u[:,None]*v).sum())*1e-6)
            require(role is not None,"unexpected open face "+name)
            pieces=groups(surface)
            require(len(pieces)==count,f"{role}: found {len(pieces)} patches")
            points=set()
            for q in zip(*np.nonzero(surface)):
                points.add(q[:i]+(sl[i],)+q[i:])
            if role in ("inlet","outlet"):
                ports.setdefault(role,set()).update(points)
            faces[name]=zone
    if rules is not None:
        require(set(rules)==set(faces),"unused boundary")
        extra["zones"]=zones
    require(len(ports)==2,"inlet or outlet missing")
    require(len(groups(fluid))==1,"disconnected or trapped fluid")
    if "void_wall" in spec:
        require("solid_boxes_mm" in spec and zones.get(spec["void_wall"],{}).get("role")=="wall",
                "void wall must identify a declared fluid wall")
    solid=solid_domain(spec,fluid,edges,extra)
    require(len(groups(solid))==1,"floating solid")
    sections=[]
    for check in spec.get("sections",[]):
        k=int(edges[2].searchsorted(check["z"],side="right")-1) if "z" in spec.get("edges_mm",{}) else int(check["z"]/step[2])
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
    verify_beds(fluid,solid,axes,layers,protected)
    if zones:
        area=sum(r["area_m2"] for r in zones.values() if r["role"]=="inlet")
    else:
        require("edges_mm" not in spec,"explicit boundaries required for nonuniform grid")
        area=math.prod(step)/step["xyz".index(spec["inlet_face"][0])]*len(ports["inlet"])*1e-6
    data=dict(water_m3=float(fluid.sum())*math.prod(step)*1e-9,inlet_area_m2=area,
              solid_cells=int(solid.sum()),fluid_cells=int(fluid.sum()),faces=faces,
              sections=sections,independent_layers=len(layers),
              mask_sha256=hashlib.sha256(fluid.tobytes()).hexdigest())
    if "inlet_kg_s" in spec:
        extra["inlet_kg_s"]=spec["inlet_kg_s"]
    if "solid_boxes_mm" in spec:
        data["mask_sha256"]=hashlib.sha256(fluid.tobytes()+solid.tobytes()).hexdigest()
    data.update(extra)
    if "edges_mm" in spec:
        data["water_m3"]=float((fluid*widths[0][:,None,None]*widths[1][None,:,None]*widths[2]).sum())*1e-9
    if return_solid:
        return fluid,data,ns,solid
    return fluid,data,ns


def compile_model(p):
    from .channel import compile_case
    g=p["program"]
    if "water_table" in g["spec"]:
        from .material_study import frozen_water
        rows=frozen_water(g["spec"])
        require(g["spec"].get("profile") in (2,4) and rows[0]["T"]<=p["inlet_k"]<=rows[-1]["T"],
                "frozen water requires variable profile and covered inlet temperature")
    fluid,layout,ns=volume(g["spec"],g["script"],g["parameters"])
    length,width,total=[x*.001 for x in g["spec"]["extent_mm"]]
    b=g["spec"]["base_mm"]*.001
    nx,ny,nz=fluid.shape
    standard={k:p[k] for k in ("water","silicon","inlet_k","bottom_w_m2","iterations")}
    standard.update(length_m=length,width_m=width,base_m=b,height_m=total-b,
                    cells=[nx,ny,nz-ns,ns],re=1)
    data=compile_case(standard)
    if "zones" in layout or "report_map" in g["spec"]:
        from .native_reports import validate
        routes=g["spec"].get("report_map",{})
        validate(routes,list(routes))
    rates=g["spec"].get("inlet_kg_s")
    if rates is not None:
        inlets={k for k,r in layout.get("zones",{}).items() if r["role"]=="inlet"}
        require(inlets and isinstance(rates,dict) and set(rates)==inlets and
                all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in rates.values()),
                "mass flow required for every inlet")
        v=sum(rates.values())/(layout["inlet_area_m2"]*p["water"]["rho"])
        require(p.get("velocity_m_s") is None,"choose mass or speed")
    else:
        v=p["velocity_m_s"]
    require(type(v) in (int,float) and math.isfinite(v) and v>0,"invalid prescribed velocity")
    require(p["viscous"] in ("laminar","realizable","sst"),"unsupported viscous model")
    for k in ("re","dh_m"):
        data.pop(k)
    from .cad_route import choose
    if "heater_m2" in layout or "zones" in layout:
        require(g["spec"].get("cad_backend","structured")=="structured","requires structured mesh")
        route=None
        data["power_w"]=p["bottom_w_m2"]*layout.get("heater_m2",length*width)
    else:
        route=choose(g,layout)
    area=layout["inlet_area_m2"]
    if route:
        data["cad"]=route
        area=route["analytic_mm2"]*1e-6
    return dict(data,**{"program":g,"velocity_m_s":v,"layout":layout,"viscous":p["viscous"]},
                mass_kg_s=v*area*p["water"]["rho"])
