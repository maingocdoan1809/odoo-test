"""Workbook relationships, notes, and anchored drawings used by the BD reader."""
from hashlib import sha256
from pathlib import Path, PurePosixPath
from posixpath import join, normpath
import xml.etree.ElementTree as ET

NS = {
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
IMAGE_SUFFIXES = {".png", ".jpeg", ".jpg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".svg", ".emf", ".wmf"}


def relationships(book, part):
    p = PurePosixPath(part)
    rels = str(p.parent / "_rels" / (p.name + ".rels"))
    if rels not in book.namelist():
        return {}
    return {r.get("Id"): (r.get("Type", "").rsplit("/", 1)[-1],
                          normpath(join(str(p.parent), r.get("Target", ""))).lstrip("/"))
            for r in ET.fromstring(book.read(rels)) if r.get("TargetMode") != "External"}


def column_name(number):
    name = ""
    while number:
        number, digit = divmod(number - 1, 26)
        name = chr(65 + digit) + name
    return name


def _anchor(marker):
    if marker is None:
        return "sheet"
    col = int(marker.findtext("xdr:col", "0", NS))
    row = int(marker.findtext("xdr:row", "0", NS))
    return f"{column_name(col + 1)}{row + 1}"


def _properties(node):
    props = node.find(".//xdr:cNvPr", NS)
    return dict(props.attrib) if props is not None else {}


def _drawing_objects(book, part, assets):
    parts = relationships(book, part)
    members = set(book.namelist())
    root = ET.fromstring(book.read(part))
    labels = {node.get("id"): node.get("name", "") for node in root.findall(".//xdr:cNvPr", NS)}
    for anchor in root:
        start = _anchor(anchor.find("xdr:from", NS))
        end = _anchor(anchor.find("xdr:to", NS))
        area = f"{start}:{end}" if end != "sheet" and end != start else start
        for node in anchor.iter():
            kind = node.tag.rsplit("}", 1)[-1]
            if kind not in {"pic", "sp", "cxnSp", "graphicFrame"}:
                continue
            props = _properties(node)
            visual = {"area": area, "kind": kind, "name": props.get("name", "")}
            if props.get("descr"):
                visual["description"] = props["descr"]
            if kind == "sp":
                visual["label"] = " ".join(t.text for t in node.findall(".//a:t", NS) if t.text)
            elif kind == "cxnSp":
                for field, tag in (("from", "stCxn"), ("to", "endCxn")):
                    link = node.find(f".//a:{tag}", NS)
                    if link is not None:
                        visual[field] = labels.get(link.get("id"), "") or link.get("id")
            elif kind == "pic":
                blip = node.find(".//a:blip", NS)
                _, media = parts.get(blip.get(REL + "embed") if blip is not None else None, ("", ""))
                suffix = PurePosixPath(media).suffix.lower()
                if assets is not None and media in members and suffix in IMAGE_SUFFIXES:
                    data = book.read(media)
                    target = Path(assets) / (sha256(data).hexdigest()[:24] + suffix)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.is_file():
                        target.write_bytes(data)
                    visual["file"] = str(target.resolve())
            else:
                chart = node.find(".//c:chart", NS)
                _, target = parts.get(chart.get(REL + "id") if chart is not None else None, ("", ""))
                if target in members:
                    document = ET.fromstring(book.read(target))
                    visual["label"] = " ".join(t.text for t in document.findall(".//c:title//a:t", NS) if t.text)
                    visual["series"] = [f.text for f in document.findall(".//c:ser//c:f", NS) if f.text]
            yield visual


def sheet_extras(book, part, assets):
    notes, visuals = {}, []
    members = set(book.namelist())
    for kind, target in relationships(book, part).values():
        if target not in members:
            continue
        if kind == "drawing":
            visuals.extend(_drawing_objects(book, target, assets))
        elif kind == "comments":
            for comment in ET.fromstring(book.read(target)).findall(".//{*}comment"):
                notes[comment.get("ref")] = "".join(t.text or "" for t in comment.findall(".//{*}t"))
    return notes, visuals
