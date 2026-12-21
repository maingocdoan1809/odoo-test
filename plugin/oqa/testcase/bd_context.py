"""Connect a testcase to the version of the design the agent used, without changing its expected result."""
from ..errors import OqaError
from . import bd_store
from .validate import squash


def context(ws):
    digests = {}
    pages = list(bd_store.current_pages(ws, digests))
    files = bd_store.status(ws, digests=digests)
    return {"pages": [{k: p[k] for k in ("path", "screen", "model", "menu", "action", "source", "sheet")} for p in pages],
            "pending": [f for f in files if f["state"] != "parsed"]}


def bind(ws, analysis):
    """Check citations against both the reviewed pages and the original Excel cells. Freeze source metadata."""
    pages = list(bd_store.current_pages(ws))
    loaded, errors = {}, []
    for case in analysis.cases:
        label = f"case {case.id}"
        candidates = {p["path"] for p in pages if case.entry_action and p["action"] == case.entry_action}
        cited = {ref.page for ref in case.bd_refs}
        if case.verdict != "skip" and candidates and not cited.intersection(candidates) and not case.bd_note.strip():
            errors.append(f"{label}: cite the relevant BD in bd_refs or explain why none applies in bd_note")
        for ref in case.bd_refs:
            where = f"{label} BD {ref.page} {ref.ref}"
            if ref.step is not None and ref.step not in {s.n for s in case.steps}:
                errors.append(f"{where}: unknown step {ref.step}")
            if ref.conflict.strip() and not ref.resolution.strip() and case.verdict == "ready":
                errors.append(f"{where}: unresolved BD conflict requires needs_info and a question")
            if ref.resolution.strip() and not ref.conflict.strip():
                errors.append(f"{where}: resolution needs a conflict")
            if ref.page not in loaded:
                try:
                    loaded[ref.page] = bd_store.show(ws, ref.page, pages)
                except OqaError as error:
                    errors.append(f"{where}: {error}")
                    loaded[ref.page] = None
            data = loaded[ref.page]
            if not data:
                continue
            source = data["refs"].get(ref.ref)
            if not source or not squash(ref.quote) or squash(ref.quote) not in squash(source):
                errors.append(f"{where}: cite a Ref from the page and quote its original cell exactly")
            page = data["page"]
            if ref.sha256 and ref.sha256 != page["sha256"]:
                errors.append(f"{where}: BD changed since this analysis, check the new page")
            ref.source, ref.sha256, ref.screen = page["source"], page["sha256"], page["screen"]
    if errors:
        raise ValueError("\n".join(errors[:25]))
