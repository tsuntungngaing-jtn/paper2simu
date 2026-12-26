"""All budgets and solver responses below are synthetic verification fixtures."""
from copy import deepcopy
import pytest
from server import numerical_verification as nv, assumption_search, science_review, science_workflow as wf


def signal(unit,selection,**extra):
    return dict(unit=unit,source="fixture native report "+selection,selection=selection,window="steady",
                expression="fixture integral "+selection,**extra)


def criterion(name,unit,tol,**kw):
    return dict(method_source="synthetic benchmark eq. 1",applicability="constant coefficients",
        limitations="not valid for nonlinear material",qoi_reason="same control volume and units",
        next_check="inspect signed surface integrals",unit=unit,
        budget=dict(absolute=tol,comparison="<=",unit=unit,kind="approved_accuracy",target=name,
                    scope="steady conduction",review="fixture independent review A",
                    source="synthetic pre-solve accuracy contract section 2",
                    derivation="full absolute allocation for this benchmark observation"),**kw)


def slab(*assets):
    # k constant, q'''=0, T(0)=90, T(L)=110 => T=90+20*x/L and mean=100 K.
    return dict(regime="steady conduction",version="fixture-v1",review="synthetic review",veto=False,
        solver_criterion="native convergence record",dataset="saved",solution="final",
        signals=dict(setpoint=signal("K","left BC"),wall=signal("K","left wall"),
                     **{k:signal("W",k,normal="outward",frame="fixed") for k in ("left","right")}),
        equations=["energy"],builds={a:dict(settings={"cold":dict(locator="BC left",value=90,unit="K")},
             fixed="same slab/BC/material/reports",mesh="grid-"+a) for a in assets},
        conditions=dict(cold=criterion("condition/cold","K",.01,role="input",paper=90,
                                       effective="setpoint",observed="wall")),
        balances=dict(power=criterion("balance/power","W",.01,equation="energy",control_volume="slab",
                    window="steady",regime="steady",frame="fixed",flux_kind="native_discrete",
                    storage=0,source=0,storage_definition="steady",source_definition="no generation",
                    faces=["left","right"],outward={"left":"left","right":"right"})),
        accuracy=dict(bulk=dict(solution=criterion("accuracy/bulk/solution","K",.05,method="analytic",
                    definition="mean",window="steady",reference_source="Fourier slab: T=90+20*x/L",
                    matching_conditions="constant k, fixed face temperatures, no source",
                    independence="integrate the exact field over x/L from 0 to 1",value=100))))


def fixture(solver="comsol"):
    doc=dict(paper="test",case_id="one",operation_id="op",
        numerical_verification=slab("grid"),metrics=dict(bulk=dict(
            definition="mean",unit="K",source="synthetic comparison",reference=100)))
    values=dict(setpoint=90,wall=90,left=10,right=-10,bulk=100)
    rb=dict(quantities={k:dict(computed=v,reopened=v) for k,v in values.items()}) if solver=="comsol" else dict(
        raw=values,iteration_evidence="MEASURED_ZERO",additional_iterations=0)
    row=dict(paper="test",case_id="one",operation_id="op",solver=solver,readback=rb,
        plan_sha256="plan",input_sha256="grid",independent_sha256="read",terminal_sha256="terminal",
        state="CLOSED",submissions=1,active_at_close=0,exit_code=0)
    events=dict(termination="CONVERGED" if solver=="fluent" else "SOLVER_RETURNED",
                job_key=["synthetic"],reopen="VERIFIED",save="VERIFIED")
    return doc,row,events


def review(d,r,e):
    return nv.assess(d,r,e,science_review.evaluate(d["metrics"],r))


@pytest.mark.parametrize("solver",["comsol","fluent"])
def test_analytic_slab(solver):
    doc,row,events=fixture(solver)
    verified=review(doc,row,events)
    assert verified["status"]==nv.SUPPORTED,verified
    assert verified["bulk_re"]=="NOT_APPLICABLE"
    assert verified["checks"]["accuracy/bulk/solution"]["absolute_error"]==0
    if solver=="comsol":
        assert not verified["native"]["native_converged_reported"]
    events["reopen"]="NOT_VERIFIED"
    assert review(doc,row,events)["status"]==nv.UNKNOWN


@pytest.mark.parametrize("fault",["source","regime","wrong-target","paper","face","sign","missing","veto",
                                  "wrong-case","wrong-unit","clock","duplicate","no-evidence","raw-setting"])
def test_reject_unsupported(fault):
    d,r,e=fixture()
    plan=d["numerical_verification"]
    budget=plan["conditions"]["cold"]["budget"]
    if fault=="source": budget.pop("derivation")
    if fault=="regime": budget["scope"]="turbulent flow"
    if fault=="wrong-target": budget["target"]="condition/hot"
    if fault=="paper": budget.update(kind="paper_score",absolute=.15)
    if fault=="face": plan["balances"]["power"]["outward"].pop("right")
    if fault=="sign": plan["signals"]["left"]["normal"]="inward"
    if fault=="missing": r["readback"]["quantities"].pop("wall")
    if fault=="veto": plan["veto"]=True
    if fault=="wrong-case": r["case_id"]="two"
    if fault=="wrong-unit": plan["signals"]["setpoint"]["unit"]="Pa"
    if fault=="clock": plan["signals"]["left"]["window"]="last cycle"
    if fault=="duplicate": plan["signals"]["left"]["selection"]="right"
    if fault=="no-evidence": d["numerical_verification"]={"status":"PASS"}
    if fault=="raw-setting": plan["conditions"]["cold"]["observed"]="setpoint"
    result=review(d,r,e)
    assert result["status"]==nv.UNKNOWN and result["gaps"]
    assert result["paper_scores"]["bulk"]["status"]=="PASS"


def test_budget_and_immutable_scope():
    d,r,e=fixture("fluent")
    r["readback"]["raw"]["bulk"]=100.03
    assert review(d,r,e)["status"]==nv.SUPPORTED
    original=wf.digest(d["numerical_verification"])
    d["numerical_verification"]["accuracy"]["bulk"]["solution"]["budget"]["absolute"]=.02
    assert wf.digest(d["numerical_verification"])!=original
    assert review(d,r,e)["status"]==nv.CONFLICT


def test_flow_totals_do_not_certify_profile_or_split():
    signals=dict(q=1,area=1,rho=1,mu=1,length=1,profile=2,branch1=.3,branch2=.7)
    flow=criterion("condition/Re","1",.02,kind="bulk_re",area="area",volume="q",density="rho",
            viscosity="mu",length="length",normal="inward",definition="constant_property_bulk",role="realization",paper=1)
    def check(spec):
        out={}
        nv.condition(out,spec,lambda k,u:signals[k],{},"Re")
        return out
    assert check(flow)["status"]==nv.SUPPORTED
    assert check(dict(flow,role="response",paper=3))["status"]=="OBSERVED"
    assert signals["branch1"]+signals["branch2"]==signals["q"]
    for name,v in (("profile",1),("branch1",.5),("branch2",.5)):
        assert check(criterion("condition/"+name,"m/s",.01,observed=name,role="realization",paper=v))["status"]==nv.CONFLICT
    signals["q"]=.8
    assert nv.si.balance(expected_faces=["a","b"],outward=dict(a=-.8,b=.8),source=0,accumulation=0)["residual"]==0
    assert check(flow)["status"]==nv.CONFLICT


@pytest.mark.parametrize("eq,unit",[("mass","kg/s"),("species","kg/s"),("charge","A"),("force","N")])
def test_balance(eq,unit):
    signals=dict(a=-4,b=1,c=2,s=3,storage=4)
    spec=criterion("balance/vol",unit,.001,equation=eq,control_volume="vol",window="step n",
        regime="transient",frame="relative_to_boundary",flux_kind="field_integral",storage="storage",
        source="s",source_definition="production",storage_definition="d/dt",faces=["a","b","c"],
        outward=dict(a="a",b="b",c="c"))
    out={}
    nv.balance(out,spec,lambda k,u:signals[k])
    assert out["residual"]==0 and out["status"]==nv.SUPPORTED
    signals.update(a=1e-29,b=-1e-29,c=0,s=0,storage=0)
    nv.balance(out,spec,lambda k,u:signals[k])
    assert out["residual"]==0 and "normalized_residual" not in out
    if eq=="force": assert nv.scope({},{"physics":"solid mechanics"})=={"force"}


@pytest.mark.parametrize("axis",["quadrature","sampling","solver","geometry"])
def test_confounding(axis):
    a,b=dict(space=2,time=1,**{axis:1}),dict(space=1,time=1,**{axis:2})
    def compare(key):
        return nv.trend([dict(axes=a,value=1),dict(axes=b,value=1)],key)["classification"]
    assert compare("space")=="CONFOUNDED"
    b["space"]=2
    assert compare("space")==compare("time")=="WRONG_AXIS"


def test_qoi_specific():
    spec=criterion("accuracy/T/grid","K",.1,axis="space",method="gci",definition="mean",window="steady",
        systematic_family="uniform",smoothness="polynomial",asymptotic_evidence="exact quadratic truncation",
        other_errors="exact integration",safety_factor=1.25,factor_basis="NASA spatial convergence example")
    samples=[dict(asset=str(x),fixed="one slab",mesh=str(x),axes=dict(space=x),comparable=True,
        values={"T":100+x*x,"second":100+10*x*x}) for x in (1,.5,.25)]
    out={}
    nv.accuracy(out,spec,"T","K",samples)
    assert out["observed_order"]==pytest.approx(2) and out["status"]==nv.SUPPORTED
    nv.accuracy(out,spec,"second","K",samples)
    assert out["status"]==nv.CONFLICT
    for values in ([4,1,2],[1,1,1],[1,2,4]):
        with pytest.raises(ValueError): nv.richardson([4,2,1],values)
    samples[1]["mesh"]=samples[-1]["mesh"]
    with pytest.raises(ValueError): nv.accuracy({},spec,"T","K",samples)
    with pytest.raises(ValueError): nv.accuracy({},spec,"T","K",samples[:2])


def test_evidence_not_fitting():
    d,r,e=fixture("fluent")
    plan=d["numerical_verification"]
    out=dict(history=[],best=None)
    def add(v,power):
        r["readback"]["raw"].update(bulk=v,left=power)
        t=dict(scores=science_review.evaluate(d["metrics"],r),events=e,asset=r["input_sha256"],
               residuals=dict(bulk=str(v-100)))
        nv.record(d,dict(binding=dict(verification_sha256=wf.digest(plan))),r,t,out)
        out["history"].append(t)
        return t
    first=add(100.02,10)
    out["best"]=first
    worse=add(100,15)
    assert not assumption_search.retain(first,worse) and worse["decision"]=="REVERT"
    assert not nv.permitted(plan,"x",dict(domain="material"),worse["verification"])
    assert len(out["verification_progress"])==2


@pytest.mark.parametrize("fault",["warning","mismatch","missing-profile","missing-branch","wrong-solution",
                                  "posthoc","different-window","moving","time","unsupported-budget"])
def test_no_false_certificate(fault):
    doc,row,events=fixture()
    plan=doc["numerical_verification"]
    report=dict(binding=dict(verification_sha256=wf.digest(plan)))
    if fault=="warning": row["readback"]["warnings"]=["inspect residual history"]
    if fault=="mismatch": row["readback"]["quantities"]["bulk"]["computed"]=300
    if fault=="wrong-solution": plan["signals"]["wall"]["solution"]="earlier"
    if fault=="missing-profile": plan["required_observations"]=["profile"]
    if fault=="missing-branch": plan["required_observations"]=["branch-A","branch-B"]
    if fault=="posthoc": plan["conditions"]["cold"]["budget"]["absolute"]=1
    if fault=="different-window": doc["metrics"]["bulk"]["window"]="cycle"
    if fault=="moving": plan["moving_boundary"]=True
    if fault=="time": doc["analysis_type"]="transient"
    if fault=="unsupported-budget": plan["balances"]["power"].pop("budget")
    if fault!="posthoc":
        report["binding"]["verification_sha256"]=wf.digest(plan)
    trial=dict(asset="grid",events=events,scores=science_review.evaluate(doc["metrics"],row))
    nv.record(doc,report,row,trial,dict(history=[]))
    assert not nv.supported(trial)
    if fault=="unsupported-budget":
        assert trial["verification"]["checks"]["balance/power"]["residual"]==0


def test_frozen_score_sensitive_and_closed_domain():
    doc,row,e=fixture()
    p=doc["numerical_verification"]
    p["balances"]["power"].update(outward={},faces=[],closed_impermeable="adiabatic closed boundary")
    assert review(doc,row,e)["checks"]["balance/power"]["residual"]==0
    doc["metrics"]["bulk"]["reference"]=87
    p["bounds"]=dict(bulk=dict(unit="K",source="synthetic absolute bound",correlations="worst case",
        total_bound_derivation="triangle inequality",review="synthetic independent review",
        terms={"accuracy/bulk/solution":dict(unit="K",bound=.1,sensitivity=1,basis="synthetic interval")}))
    result=review(doc,row,e)
    assert result["uncertainty"]["bulk"]["score_sensitive"]
    assert result["status"]==nv.UNKNOWN and result["paper_scores"]["bulk"]["status"]=="PASS"


def test_staged_refinement_retains_worse_score_and_rejects_reused_solution():
    doc,row,e=fixture("fluent")
    plan=doc["numerical_verification"]=slab("a","b","c")
    plan["signals"]["h"]=signal("m","grid spacing",factor="space")
    plan["axes"]={"space":"h"}
    plan["accuracy"]["bulk"]=dict(grid=criterion("accuracy/bulk/grid","K",.1,axis="space",
        method="richardson",definition="mean",window="steady",systematic_family="uniform 1D",
        smoothness="quadratic",asymptotic_evidence="synthetic exact quadratic truncation",
        other_errors="synthetic exact integration"))
    doc["metrics"]["bulk"]["reference"]=101
    history=[]
    for tag,h in zip("abc",(1,.5,.25)):
        row.update(input_sha256=tag,terminal_sha256=tag)
        e["job_key"]=[tag]
        row["readback"]["raw"].update(bulk=100+h*h,h=h)
        scores=science_review.evaluate(doc["metrics"],row)
        result=nv.assess(doc,row,e,scores,history)
        history.append(dict(verification=result))
    assert result["status"]==nv.SUPPORTED
    assert history[0]["verification"]["status"]==history[1]["verification"]["status"]==nv.UNKNOWN
    assert float(result["paper_scores"]["bulk"]["error"])>0
    assert result["checks"]["accuracy/bulk/grid"]["extrapolated"]==pytest.approx(100)
    e["job_key"]=["b"]
    assert nv.assess(doc,row,e,scores,history[:-1])["status"]==nv.UNKNOWN
    plan["signals"]["h"]["factor"]="quadrature"
    assert nv.assess(doc,row,e,scores,history[:-1])["status"]==nv.UNKNOWN


def test_parallel_and_thermal_inventory():
    doc=dict(physics={"flow":"fluid flow","solid":"heat transfer"},metrics={},
             numerical_verification=dict(flow=dict(branches=["A","B"],uniform_inlet=True,
                                                    backflow=True,pressure_drop=True)))
    inventory=nv.requirements(doc)
    assert inventory["equations"]==["energy","mass"]
    assert set(inventory["required_observations"])=={"A","B","profile","transverse","forward_flux",
                                                     "reverse_flux","upstream_pressure","downstream_pressure"}
    assert nv.scope({},dict(physics={"solid":"solid mechanics"}))=={"force"}
