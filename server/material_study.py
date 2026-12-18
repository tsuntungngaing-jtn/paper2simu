"""Discrete conditional hypotheses for water/solid studies. Temperatures in K."""
from pathlib import Path
import math
import json

KEY="property_case"
CASES={1:"Si / constant",2:"Si / water(T)",3:"Cu / constant",4:"Cu / water(T)"}
WATER=json.loads(Path(__file__).with_name("water21.json").read_bytes())


def register(doc,spec,inputs):
    cfg=doc.get("improvement",{})
    if cfg.get("material_study")!="Si-Cu-water" or cfg.get("parameter_learning")!="study-v3":
        return
    if KEY in inputs or not 278.15<=spec["inlet_k"]<=368.15:
        raise ValueError("invalid material study domain")
    inputs[KEY]=dict(unit="category",domain="material",positive=True,
        assumed_range=dict(initial=1,lower=1,upper=4,unit="category",
        source="Explicit conditional Si/Cu and water hypotheses, not author data",
        basis="1 Si constant, 2 Si water(T), 3 Cu constant, 4 Cu water(T). Copper 400 W/m/K, 8960 kg/m3, 385 J/kg/K per historical library scenario. Water IAPWS97 Python iapws 1.5.5 at 0.1 MPa."))
    spec["profile"]=1


def profile(model):
    return model.get("program",{}).get("spec",{}).get("profile",1)


def configure(mat,key,setting):
    table=[dict(item=row["T"],value=row[key]) for row in WATER]
    setting.option.set_state("piecewise-linear")
    setting.piecewise_linear.data_points.set_state(table)
    s=setting.get_state()
    state=s["piecewise_linear"]
    if (s["option"]!="piecewise-linear" or state["function_of"]!="temperature" or
        len(state["data_points"])!=len(table) or
        any(not math.isclose(a[k],b[k],rel_tol=1e-7) for a,b in zip(table,state["data_points"]) for k in a)):
        raise ValueError("temperature table readback "+key)
