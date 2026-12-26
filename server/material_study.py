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


PROPERTIES=dict(k="thermal_conductivity",rho="density",mu="viscosity",cp="specific_heat")


def frozen_water(spec):
    if "water_table" not in spec:
        return WATER
    from hashlib import sha256
    import struct
    pin=spec["water_table"]
    rows=pin["rows"]

    if (not isinstance(rows,list) or len(rows)<2 or not str(pin.get("source") or "").strip()
            or any(set(row)!={"T",*PROPERTIES} or any(type(x) not in (float,int) or
                   not math.isfinite(x) or x<=0 for x in row.values()) for row in rows)
            or any(a["T"]>=b["T"] for a,b in zip(rows,rows[1:]))):
        raise ValueError("invalid frozen SI water table")
    raw=b"".join(struct.pack("<5d",*(r[k] for k in ("T","rho","mu","cp","k"))) for r in rows)
    if sha256(raw).hexdigest()!=pin["sha256"]:
        raise ValueError("changed frozen water table")
    return rows


def verify_water(settings,plan):
    if "water_table" in plan:
        rows=frozen_water(plan)
        zone=settings.setup.cell_zone_conditions.fluid["liquid"]
        owner=zone if plan.get("version") in ("23.1","23.1.0") else zone.general
        if owner.material.get_state()!="water":
            raise ValueError("frozen water is not assigned to the liquid zone")
        mat=settings.setup.materials.fluid["water"]
        for key,prop in PROPERTIES.items():
            configure(mat,key,getattr(mat,prop),rows,write=False,
                      legacy=plan.get("version") in ("23.1","23.1.0"))


def configure(mat,key,setting,rows=None,*,write=True,legacy=False):
    table=[dict(item=row["T"],value=row[key]) for row in (WATER if rows is None else rows)]
    if write:
        setting.option.set_state("piecewise-linear")
        if legacy:
            setting.piecewise_linear.set_state([[r["item"],r["value"]] for r in table])
        else:
            setting.piecewise_linear.data_points.set_state(table)
    s=setting.get_state()
    state=s["piecewise_linear"]
    if legacy:
        if (s["option"]!="piecewise-linear" or not isinstance(state,list) or len(state)!=len(table)
                or any(not isinstance(pair,list) or len(pair)!=2 or
                       any(type(x) not in (int,float) or not math.isclose(x,row[k],rel_tol=1e-7)
                           for x,k in zip(pair,("item","value"))) for pair,row in zip(state,table))):
            raise ValueError("temperature table readback "+key)
        return
    if (s["option"]!="piecewise-linear" or state["function_of"]!="temperature" or
        len(state["data_points"])!=len(table) or
        any(not math.isclose(a[k],b[k],rel_tol=1e-7) for a,b in zip(table,state["data_points"]) for k in a)):
        raise ValueError("temperature table readback "+key)
