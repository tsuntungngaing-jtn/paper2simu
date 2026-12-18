"""Opt-in v231 isothermal duct. Read the round's own Case, never a fixture."""
import math

PROFILE = "isothermal_duct_v231"
REPORTS = ["round-pin", "round-pout"]


def initialize(session, plan):
    setup = session.settings.setup
    init = session.settings.solution.initialization
    props = plan["duct"]
    if (setup.models.energy.enabled() or setup.models.viscous.model() != "laminar"
            or session.settings.solution.methods.p_v_coupling.flow_scheme() != "SIMPLE"
            or setup.cell_zone_conditions()["fluid"]["duct-air"]["material"] != "air"):
        raise ValueError("wrong flow model or material")
    air = setup.materials.fluid["air"]()
    bc = setup.boundary_conditions()
    wall = bc["wall"]["walls"]
    if wall["motion_bc"] != "Stationary Wall" or wall["shear_bc"] != "No Slip":
        raise ValueError("expected stationary no-slip duct")
    for actual, target in (
        (air["density"]["value"], props["rho"]),
        (air["viscosity"]["value"], props["mu"]),
        (bc["velocity_inlet"]["inlet"]["vmag"]["value"], props["U_m_s"]),
        (bc["pressure_outlet"]["outlet"]["gauge_pressure"]["value"], 0),
    ):
        if not math.isclose(actual, target, rel_tol=1e-8, abs_tol=1e-12):
            raise ValueError("duct state changed")
    defaults = init.set_defaults()
    if any(defaults[key] != 0 for key in ("pressure","x-velocity","y-velocity","z-velocity")):
        raise ValueError("nonzero pressure or velocity defaults")
    # Standard initialization from the stored defaults. Never hybridize this case.
    session.tui.solve.initialize.initialize_flow()


def endpoint_reports(settings):
    # Create transient reports only after the solved files are saved and reopened.
    reports = settings.solution.report_definitions.surface
    for key, zone in zip(REPORTS, ("inlet", "outlet")):
        if key in reports.get_object_names():
            raise ValueError("unexpected report name collision")
        reports[key] = {}
        item = reports[key]
        item.report_type.set_state("surface-areaavg")
        item.surface_names.set_state([zone])
        item.field.set_state("pressure")
        if (item.surface_names.get_state() != [zone] or item.field.get_state() != "pressure"
                or item.report_type.get_state() != "surface-areaavg"):
            raise ValueError("static pressure report mismatch")


def endpoints(raw, props):
    values = {}
    for entry in raw:
        for key, row in entry.items():
            if key in values or key not in REPORTS or not row:
                raise ValueError("ambiguous endpoint report")
            values[key] = row[0]
    if set(values) != set(REPORTS):
        raise ValueError("missing endpoint report")
    pin, pout = (values[name] for name in REPORTS)
    if not all(math.isfinite(x) for x in (pin, pout)):
        raise ValueError("nonfinite endpoint pressure")
    z = props["Dh_m"] * props["Re"] * props["xi_out"]
    return dict(pin_pa=pin, pout_pa=pout, delta_p_pa=pin-pout, z_m=z,
                fappRe=props["Dh_m"]**2*(pin-pout)/(2*props["mu"]*props["U_m_s"]*z),
                scope="OUTLET_ONLY_NOT_FIGURE_ACCEPTANCE", figure_acceptance=False)
