"""Diagnostics on measured SI inputs. No solver, acceptance or budget changes."""
import argparse
import json
import math
from pathlib import Path


def number(x, positive=False):
    if type(x) not in (int,float) or not math.isfinite(x) or (positive and x<=0):
        raise ValueError("expected finite SI value with physical sign")
    return x


def bulk(*, area_m2, volume_in_m3_s, rho_kg_m3, mu_pa_s,
          length_m=None, wetted_perimeter_m=None):
    """Bulk inlet velocity. Use the paper's explicit length when specified."""
    area = number(area_m2,True)
    if (length_m is None)==(wetted_perimeter_m is None):
        raise ValueError("choose paper length OR hydraulic diameter")
    length = number(length_m,True) if length_m is not None else 4*area/number(wetted_perimeter_m,True)
    velocity = number(volume_in_m3_s,True)/area
    re = number(rho_kg_m3,True)*velocity*length/number(mu_pa_s,True)
    return dict(length_m=length,bulk_m_s=velocity,measured_re=number(re))


def inlet(*, target_re, **measurements):
    result=bulk(**measurements)
    return dict(result,relative_error=abs(result["measured_re"]-number(target_re,True))/target_re)


def balance(*, expected_faces, outward, source, accumulation):
    """Signed outward flux per boundary, positive source and storage increase."""
    if (not isinstance(expected_faces,list) or not expected_faces
            or not all(isinstance(x,str) and x.strip() for x in expected_faces)
            or not isinstance(outward,dict) or len(set(expected_faces))!=len(expected_faces)):
        raise ValueError("unique frozen boundary IDs required")
    if set(expected_faces)!=set(outward):
        raise ValueError("boundary coverage differs from frozen control volume")
    total = math.fsum(number(x) for x in outward.values())
    return dict(net_outward=total,residual=total+number(accumulation)-number(source))


def heat(*, area_m2, flux_w_m2, specified_power_w):
    watts = number(area_m2,True)*number(flux_w_m2)
    return dict(applied_w=watts,difference_w=watts-number(specified_power_w))


def semantics(*, reference, observed):
    if not isinstance(reference,dict) or not isinstance(observed,dict):
        raise ValueError("metric objects required")
    keys = ("quantity","unit","selection","weighting","window","condition","definition")
    mismatch = [k for k in keys if not reference.get(k) or reference[k]!=observed.get(k)]
    return {"unresolved_or_different": mismatch}


def diagnose(request):
    functions = dict(inlet=inlet,mass=balance,energy=balance,heat=heat,metric=semantics)
    if not isinstance(request,dict):
        return {"diagnostics":{"request":{"status":"NEEDS_EVIDENCE"}},"acceptance":"NOT_EVALUATED"}
    results = {}
    for key,entry in request.items():
        try:
            result = functions[key](**entry)
            json.dumps(result,allow_nan=False)
            results[key] = result
        except (KeyError,TypeError,ValueError,OverflowError) as exc:
            results[key] = {"status":"NEEDS_EVIDENCE","detail":str(exc)}
    return {"diagnostics":results,"acceptance":"NOT_EVALUATED"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt",type=Path)
    print(json.dumps(diagnose(json.loads(parser.parse_args().receipt.read_text(
        encoding="utf-8-sig"))),indent=2,allow_nan=False))
