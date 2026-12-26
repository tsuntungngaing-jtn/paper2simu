"""Synthetic source and native observations. No solver connection."""
import hashlib
from pathlib import Path
import pytest
from server import paper_visual as visual,program_author
from server.figure_analysis import analyze_figure


@pytest.fixture
def article(tmp_path):
    pdf=pytest.importorskip("pymupdf")
    root=tmp_path.resolve()
    with pdf.open() as doc:
        doc.new_page().insert_text((30,50),"As shown in Fig. 1, the pressure taps differ.")
        page=doc.new_page()
        page.draw_rect((80,100,260,200))
        page.draw_line((80,150),(260,150))
        page.insert_text((85,120),"(b)")
        page.insert_text((120,140),"A")
        doc.new_page().insert_text((35,60),"Fig. 1(b). Channel dimensions and boundary conditions")
        doc.new_page().insert_text((35,60),"Table 2. Fluid properties")
        doc.save(root/"paper.pdf")
    return root


def test_page_link_and_scope(article,monkeypatch):
    result=analyze_figure(article,"pdf_index","paper.pdf",{})
    assert result["success"] and result["scientific_status"]=="NOT_RUN"
    geometry,caption,table=result["pages"]
    assert geometry["page"]==2 and geometry["adjacent_caption_pages"]==[3]
    assert {v["text"] for v in geometry["label_candidates"]}=={"A","(b)"}
    assert next(v for v in geometry["label_candidates"] if v["text"]=="A")["nearby_line_endpoints"]
    assert [v["view"] for v in geometry["views"]]==["page","detail"]
    assert caption["captions"][0]["roles"]==["geometry","boundary"]
    assert table["captions"][0]["roles"]==["materials"]
    for item in result["pages"]:
        for view in item["views"]:
            assert hashlib.sha256(Path(result["files"][view["index"]]).read_bytes()).hexdigest()==view["png_sha256"]
    monkeypatch.setattr(program_author.science_inputs,"lookup",lambda *args:[])
    doc=dict(paper_file="paper.pdf",construction=dict(pages=[1,2,3],intent="channel"),improvement={})
    assert program_author.source(article,doc)[1]==[]
    doc["improvement"]["visual_review"]=True
    payload,images=program_author.source(article,doc)
    assert payload["figure_pages"]==[2,3] and len(images)==3
    doc["construction"]["figures"]=[4]
    with pytest.raises(ValueError,match="scope"):
        program_author.source(article,doc)


def test_reopened_measurement_is_separate(article):
    folder=article/".paper2simu-local"/"revision-test"
    folder.mkdir(parents=True)
    recipe=folder/"NativeRecipe.java"
    recipe.write_text('model.param().set("W", "0.28[mm]");')
    row=dict(input_sha256=hashlib.sha256(recipe.read_bytes()).hexdigest(),folder=str(folder),
             readback=dict(quantities=dict(width=dict(computed=.27,reopened=.27))))
    paper=hashlib.sha256((article/"paper.pdf").read_bytes()).hexdigest()
    report=dict(binding=dict(repair_source=dict(paper_sha256=paper)))
    check=dict(input="W",slot="param.W",quantity="width",page=2,panel="1(b)")
    report["inputs"]=dict(W=dict(unit="mm",selected=dict(kind="reported",source="Fig. 1b",value=.28)))
    doc=dict(paper_file="paper.pdf",inputs=dict(W=dict(unit="mm")),
             diagnostic_readbacks=dict(width=dict(unit="mm")),improvement=dict(visual_checks=[check]))
    data,_=visual.context(article,doc,report,dict(solver="comsol"),
                          dict(input_sha256=row["input_sha256"]),build_asset=recipe)
    assert data["phase"]=="PREBUILD" and data["checks"][0]["model_minus_paper"]==0
    assert data["checks"][0]["status"]=="UNRESOLVED" and "reopened" not in data["checks"][0]
    def status():
        data,images=visual.context(article,doc,report,dict(solver="comsol"),row)
        return data["checks"][0]
    assert status()["reopened_minus_model"]==pytest.approx(-.01)
    assert status()["status"]=="REVIEW_DELTAS"
    row["readback"]["quantities"]["width"]["reopened"]=.28
    assert status()["status"]=="READBACK_CONFLICT"
    doc["diagnostic_readbacks"]["width"]["unit"]="m"
    assert status()["status"]=="UNRESOLVED"
    recipe.write_text("changed")
    with pytest.raises(ValueError,match="recipe"):
        status()


def test_cosine_requires_reviewed_definition():
    code='model.component("c").geom("g").lengthUnit("mm");\ndouble offset = .125*Math.cos(Math.PI*z);'
    slots=visual.literals(code)
    mapping=dict(input="A",page=3,panel="1(b)",slot="cosine.offset",quantity="wall_range")
    decisions=dict(A=dict(unit="mm",selected=dict(kind="reported",source="Fig. 1(b)",value=.25)))
    doc=dict(improvement=dict(visual_checks=[mapping]),
             diagnostic_readbacks=dict(wall_range=dict(unit="mm")))
    row=dict(readback=dict(quantities=dict(wall_range=dict(computed=.25,reopened=.25))))
    def result():
        return visual.reconcile(doc,row,[dict(page=3,graphics=1)],slots,decisions)[0]
    assert result()["status"]=="UNRESOLVED"
    mapping.update(definition="same_wall_peak_to_peak",basis="Dimension ends on the same wall at crest and trough")
    assert result()["coefficient"]==.125 and result()["model_minus_paper"]==0
    decisions["A"]["conditional"]=True
    assert result()["status"]=="UNRESOLVED"
    decisions["A"]["conditional"]=False
    for ambiguous in ("// "+code, code.replace("z);","z) + Math.sin(z);"),
                      code+"\noffset = .250*Math.cos(Math.PI*z);", code+"\noffset = other;",
                      code+"\noffset *= 2;"):
        slots=visual.literals(ambiguous)
        assert result()["status"]=="UNRESOLVED"


def test_domain_questions_are_selective():
    checks=list(visual.domain_checks({"metrics":{"f":"Darcy friction"}}))
    assert [c[0] for c in checks]==["channel"]
    assert not list(visual.domain_checks({"metrics":{"stress":"MPa"}}))


def test_mixed_series(tmp_path):
    image=pytest.importorskip("PIL.Image")
    pytest.importorskip("numpy")
    raster=image.new("RGB",(40,40),"white")
    for x in range(4,36):
        raster.putpixel((x,14),(255,0,0))
    for x in (8,25):
        for i in range(3):
            for j in range(3):
                raster.putpixel((x+i,22+j),(0,0,0))
    raster.save(tmp_path/"plot.png")
    spec=dict(roi=[0,0,40,40],x_axis=dict(pixels=[0,39],values=[1,10],scale="log10"),
              y_axis=dict(pixels=[39,0],values=[0,10]),
              series=[dict(label="simulation",mode="curve",rgb=[255,0,0]),
                      dict(label="experiment",mode="scatter",rgb=[0,0,0],marker_span_px=[2,4])])
    result=analyze_figure(tmp_path,"series","plot.png",spec)
    assert [v["points"] for v in result["series"]]==[32,2]
    assert result["may_promote_to_reported"] is False
    spec["series"][1]["rgb"]=[251,0,0]
    assert analyze_figure(tmp_path,"series","plot.png",spec)["status"]=="BLOCKED"


def test_field_pair(tmp_path):
    image=pytest.importorskip("PIL.Image")
    pytest.importorskip("numpy")
    for name,x in (("a",0),("b",1)):
        raster=image.new("RGB",(6,3),"black")
        for y,value in enumerate((255,128,0)):
            raster.putpixel((5,y),(value,0,0))
        raster.putpixel((x,1),(255,0,0))
        raster.save(tmp_path/(name+".png"))
    bar=dict(field_roi=[0,0,3,3],colorbar_roi=[5,0,6,3],top_value=10,bottom_value=0)
    spec=dict(quantity="u",unit="m/s",case="one",orientation="x right",section="center",
              paper=bar,simulation=bar,simulation_image="b.png",aligned=True,
              simulation_sha256=hashlib.sha256((tmp_path/"b.png").read_bytes()).hexdigest())
    def run():
        return analyze_figure(tmp_path,"field_pair","a.png",spec)
    result=run()
    assert result["paper"]["maximum_centroid_roi_px"]==[0,1]
    assert result["simulation"]["maximum_centroid_roi_px"]==[1,1]
    assert result["mean_absolute_difference"]==pytest.approx(20/9)
    assert result["scientific_status"]=="NOT_RUN"
    spec["aligned"]=False
    assert run()["status"]=="BLOCKED"
    spec.update(aligned=True,simulation_sha256="0"*64)
    assert run()["status"]=="BLOCKED"


def test_only_render_scoped_pages(article):
    data=analyze_figure(article,"pdf_index","paper.pdf",dict(pages=[2]))
    assert [p["page"] for p in data["pages"]]==[2]
    assert data["pages"][0]["adjacent_caption_pages"]==[]
    assert analyze_figure(article,"pdf_index","paper.pdf",dict(pages=[5]))["status"]=="BLOCKED"
