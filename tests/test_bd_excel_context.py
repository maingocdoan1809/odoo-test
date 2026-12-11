import base64
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.table import Table

from oqa import OqaError, analyze, paths, store, workspace
from oqa.bd import compact, manifest, slice as bd_slice, source

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aMZsAAAAASUVORK5CYII=")
DRAW_NS = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DIRECTORY = "Graphics"
MODEL = "helpdesk.ticket"


def make_workbook(path, image=PNG):
    book = Workbook()
    overview = book.active
    overview.title = "Overview"
    overview.merge_cells("A1:D1")
    overview["A1"] = "Ticket SLA and escalation workflow"
    overview["A1"].font = Font(bold=True)
    overview["A2"] = "SLA for standard and urgent tickets"
    sheet = book.create_sheet("Check Spec")
    sheet.append(["Ticket type", "Expected SLA", "Condition", "Rule code"])
    sheet.append(["Standard ticket", None, "Phase 2", "check SLA-1"])
    sheet["B2"] = CellRichText(TextBlock(InlineFont(strike=True), "Old default is 24 hours"), "Default is ",
                               TextBlock(InlineFont(color="FF0000FF", b=True), "48 hours"))
    sheet["C2"].fill = PatternFill("solid", fgColor="FFFFFF00")
    sheet["B2"].comment = Comment("Urgent cases still use the exception in Ticket Logic.", "BD editor")
    sheet.append(["Obsolete rule", "Always send obsolete mail", "Phase 1", "SLA-2"])
    sheet["A3"].font = sheet["B3"].font = sheet["C3"].font = sheet["D3"].font = Font(strike=True)
    sheet.add_table(Table(displayName="TicketValidation", ref="A1:D3"))
    legend = book.create_sheet("Revision Legend")
    legend["A1"] = "Blue text marks changes effective from Phase 2"
    logic = book.create_sheet("Ticket Logic")
    logic["A1"] = "SLA exception"
    logic["A2"] = "Urgent tickets remain at 24 hours"
    logic["A3"] = "Approval routing"
    hidden = book.create_sheet("Hidden")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "Obsolete hidden schedule"
    visual = book.create_sheet(DIRECTORY)
    visual.append(["Priority", "Hours"])
    visual.append(["Urgent", 24])
    visual.append(["Standard", 48])
    chart = BarChart()
    chart.title = "SLA by priority"
    chart.add_data(Reference(visual, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    visual.add_chart(chart, "H2")
    book.save(path)
    _add_drawing_parts(path, image)


def _add_drawing_parts(path, image):
    """Add native flowchart shapes and a shared-string edit to the generated workbook."""
    drawing_key = "xl/drawings/drawing1.xml"
    rel_key = "xl/drawings/_rels/drawing1.xml.rels"
    with ZipFile(path) as original:
        members = {name: original.read(name) for name in original.namelist()}
    parts = '''
      <oneCellAnchor><from><col>0</col><colOff>0</colOff><row>4</row><rowOff>0</rowOff></from>
        <ext cx="1000" cy="1000"/>
        <pic><nvPicPr><cNvPr id="2" name="Escalation screenshot" descr="Escalation route reference"/><cNvPicPr/></nvPicPr>
        <blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/></a:stretch></blipFill><spPr/></pic><clientData/>
      </oneCellAnchor>
      <twoCellAnchor><from><col>0</col><colOff>0</colOff><row>9</row><rowOff>0</rowOff></from>
        <to><col>7</col><colOff>0</colOff><row>15</row><rowOff>0</rowOff></to>
        <sp><nvSpPr><cNvPr id="3" name="Decision"/><cNvSpPr/></nvSpPr><spPr/><txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Is the ticket urgent?</a:t></a:r></a:p></txBody></sp>
        <sp><nvSpPr><cNvPr id="4" name="Escalate"/><cNvSpPr/></nvSpPr><spPr/><txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Route to on-call queue</a:t></a:r></a:p></txBody></sp>
        <cxnSp><nvCxnSpPr><cNvPr id="5" name="Urgent path"/><cNvCxnSpPr><a:stCxn id="3" idx="0"/><a:endCxn id="4" idx="0"/></cNvCxnSpPr></nvCxnSpPr><spPr/></cxnSp>
        <clientData/>
      </twoCellAnchor>'''
    parts = parts.encode()
    # Drawing anchors have exactly one object each. The fixture uses a group
    # for the connected shapes so that Excel can open the original workbook.
    start, shapes = parts.split(b"        <sp>", 1)
    parts = start + (b'<grpSp><nvGrpSpPr><cNvPr id="6" name="Flowchart"/><cNvGrpSpPr/></nvGrpSpPr><grpSpPr/><sp>'
                     + shapes.replace(b"<clientData/>\n      </twoCellAnchor>", b"</grpSp><clientData/>\n      </twoCellAnchor>"))
    xml = members[drawing_key]
    for prefix, ns in (("a", "http://schemas.openxmlformats.org/drawingml/2006/main"), ("r", REL_NS)):
        if f"xmlns:{prefix}=".encode() not in xml.split(b">", 1)[0]:
            xml = xml.replace(b"<wsDr ", f'<wsDr xmlns:{prefix}="{ns}" '.encode(), 1)
    members[drawing_key] = xml.replace(b"</wsDr>", parts + b"</wsDr>")
    members[rel_key] = members[rel_key].replace(b"</Relationships>",
        f'<Relationship Id="rId2" Type="{REL_NS}/image" Target="../media/image1.png"/></Relationships>'.encode())
    members["xl/media/image1.png"] = image
    members["[Content_Types].xml"] = members["[Content_Types].xml"].replace(b"</Types>",
        b'<Default Extension="png" ContentType="image/png"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
    members["xl/_rels/workbook.xml.rels"] = members["xl/_rels/workbook.xml.rels"].replace(b"</Relationships>",
        f'<Relationship Id="bdStrings" Type="{REL_NS}/sharedStrings" Target="sharedStrings.xml"/></Relationships>'.encode())
    members["xl/sharedStrings.xml"] = (f'<sst xmlns="{MAIN_NS}"><si><r><rPr><strike val="1"/></rPr><t>Retired trigger</t></r>'
                                          '<r><rPr><strike val="0"/></rPr><t>Approval routing</t></r></si></sst>').encode()
    sheet = "xl/worksheets/sheet4.xml"
    members[sheet] = members[sheet].replace(b'<c r="A3" t="inlineStr"><is><t>Approval routing</t></is></c>',
                                            b'<c r="A3" t="s"><v>0</v></c>')
    with ZipFile(path, "w", ZIP_DEFLATED) as output:
        for name, content in members.items():
            output.writestr(name, content)


def test_excel_bd_keeps_layout_and_visuals_and_rejects_deleted_quotes(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path / "home"))
    file = tmp_path / "D0010.xlsx"
    make_workbook(file)
    workspace.save("demo", {"bd_roots": [str(file)]})
    result = compact.sync("demo", model_map={"D0010": MODEL})
    assert result["updated"] == [MODEL]

    md = (manifest.knowledge_dir("demo") / "bd" / "screens" / f"{MODEL}.md").read_text(encoding="utf-8")
    context = bd_slice.slice_for_case("demo", [MODEL], "check standard and urgent ticket SLA Phase 2")
    for value in ["Default is 48 hours", "Urgent tickets remain at 24 hours", "Blue text marks changes effective from Phase 2",
                  "Merged cells: A1:D1", "TicketValidation: A1:D3", "B2 Default is 48 hours", "color=rgb=FF0000FF",
                  "fill=rgb=FFFFFF00", "Urgent cases still use the exception", "Approval routing",
                  "picture A5", "Decision → Escalate", "Is the ticket urgent?", "Route to on-call queue", "SLA by priority"]:
        assert value in context
    assert "Default is 48 hours" in md
    assert "source context" in md
    assert "crossed-out text omitted" in context
    for dropped in ["Old default is 24 hours", "Always send obsolete mail", "Retired trigger", "Obsolete hidden schedule"]:
        assert dropped not in context and dropped not in md
    doc, = source.all_cached("demo", [MODEL])
    graphic = next(sheet for sheet in doc["sheets"] if sheet["name"] == DIRECTORY)
    picture, = [v for v in graphic["visuals"] if v["kind"] == "pic"]
    assert Path(picture["file"]).read_bytes() == PNG
    assert compact.sync("demo")["skipped"] == [MODEL]

    sid = store.new_session("demo", None)
    ctx = analyze._ctx(sid)
    prompt, _, _ = analyze.build_prompt(ctx, [{"id": "BD01", "raw": {"title": "Verify urgent ticket SLA"}}])
    assert "Urgent tickets remain at 24 hours" in prompt
    assert "open image at " in prompt
    assert Path(picture["file"]).name in prompt
    refs = [*ctx["refs"], *analyze.read_refs([file])]
    for quote, valid in (("Urgent tickets remain at 24 hours", True), ("Default is 48 hours", True),
                         ("Approval routing", True), ("Always send obsolete mail", False),
                         ("Old default is 24 hours", False), ("Retired trigger", False)):
        item = {"steps": [{"n": 1, "oracle": {"source": "bd", "quote": quote}}]}
        assert (not analyze.check(item, {}, refs, [])) == valid

    store.add_cases(sid, [{"id": "BD01", "title": "Verify urgent ticket SLA"}])
    item = {"id": "BD01", "steps": [{"n": 1, "oracle": {"source": "bd", "quote": "Old default is 24 hours"}}]}
    analyze.import_answer(sid, item)
    with pytest.raises(OqaError, match="BD quote not found"):
        analyze.confirm(sid, analyze.strategy_hash(sid))
    item["steps"][0]["oracle"]["quote"] = "Urgent tickets remain at 24 hours"
    analyze.import_answer(sid, item)
    assert analyze.ready_to_confirm(sid) == []


def test_excel_bd_resyncs_legacy_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path / "home"))
    path = tmp_path / "D0010.xlsx"
    make_workbook(path)
    workspace.save("demo", {"bd_roots": [str(path)]})
    compact.sync("demo", model_map={"D0010": MODEL})
    old = manifest.load_manifest("demo")
    old["screens"][MODEL].pop("source_schema")
    manifest.save_manifest("demo", old)
    source.cache_path("demo", MODEL).unlink()
    md = manifest.knowledge_dir("demo") / "bd" / "screens" / f"{MODEL}.md"
    paths.write_text(md, "Old default is 24 hours")
    assert "Old default is 24 hours" not in bd_slice.slice_for_case("demo", [MODEL], "ticket")
    assert compact.sync("demo")["updated"] == [MODEL]
    assert "Default is 48 hours" in bd_slice.slice_for_case("demo", [MODEL], "ticket")
