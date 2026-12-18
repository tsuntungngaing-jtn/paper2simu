"""COMSOL Java API via a dedicated local MPh client."""
from pathlib import Path


def build(p,cfg,update):
    import mph
    from jpype import JInt
    server=mph.Server(cores=1,version=cfg["version"])
    try:
        client=mph.Client(port=server.port,version=cfg["version"])
        try:
            update("CONNECTED",version=str(client.version),build=str(client.java.getComsolVersion()))
            if "compare" in cfg:
                extract(client.load(str(Path("result.mph").resolve())),p,update)
            else:
                assemble(client,p,cfg,update,JInt)
        finally:
            client.disconnect()
    finally:
        server.stop()

def assemble(client,p,cfg,update,JInt):
    model=client.create("Channel")
    m=model.java
    m.component().create("comp1",True)
    c=m.component("comp1")
    c.geom().create("geom1",JInt(3))
    g=c.geom("geom1")
    l,w,h,b=[p[k+"_m"] for k in ("length","width","height","base")]
    for name,z,d in [("base",0.,b),("water",b,h)]:
        g.create(name,"Block")
        g.feature(name).set("size",[float(l),float(w),float(d)])
        g.feature(name).set("pos",[0.,0.,float(z)])
    g.run()
    ids={}
    eps=min(l,w,h,b)*1e-5
    for tag,dim,lo,hi in [
        ("waterdom",3,[0,0,b],[l,w,b+h]),("silicon",3,[0,0,0],[l,w,b]),
        ("input",2,[0,0,b],[0,w,b+h]),("output",2,[l,0,b],[l,w,b+h]),
        ("heater",2,[0,0,0],[l,w,0]),("interface",2,[0,0,b],[l,w,b])]:
        c.selection().create(tag,"Box")
        s=c.selection(tag)
        s.set("entitydim",JInt(dim))
        s.set("condition","inside")
        for axis,x,y in zip("xyz",lo,hi):
            s.set(axis+"min",float(x-eps))
            s.set(axis+"max",float(y+eps))
        ids[tag]=[int(i) for i in s.entities()]
        if len(ids[tag])!=1:
            raise ValueError(f"{tag}: {ids}")
    update("GEOMETRY",entities=ids,version=str(client.version))
    for tag,domain in [("water","waterdom"),("silicon","silicon")]:
        c.material().create(tag,"Common")
        mat=c.material(tag)
        mat.selection().named(domain)
        props=mat.propertyGroup("def")
        for key,prop in dict(k="thermalconductivity",cp="heatcapacity",rho="density",
                             mu="dynamicviscosity").items():
            if key in p[tag]:
                props.set(prop,str(p[tag][key]))
    c.physics().create("spf","LaminarFlow","geom1")
    spf=c.physics("spf")
    spf.selection().named("waterdom")
    c.physics().create("ht","HeatTransferInSolidsAndFluids","geom1")
    ht=c.physics("ht")
    print(list(ht.feature().tags()))
    if "fluid1" not in ht.feature().tags():
        ht.create("fluid1","FluidHeatTransferModel",JInt(3))
    ht.feature("fluid1").selection().named("waterdom")
    for phy,tag,kind,sel,key,value in [
        (spf,"inl","Inlet","input","U0in",p["velocity_m_s"]),
        (spf,"out","Outlet","output","p0",0),
        (ht,"tin","Inflow","input","Tustr",p["inlet_k"]),
        (ht,"hot","HeatFluxBoundary","heater","q0_input",p["bottom_w_m2"]),
        ]:
        phy.create(tag,kind,JInt(2))
        f=phy.feature(tag)
        f.selection().named(sel)
        if key:
            f.set(key,str(value))
            print(tag,key,f.getString(key))
    c.multiphysics().create("nitf","NonIsothermalFlow",JInt(3))
    nitf=c.multiphysics("nitf")
    nitf.set("Fluid_physics","spf")
    nitf.set("Heat_physics","ht")
    c.mesh().create("mesh1")
    mesh=c.mesh("mesh1")
    mesh.create("tet","FreeTet")
    mesh.feature("size").set("custom","on")
    nx,ny,nf,ns=p["cells"]
    maximum=min(l/nx,w/ny,h/nf,b/ns)
    mesh.feature("size").set("hmax",str(maximum))
    mesh.feature("size").set("hmin",str(maximum/10))
    fine=mesh.feature("tet").create("fine","Size")
    fine.selection().geom("geom1",JInt(2))
    fine.selection().named("input")
    fine.set("custom","on")
    fine.set("hmaxactive",True)
    fine.set("hmax",str(min(maximum/4,min(h,w)/28)))
    mesh.run()
    m.study().create("std1")
    m.study("std1").create("stat","Stationary")
    stationary=m.study("std1").feature("stat")
    stationary.set("usestol",True)
    stationary.set("stol","1e-6")
    model.save(str(Path("prepared.mph").resolve()))
    update("PREPARED",mesh_elements=int(mesh.getNumElem()),hmax_m=maximum,
           relative_tolerance=str(stationary.getString("stol")), iteration_limit="stationary solver automatic",flow_domains=list(map(int,spf.selection().entities())),
           thermal_fluid=list(map(int,ht.feature("fluid1").selection().entities())),
           coupling=[str(nitf.getString(k)) for k in ("Fluid_physics","Heat_physics")])
    if not cfg["solve"]:
        return
    client.java.showProgress(str(Path("progress.log").resolve()))
    update("STUDY_CALL_STARTED")
    m.study("std1").run()
    update("STUDY_RETURNED")
    model.save(str(Path("result.mph").resolve()))
    update("SAVED")
    client.remove(model)
    loaded=client.load(str(Path("result.mph").resolve()))
    extract(loaded,p,update)


def extract(loaded,p,update):
    w,h=p["width_m"],p["height_m"]
    sequences=list(loaded.java.study("std1").getSolverSequences("SolverSequence"))
    if len(sequences)!=1 or loaded.java.sol(str(sequences[0])).isEmpty():
        raise RuntimeError("empty solution")
    import numpy as np
    t=np.asarray(loaded.evaluate("T",unit="K"))
    update("REOPENED",study="std1",sequence=str(sequences[0]),temperature_k=[float(t.min()),float(t.max())])
    physics=loaded.java.component("comp1").physics("ht")
    inlet=physics.feature("tin")
    upstream=float(str(inlet.getString("Tustr")))
    flux=float(str(physics.feature("hot").getString("q0_input")))
    data={}
    for tag,selection,expr in [("incond","input","ht.ndflux"),("outcond","output","ht.ndflux"),
                               ("inrise","input",f"u*(T-{upstream}[K])"),
                               ("outrise","output",f"u*(T-{upstream}[K])"),
                               ("qin","input","u"),("qout","output","u"),
                               ("contactarea","interface","1"),("hotarea","heater","1"),
                               ("tbase","heater","T"),("toutarea","output","T"),("tout","output","u*T")]:
        node=loaded.java.result().numerical().create(tag,"IntSurface")
        node.selection().named(selection)
        node.set("expr",expr)
        data[tag]=float(node.getReal()[0][0])
    data["outlet_bulk_k"]=data["tout"]/data["qout"]
    data["measured_re"]=data["qin"]/(w*h)*p["water"]["rho"]*p["dh_m"]/p["water"]["mu"]
    capacity=p["water"]["rho"]*p["water"]["cp"]
    net=flux*data["hotarea"]-data["incond"]-data["outcond"]-capacity*(data["outrise"]-data["inrise"])
    update("EXTRACTED",integrals=data,inlet_kind=str(inlet.getType()),inlet_k=upstream,
           net_heat_in_w=net,integrated_rise_k=data["outrise"]/data["qout"],
           inlet_net_out_w=data["incond"]-capacity*data["inrise"],
           measured_re=data["measured_re"],
           inlet_kg_s=data["qin"]*p["water"]["rho"],outlet_kg_s=data["qout"]*p["water"]["rho"],
           outlet_bulk_k=data["outlet_bulk_k"],outlet_area_k=data["toutarea"]/(w*h),
           base_area_k=data["tbase"]/data["hotarea"],applied_w=data["hotarea"]*flux,
           convergence="STATIONARY_RETURNED_NONEMPTY")
