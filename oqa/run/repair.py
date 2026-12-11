"""Review an execution attempt and give the agent a bounded opportunity to repair it."""
import ast
import json
import re
from pathlib import Path

from .. import OqaError
from ..agents import host
from .case import _compatible_browser_repair, _generates_file, _hidden_button_failure, _missing_file, units
from .inspection import text_for_agent
from . import script_units, verdict_evidence

FINAL = {"PASS", "FAIL", "BLOCKED"}
REPLY_ATTEMPTS = 2


PROBE_ATTEMPTS = 3
PROBE_MENU = ('The browser is open. Reply with PROBE followed by one JSON object or an ordered array of up to six objects. '
                   'Actions and arguments: sitemap(text); screen(xmlid); inspect; tabs; tab(label or name, optional notebook); breadcrumbs; smart_buttons; action_items; '
                   'filter(label); search(field,value); open_row(text); '
                   'group(label); group_by(field); group_paths; where(field,operator,value); sort(field,direction); facets; columns; selection_count; clear; '
                   'search_menu(kind); search_options(kind,parent); search_favorites; '
                   'switch(view); page(direction); page_range; read_field(field); field_state(field); options(field); '
                   'color_options(field); image_info(field); favorite_state(text,field); '
                   'properties(field); property_value(field,label); '
                   'control(label,scope,role); control_state(label,scope,role); toggle(label,scope,role); '
                   'input_labels(scope); label_value(label,scope); label_options(label,scope); '
                   'label_fill(label,value,scope); label_choose(label,option,scope); open_search_more(field); '
                   'dialog_records; dialog_search(label,value); dialog_choose_record(text); companies; '
                   'calendar_period; calendar_events; graph_points; import_columns; import_feedback; export_columns; '
                   'graph_settings; graph_legend; pivot_headers; report_measures; '
                   'calendar_filters; calendar_more(date); calendar_year_day(date); '
                   'calendar_goto(date,scale); calendar_details(text,date); '
                   'date_range(field); status_steps(field); bulk_preview; '
                   'chatter_messages; chatter_search(text); chatter_close_search; chatter_attachments; chatter_following; '
                   'picker_page(direction); picker_page_range; hierarchy_nodes; pending_activities; '
                   'embedded_page(field,direction); embedded_page_range(field); '
                   'page_to(first, optional last, scope=main|picker|form|embedded, field for embedded); '
                   'panel_options; panel_select(section,label); kanban_quick_fields(group); kanban_groups; kanban_load_more(group); '
                   'kanban_progress(group); kanban_selected(text); kanban_actions(text); kanban_color_options(text); '
                   'fill(field,value); choose(field,label); press(field,key). '
                   'Scopes: active, dialog, dialog_header, dialog_body, dialog_footer, form, toolbar. Roles: button, link, tab, menuitem. '
                   'Probe press supports Escape and arrow keys. Replay the required actions in the corrected script.\n'
                   'Example: PROBE [{"action":"page_range"},{"action":"page","direction":"next"},{"action":"page_range"}]')


def _evidence(result, approved):
    steps = result.get("steps", [])
    verdict = result["verdict"]
    passed = {s["n"] for s in steps if s.get("status") == "PASS" and s.get("checks")}
    if verdict == "PASS" and passed and set(approved).issubset(passed) and all(
            s.get("status") == "PASS" and s.get("checks") for s in steps):
        return "RUN", f"UI checks executed in steps {', '.join(map(str, sorted(passed)))}."
    if verdict == "FAIL":
        failed = next((s for s in steps if s.get("status") == "FAIL" and s.get("error")
                       and (not approved or s["n"] in approved)), None)
        if failed:
            where = f" (the check ran on {failed['at']}; FAIL only if that is the record the testcase means)" if failed.get("at") else ""
            return "FAILED_STEP", f"Step {failed['n']}: {failed['error']}{where}"
    if verdict == "BLOCKED" and (result.get("error") or (result.get("inspection") or {}).get("page")):
        return "BLOCKER", result.get("error") or "See the current browser snapshot."
    return None, ""


def _verdict(answer):
    fenced = False
    for line in answer.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            match = re.fullmatch(r"VERDICT (PASS|FAIL|BLOCKED)(?: \[([^\]]+)\])?:\s*(\S.*)", line.strip())
            if match:
                return match.groups()
    return None


def _probe_command(answer):
    fenced = False
    lines = answer.splitlines()
    for index, line in enumerate(lines):
        line = line.strip()
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("PROBE "):
            try:
                payload = "\n".join([line[6:], *lines[index + 1:]]).lstrip()
                command, end = json.JSONDecoder().raw_decode(payload)
            except ValueError:
                return {}
            return command if isinstance(command, (dict, list)) and not payload[end:].split("\n", 1)[0].strip() else {}
    return None


def _same_script(left, right):
    try:
        return ast.dump(ast.parse(left)) == ast.dump(ast.parse(right))
    except SyntaxError:
        return left.strip() == right.strip()


def _repair_problem(code, candidate, step, result):
    if _hidden_button_failure(result) and script_units.repeats_hidden_control(candidate, step, result):
        return "browser_probe", (
            "The step still uses the control the live page reports hidden. Use a different control that the live page shows "
            "(o.observe() lists them) and never repeat the hidden button."
        )
    missing = _missing_file(result)
    if missing and not _generates_file(candidate, missing):
        name = Path(missing).name
        return "file_fixture", (
            f"MANDATORY FIXTURE GENERATION: Generate {name!r} before step 1 with data.file({name!r}, text=...) "
            "or rows=[...] for XLSX. Upload the returned path and preserve the approved checks."
        )
    if _repeats_choice(code, candidate, result):
        return "strategy", "The choice lookup only changed letter case. Inspect options or change how the field is populated."
    if _same_script(code, candidate):
        return "script", "This script repeats the same actions. Change the failed operation or its preparation."
    return "", ""


def failure_key(step, result):
    """Keep separate repair budgets for different failures within a single step."""
    error = (result.get("error") or "").split(" (script line", 1)[0]
    for key in sorted(result.get("run_keys") or (), key=len, reverse=True):
        if key:
            error = error.replace(key, "<run value>")
    error = re.sub(r"\b(?:202\d{5}-\d{6}-[0-9a-f]+|[A-Z]{2,8}\d{5,})\b", "<run value>", error)
    command = next((c for c in reversed(result.get("commands", [])) if c.get("status") != "ok"), {})
    if "selectmenu" in error.casefold() or "no choice matches" in error.casefold():
        error = re.split(r"\b(?:for|matches)\b", error, maxsplit=1)[0]
    return step, result["verdict"], command.get("name"), error.casefold().split("\n", 1)[0]


class _NormalizeChoice(ast.NodeTransformer):
    def visit_Constant(self, node):
        if isinstance(node.value, str):
            return ast.copy_location(ast.Constant(node.value.casefold()), node)
        return node


def _repeats_choice(code, candidate, result):
    error = result.get("error", "").casefold()
    if "selectmenu" not in error and "no choice matches" not in error:
        return False
    try:
        return ast.dump(_NormalizeChoice().visit(ast.parse(code))) == ast.dump(
            _NormalizeChoice().visit(ast.parse(candidate)))
    except SyntaxError:
        return False


def _same_operations_before_failure(previous, candidate, step):
    def operations(source):
        observed = []
        for n, statements in units(source):
            if n is not None and n > step:
                break
            for stmt in statements:
                for node in ast.walk(stmt):
                    if isinstance(node, ast.Call):
                        name = ast.unparse(node.func)
                        if name.startswith(("o.", "data.")) and not name.startswith("o.expect_") and name not in {
                            "o.step", "o.observe",
                        }:
                            observed.append(ast.dump(node))
        return observed

    try:
        return operations(previous) == operations(candidate)
    except (SyntaxError, OqaError):
        return False


def _fail_audit(context, code, result, step):
    calls = [call for call in result.get("commands", []) if call.get("step") is None or call["step"] <= step]
    history = "\n".join(f"- {c['name']} [{c['status']}] {c.get('at', '')}" for c in calls[-35:])
    return ("\nAudit the proposed FAIL before it can become final. Compare the actual fixture, action order and screen "
            "with the approved testcase. Look for inherited defaults, an incorrect record or view, and checks made "
            "before or after the required UI state. If any prerequisite, action or check is wrong or unproven, "
            "return a corrected script that establishes it on screen, or PROBE if the browser can answer it. "
            "Only confirm FAIL with the usual verdict and CHECK citation plus three lines: "
            "AUDIT SETUP: <required conditions and observed values, or why no setup condition applies>; "
            "AUDIT ACTION: <record, control and order actually observed>; "
            "AUDIT CHECK: <why that check contradicts the approved behavior>.\n"
            f"Approved preparation and steps:\n{context}\n"
            f"Commands observed before and in the failed step:\n{history}\n"
            f"Executed script:\n```python\n{code}\n```")


def _audit_lines(answer):
    lines, fenced = {}, False
    for line in answer.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (match := re.fullmatch(r"AUDIT (SETUP|ACTION|CHECK):[ \t]*(\S.*)", line)):
            lines[match[1]] = line
    return list(lines.values()) if len(lines) == 3 else []


def _repair_reason(answer):
    prose = answer.split("```", 1)[0]
    match = re.search(r"(?m)^REPAIR:[ \t]*(\S.*)", prose)
    return match[1] if match else ""


def review(result, code, step, prompt, ask, event, *, can_repair, approved=(), probe=None, expectations=None,
           repeated=False, audit_context=None, retry_history=None, failed_command=None, expected_fields=None,
           non_default_before=None, exec_code=None):
    """Return a corrected script or finish the candidate with the agent's judgement."""
    candidate_verdict = result["verdict"]
    stateful = getattr(ask, "stateful", False)
    if candidate_verdict == "BLOCKED" and result.get("dependency"):
        result.update(verified_evidence="BLOCKER", verdict_source="dependency_check")
        event("browser_verified", {"step": result.get("blocked_step", step), "verdict": "BLOCKED",
                                   "observed": result.get("error"), "source": "dependency_check"})
        return None, ""
    evidence_id, detail = _evidence(result, approved)
    inspection = result.get("inspection") or {}
    role = "verify" if candidate_verdict == "PASS" or not can_repair else "fix"
    expectations = expectations or {}
    message_failure = verdict_evidence.quoted_message_failure(result, expectations)
    if message_failure and audit_context is None:
        number, reason = message_failure
        result["agent_judgement"] = f"VERDICT FAIL: {reason}"
        result["verified_evidence"] = "FAILED_STEP"
        result["verdict_source"] = "ui_message_check"
        result["verified_expectations"] = {number: {"checks": [f"S{number}.FAIL"], "reason": reason}}
        event("browser_verified", {"verdict": "FAIL", "step": number, "observed": reason, "source": "ui_message_check"})
        return None, ""
    if candidate_verdict == "FAIL" and not result.get("probe_navigation") and (proof := result.get("product_proof")):
        number, reason = (int(proof["step"]) if str(proof.get("step", "")).isdigit() else step), proof["reason"]
        result.update(agent_judgement=f"VERDICT FAIL: {reason}", verified_evidence="FAILED_STEP", verdict_source="view_proof",
                      verified_expectations={number: {"checks": [f"S{number}.FAIL"], "reason": reason}})
        event("browser_verified", {"verdict": "FAIL", "step": number, "observed": reason, "source": "view_proof"})
        return None, ""
    checks = verdict_evidence.catalog(result, expectations)
    coverage = verdict_evidence.instructions(expectations, checks)
    if coverage:
        prompt += "\n" + coverage
    required = set()
    feedback = ""
    probes = rejected = 0
    observed_target = False
    auditing = False
    recovery_requested = False
    if evidence_id:
        prompt += f"\nEvidence available for this execution: [{evidence_id}] {detail}"
        if evidence_id == "FAILED_STEP":
            prompt += ("\nA verified contradiction of an approved expectation is FAIL. Later steps are unnecessary for "
                       "that verdict. If the script checked the wrong record, screen or criterion, repair it instead.")
    else:
        prompt += ("\nThis attempt has no evidence for a final verdict. Diagnose the problem using the available "
                   "evidence, then provide a corrected script without changing the approved checks.")
    if repeated:
        prompt += ("\nThe same failure has recurred. Change the way you reach or operate the target, "
                   "using a probe of the target when available. Do not resubmit the same failed lookup.")
    if failed_command and can_repair:
        prompt += (f"\nFailed command: {failed_command['name']} at script line {failed_command['line']}. "
                   "Before a corrected script, write REPAIR: <the observed cause and the specific change that addresses it>. "
                   "Change the setup, action, or check that led to the failure. Changes after that command do not justify a rerun.")
    if probe and can_repair and candidate_verdict != "PASS":
        prompt += ("\nThe browser is open: reply with PROBE (actions listed at the start of this session)." if stateful
                   else "\n" + PROBE_MENU)

    sent = None                       # a kept conversation gets the request once, then only the new feedback
    while rejected < REPLY_ATTEMPTS:
        message = prompt + feedback if not stateful else prompt if sent is None else feedback[sent:]
        sent = len(feedback)
        answer = ask("verify" if auditing else role, message, **({"image": inspection["image"]} if inspection.get("image") else {}))
        from .code_mode import parse_exec
        snippet = parse_exec(answer)
        if snippet and exec_code and can_repair and candidate_verdict != "PASS" and probes < PROBE_ATTEMPTS:
            probes += 1
            ran = exec_code(snippet)
            result["probe_navigation"] = True
            result["probe_edit"] = True
            event("code_exec", {"step": step, "ok": ran.get("ok"), "error": ran.get("error")})
            feedback += (f"\nLive EXEC {probes}/{PROBE_ATTEMPTS}: " + json.dumps(ran, ensure_ascii=False, default=str)[:5000]
                         + ("\nNow provide the corrected full script." if probes == PROBE_ATTEMPTS else ""))
            continue

        command = _probe_command(answer)
        if command is not None and probe and can_repair and candidate_verdict != "PASS" and probes < PROBE_ATTEMPTS:
            probes += 1
            explored = probe(command, probes)
            observed_target |= any(item.get("action") != "inspect" and not item.get("error")
                                   for item in explored.get("actions", []))
            inspection = explored.get("inspection") or inspection
            if explored.get("changed"):
                result["probe_navigation"] = True
            if explored.get("edited"):
                result["probe_edit"] = True
            requests = command if isinstance(command, list) else [command]
            requests = [item for item in requests if isinstance(item, dict)]
            names = [str(item.get("action", ""))[:30] for item in requests[:6]]
            first = requests[0] if requests else {}
            target = first.get("label") or first.get("field") or first.get("view") or first.get("text")
            event("browser_probe", {"step": step, "action": ", ".join(names),
                                    "target": str(target)[:120] if target else "",
                                    "error": explored.get("error"), "image": inspection.get("image")})
            feedback += (f"\nBrowser exploration {probes}/{PROBE_ATTEMPTS}: " +
                         (explored.get("error") or "Action completed.") + "\nOperation outputs: " +
                         json.dumps(explored.get("actions") or [], ensure_ascii=False, default=str)[:7000] +
                         "\nUpdated browser snapshot:\n" +
                         text_for_agent(inspection, "No updated browser snapshot") +
                         ("\nNow provide the corrected script." if probes == PROBE_ATTEMPTS else ""))
            continue

        verdict = _verdict(answer)
        if verdict:
            status, cited, reason = verdict
            claims, coverage_problem = verdict_evidence.validate(answer, status, expectations, checks,
                                                                 expected_fields=expected_fields,
                                                                 non_default_before=non_default_before)
            if (status == "BLOCKED" and audit_context is not None and can_repair
                    and not (result.get("dependency") or result.get("env_dependency"))):
                coverage_problem = ("No required dependency has been verified. Find a different way to execute the "
                                    "approved step. Use a focused PROBE if available, then submit the full repaired script.")
            if (not coverage_problem and status == candidate_verdict and evidence_id
                    and not (result.get("probe_navigation") or result.get("probe_edit"))
                    and (cited is None or cited == evidence_id)):
                if status == "FAIL" and audit_context is not None and not auditing:
                    auditing = True
                    event("fail_audit_requested", {"step": step})
                    feedback += _fail_audit(audit_context, code, result, step)
                    continue
                audit = _audit_lines(answer) if auditing else []
                if auditing and not audit:
                    problem = ("verdict", "Complete all three AUDIT lines with observed evidence, or return a repair.")
                else:
                    result["agent_judgement"] = f"VERDICT {status}: {reason}"
                    result["verified_evidence"] = evidence_id
                    if claims:
                        result["verified_expectations"] = claims
                    if auditing:
                        result["fail_audit"] = audit
                    event("browser_verified", {"verdict": status, "observed": f"[{evidence_id}] {detail}"})
                    return None, ""
            elif status == "BLOCKED" and evidence_id == "FAILED_STEP":
                problem = ("verdict", "This run reached a failed check. If it contradicts the approved expectation, "
                           "return VERDICT FAIL [FAILED_STEP] and cite the failed check. Repair a misapplied check.")
            else:
                problem = ("verdict", coverage_problem or "Use only evidence supplied for this attempt. Tool or setup errors require a repaired script; "
                           "exploratory navigation must be replayed before it can support a final verdict.")
        elif can_repair:
            try:
                fixed = script_units.splice_step(code, answer) or host.extract_code(answer)
            except host.HostError:
                fixed = ""
            if not fixed:
                problem = "script", "Provide the full corrected Python script with def test(o, data)."
            else:
                problem = _repair_problem(code, fixed, step, result)
                replayed = retry_history.unchanged_failure(fixed) if not problem[0] and retry_history else None
                if replayed:
                    number, operation = replayed
                    unit = "Preparation" if number is None else f"Step {number}"
                    problem = ("strategy", f"{unit} still repeats an already failed sequence through {operation}. "
                               "Change what executes before or at that operation.")
                if not problem[0] and retry_history and retry_history.previously_failed(fixed):
                    problem = ("strategy", "This version of the script already failed. Provide a different repair based on the observed error.")
                reason = _repair_reason(answer)
                if not problem[0] and failed_command and not reason:
                    problem = ("strategy", "Add REPAIR: followed by the observed cause and the specific change before the Python block.")
                failed_operation = failure_key(step, result)[2]
                if (not problem[0] and not failed_command and repeated and not observed_target and candidate_verdict == "ERROR"
                        and (failed_operation or "").startswith("o.")
                        and _same_operations_before_failure(code, fixed, step)):
                    problem = ("strategy", "The UI operations up to the failed step are unchanged. "
                               "Inspect the target with a focused probe or change how the script operates it.")
                if not problem[0]:
                    if reason:
                        event("repair_ready", {"step": step, "reason": reason[:1000]})
                    for name in required:
                        event(name + "_accepted", {"step": step})
                    return fixed, ""
        else:
            problem = "verdict", "Confirm the outcome against the evidence listed in the prompt."

        rejected += 1
        kind, reason = problem
        if kind in {"browser_probe", "file_fixture"}:
            required.add(kind)
            event(kind + "_required", {"step": step})
        event("verdict_rejected" if verdict else "repair_rejected",
              {"step": step, "verdict": candidate_verdict, "reason": reason})
        feedback += "\nPrevious response rejected: " + reason
        if rejected == REPLY_ATTEMPTS and audit_context is not None and can_repair and not recovery_requested:
            rejected -= 1
            recovery_requested = True
            event("alternate_strategy_requested", {"step": step, "reason": reason})
            feedback += ("\nReplan the failed step from the approved goal and the observed screen. "
                         "Use a different sequence of supported UI operations, going back to preparation if needed. "
                         "Explain briefly what made the previous approach fail, then provide a full corrected script. "
                         "A live PROBE can locate the alternative before you write it.")
    for name in required:
        event(name + "_rejected", {"step": step})
    outcome = ("AI did not validate the execution evidence" if candidate_verdict in FINAL
               else "AI could not produce a usable repair for the tooling error")
    return None, f"{outcome}. {reason.rstrip('.')}"
