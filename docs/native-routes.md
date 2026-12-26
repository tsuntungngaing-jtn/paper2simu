# Structured Fluent construction and single-case score binding

Use an original, selected, authorized round. Keep the original paper, case provenance, fixed inputs, selection and case clock. Never promote a review draft, a saved historical solution or a post-submission task to a new baseline.

## Construction

For a structured program, declare the following fields inside construction alongside the existing grid, dimensions, base, materials, input bindings, iterations and paper evidence. This fragment describes two independent mass-flow zones and a pressure outlet grouping two disconnected openings. No other fluid boundary touches the exterior in this example.

```json
{
  "extent_mm":[6,4,4], "grid":[6,4,4], "base_mm":1,
  "cad_backend":"structured", "viscous":"sst",
  "edges_mm":{"y":[0,0.75,2,3.25,4]},
  "heater_mm":[1,5,0.75,3.25], "bottom_w_m2":1000000,
  "boundaries":{
    "x-":{"role":"inlet","zone":"left","count":1},
    "x+":{"role":"inlet","zone":"right","count":1},
    "z+":{"role":"outlet","zone":"top","count":2}
  },
  "inlet_kg_s":{"left":0.001,"right":0.002},
  "report_map":{
    "pin":{"kind":"pressure","zones":["left","right"],"unit":"Pa"},
    "pout":{"kind":"pressure","zones":["top"],"unit":"Pa"},
    "tw":{"kind":"temperature","zones":["heater"],"unit":"K"},
    "tf":{"kind":"fluid_temperature","zones":["liquid"],"unit":"K"}
  }
}
```

Each exposed side has one named role and an exact number of face-connected patches. Use wall or symmetry explicitly for other exposed fluid sides. Symmetry continues through the solid on that plane. Mixed roles on one side require another builder. Omit the old inlet_face/outlet_face and counts when using boundaries. Supply a mass flow per inlet zone with total temperature inlet_k, or omit inlet_kg_s and supply a common velocity_m_s. Pressure outlets use solver defaults. Confirm pressure, turbulence defaults, backflow, material laws and heat area against the source. Use fixed_solid copper with profile 3 or 4 and the declared solid constants in the legacy silicon slot to preserve an explicit copper conductivity.

Each x, y or z edge list spans zero to the extent and must have grid count plus one entries. Place edges at features that need exact areas. The heater rectangle is [xmin,xmax,ymin,ymax] on the bottom in mm. Its perimeter must coincide with grid edges. Other bottom cells remain unheated. A topology probe does not establish mesh suitability.

## Partial solids and frozen water

For a body with external fluid extensions, use an explicit solid envelope. Set
`solid_boxes_mm` to the union of axis-aligned boxes in x-low, x-high, y-low,
y-high, z-low, z-high order. Include `solid_source`, `heater_mm`, `boundaries`
and `void_boundary` set to `adiabatic-wall`. All box edges must align to grid
edges. Fluid takes precedence. Remaining space has no cells. Specify
`void_wall` in construction and plan to group fluid faces adjacent to empty
space with an existing declared wall zone and verify its stationary, no-slip,
zero-flux settings on load and reopen. Otherwise the separate zone is outer.
Compare solid and fluid volumes, symmetry, heated area, single-sided contact
by axis, void-facing area and mesh connectivity with the source model.

For profile 2 or 4, pin the same `water_table` in construction and plan.
Provide a source, rows of positive SI numbers keyed by T, rho, mu, cp, k
in strictly increasing temperature order, and sha256 of the concatenated
little-endian five-double records in that column order. Preserve the original
source precision. The builder verifies the table and the native worker checks
all four properties and the assigned liquid material after loading and on
independent reopen. Never substitute the packaged table for a pinned table.
See tests/test_solid_domain.py for synthetic examples.

## Freeze reports and scores

Copy the same report_map to the plan and score sidecar and list its keys in reports in the same order in both files. For SST also declare viscous as sst in the plan. A prepared external case must already contain those named definitions. Verify the selected zones before use. The owned worker checks report type, field and zone collection on load and independent reopen. Verify one side of a coupled interface only. An area mean, mass mean and cell volume mean are distinct. See server/native_reports.py for SI units and supported kinds. Version labels for 2023 R1 and 2024 R2 require matching vendor enum values 23.1.0 and 24.2.0 respectively.

The score sidecar specifies paper, case_id, operation_id, case_sha256, reports, report_map and metrics. Keep each reference, definition, source and unit. Derived inputs identify a report, unit and selection. Use nu_wall_bulk with wall and fluid plus scale_K, darcy_pressure with inlet and outlet plus scale_per_Pa, fluid_temperature with fluid, or delta_p with pin and pout. For area-normalized resistance in cm2 K/W use area_resistance with wall and inlet temperatures, or area_resistance_supply with wall and fixed supply_K. Both divide the temperature difference by flux_W_cm2. Document each physical scale in scale_source. Never infer it from the target.

For an unbound task with a fresh native case, run this read-only preflight from the package root. The filenames after --bind-round are siblings of task.json. Supply the real authorization reference, construction source and independently checked score digest.

```text
python -m server.score_binding task.json --bind-round selection.json scores.json AUTH_REF CASE_SOURCE SCORES_SHA256
python scripts/case_flow.py new EFFECTIVE_TASK
```

The first command calls case_flow.run("new", ..., False) and emits the effective task path. Existing bound tasks use the second command directly. Check native_state, score_routes, revision_authorized and trial_policy. Preflight creates immutable local task snapshots and submits nothing. A valid grant plus response-v1 in the original task enables ordinary correction. Preserve diagnostic_readbacks from the source task. Never infer a diagnostic tolerance from a paper target. An externally prepared case can be scored without being rebuildable. Automatic construction revisions require the matching build manifest, accepted program and evidence-backed adjustable inputs before submission.

Use the established execution route for the authorized task. On a miss, compare the independent readback with the frozen metrics. On seed exhaustion, the researcher receives optional paired sensitivity for eligible continuous axes, with other coordinates fixed. It uses signed residuals in tolerance units and excludes opaque or invalid rows. No proposal changes permissions. Save, reopen and score each trial before KEEP or REVERT. Record unsupported changes and missing evidence. Never reset the first submission deadline.

Offline checks use synthetic SDK objects and isolated tasks. Verify release-specific settings, material and boundary readbacks, actual saved report definitions and each correction on the target host before claiming native success.
