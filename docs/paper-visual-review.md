# Review paper figures against the model

Use the existing offline paper_figure_analyze tool in the evidence workspace. Do not
send papers to additional providers. Keep the original document, its digest and the
frozen case definition. All operations produce review material only.

## Read figures before writing the model

1. Run pdf_index for the PDF, optionally with {"pages":[2,3]}. Pages are one-based.
   Inspect the whole page and the enlarged detail together. The index records caption
   candidates, nearby caption pages, vector line patterns, nearby line endpoints in
   page coordinates, possible panel letters and image hashes. These are geometric hints.
   A single union crop may span multiple panels or include prose. Preserve units, scale
   bars, arrows and legends. Use pdf_crop with a checked PDF-point bbox for a closer view.
2. Link each panel to the relevant case, table, symbol definition and comparison type.
   Trace both ends of dimension arrows. Identify whether they refer to a wall, a
   centerline or two different surfaces. Never measure physical dimensions by pixel
   scaling in an unscaled schematic. On scans, use local OCR if available and verify
   the source visually. Purely visual evidence does not satisfy a textual coefficient
   citation. An unreadable source remains unresolved.
3. In an authorized new study set improvement.visual_review to true. Initial construction
   uses construction.pages, narrowed by construction.figures when supplied. Omit figures
   for automatic detection. An empty list excludes all figures. Physics discovery uses
   improvement.figure_pages when supplied, otherwise the frozen PDF. For limited scope
   explicitly set both lists. Review only necessary pages in long papers. The setting
   does not enable research, a revision, a new clock or access to new files.
4. Before release, compare the proposed model against the original definitions. Check
   actual selected domain counts, boundary locations, normals and areas where available.
   Never substitute a parameter name for a physical measurement. A missing native
   quantity is an evidence gap. Specify useful diagnostic_readbacks in the original
   authorized recipe. Do not add unapproved setters to a frozen case.

## Compare declared and measured values

For COMSOL, add links to existing named inputs and diagnostic quantities under improvement.
For example, the first maps a direct literal. The second applies only if the diagram
explicitly defines a same-wall peak-to-peak distance and the model length unit matches.

~~~json
{
  "visual_review": true,
  "figure_pages": [2,3],
  "visual_checks": [
    {"input":"W","page":3,"panel":"1(b)","slot":"param.W","quantity":"channel_width"},
    {"input":"A","page":3,"panel":"1(b)","slot":"cosine.offset","quantity":"wall_range",
     "definition":"same_wall_peak_to_peak","basis":"Fig. 1(b) arrows join crest and trough on the same wall"}
  ]
}
~~~

Input names, slots and quantities are examples. Only use confirmed mappings. Compare
in one consistent unit. The cosine rule requires one explicit geometry lengthUnit and
a direct literal times Math.cos. A coefficient of 0.125 mm gives a 0.250 mm range.
Duplicated or indirect settings remain unresolved. Literal matching is static inspection,
not proof of execution or model topology. For a prebuild report the model delta can
be present while the native quantity remains UNRESOLVED. Check reopened measurements
after execution. Review deltas and conflicts independently. A zero delta cannot attest
to selection identity. No readback is synthesized.

The construction author receives page context. A physics-discovery-v1 proposal and
its independent critic receive the same visual evidence for each actual trial. Latest
readback and retained anchor can differ after a REVERT. Record which one is used.
Use only an authorized, falsifiable hypothesis supported by source text. If the
necessary correction has no native binding, record the reason. Retain the original
response history, deadlines, user metrics and vetoes.

## Digitize without changing the score

- series takes the same roi, x_axis, y_axis and rgb_distance_max as curve, plus
  a series list of objects with a unique label, mode (curve or scatter) and rgb.
  Scatter also requires marker_span_px such as [3,7] for the observed symbol size.
  Inspect each overlay and the original legend. Black is [0,0,0]. Keep dashed gaps.
  Same-color tracks with overlapping color tolerances require separate panels or a
  different evidence source. Do not guess at intersections or promote estimates.
- field_pair compares registered equal-size field regions, with separate paper and
  simulation field specifications as for field. Provide aligned=true only after
  checking physical scale, mask and coordinate registration. Supply quantity, unit,
  case, section, orientation, simulation_image and simulation_sha256. Use linear
  vertical colorbars. Read the common matched fraction alongside the estimates.
  Compare the maximum location, distribution and mean absolute difference on shared
  pixels. Nonunique colors, annotations and interpolation may distort the result.
  Use native quantities for scientific decisions.
- The diagnostic questions in next_review are selected by the declared physics and
  metrics. Preserve the mechanism, falsifier and tested outcome in each case record.
  Reuse the diagnostic reasoning in related cases, never a fitted target or an
  unverified physical parameter. Sensitivity and conservation remain scope-dependent.
