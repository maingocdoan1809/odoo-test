"""A record on another page of the list is searched for, on a DOM shaped like Odoo's list with its search bar and pager."""
import pytest

from oqa.ui.errors import ExpectFailed, ToolError
from tests.ui.forms.test_form_browser import odoo, page  # noqa: F401  (page is a fixture)

HTML = """<body>
<div class="o_control_panel">
  <div class="o_searchview"><span id="facets"></span><input class="o_searchview_input" role="searchbox"></div>
  <ul class="o_searchview_autocomplete" style="list-style:none"></ul>
  <div class="o_pager"><span class="o_pager_counter"><span class="o_pager_value"></span> / <span class="o_pager_limit"></span></span></div>
</div>
<div class="o_list_view"><table><tbody id="rows"></tbody></table></div>
<div class="o_form_view" hidden>form</div>
<script>
const names = NAMES, size = 2, $ = s => document.querySelector(s);
let term = TERM, archived = false;
function draw() {
  const found = names.filter(n => n.includes(term) && n.startsWith('Old') === archived), shown = found.slice(0, size);
  $('#rows').innerHTML = shown.map(n => `<tr class="o_data_row"><td class="o_list_record_selector"><input type="checkbox"></td><td class="o_data_cell o_field_cell">${n}</td></tr>`).join('');
  document.querySelectorAll('.o_field_cell').forEach(c => c.onclick = () => { document.title = c.innerText; $('.o_form_view').hidden = false; });
  $('.o_pager_value').innerText = `1-${shown.length}`; $('.o_pager_limit').innerText = found.length;
  $('#facets').innerHTML = term && `<div class="o_searchview_facet"><div class="o_searchview_facet_label"><small>Name</small></div><small>${term}</small><button class="o_facet_remove">x</button></div>`;
  if (term) $('.o_facet_remove').onclick = () => { term = ''; draw(); };
}
$('input').oninput = e => {
  $('ul').innerHTML = e.target.value && `<li>Search Name for: ${e.target.value}</li>`;
  if (e.target.value) $('li').onclick = () => { term = e.target.value; e.target.value = ''; $('ul').innerHTML = ''; draw(); };
};
draw();
</script></body>"""


@pytest.fixture()
def show(page, tmp_path):  # noqa: F811
    def make(names=("Alpha", "Beta", "Gamma"), term=""):
        page.set_content(HTML.replace("NAMES", repr(list(names))).replace("TERM", repr(term)))
        o = odoo(page, tmp_path, {})
        o.list._label = lambda field: "Name"
        return o
    return make


def names(o):
    return [r.inner_text().strip() for r in o.page.locator(".o_data_row").all()]


def test_a_record_on_another_page_is_opened(show):
    o = show()
    o.list.open_row("Gamma")
    assert o.page.title() == "Gamma"


def test_a_record_on_another_page_is_ticked(show):
    o = show()
    o.list.select_row("Gamma")
    assert names(o) == ["Gamma"] and o.page.locator(".o_data_row input").is_checked()


def test_a_record_on_this_page_needs_no_search(show):
    o = show()
    o.list.select_row("Beta")
    assert names(o) == ["Alpha", "Beta"]


def test_a_check_finds_a_record_on_another_page_and_leaves_the_list_as_it_was(show):
    o = show()
    o.expect_rows(contains=["Alpha", "Gamma"])
    assert names(o) == ["Alpha", "Beta"] and not o.page.locator(".o_searchview_facet").count()


def test_a_record_that_should_be_gone_is_found_on_another_page(show):
    with pytest.raises(ExpectFailed, match="should be absent"):
        show().expect_rows(absent=["Gamma"])


@pytest.mark.parametrize("check", [{"contains": ["Omega"]}, {"absent": ["Omega"]}])
def test_a_search_without_result_proves_nothing_and_is_undone(show, monkeypatch, check):
    monkeypatch.setattr("oqa.ui.list_selection.FOUND_S", 0.2)
    o = show()
    with pytest.raises(ToolError, match="more pages"):
        o.expect_rows(**check)
    assert names(o) == ["Alpha", "Beta"]


def test_a_list_that_is_already_searched_keeps_its_search(show):
    o = show(("Item 1", "Item 2", "Item 3"), "Item")
    with pytest.raises(ToolError, match="0 rows contain 'Item 3'"):
        o.list.open_row("Item 3")
    assert names(o) == ["Item 1", "Item 2"]


def test_a_record_check_searches_from_a_clean_list(show):
    o = show(("Alpha", "Beta", "Gamma"), "Alpha")                      # an old search would hide it
    assert o.expect_record("Gamma") == "present"
    assert names(o) == ["Gamma"]
    assert o.expect_record("Gamma") == "present"                       # the same check again adds no second search
    assert o.expect_record("Omega", exists=False) == "absent"


def test_a_record_check_that_fails_says_what_the_list_shows(show):
    o = show()
    with pytest.raises(ExpectFailed) as missing:
        o.expect_record("Omega")
    assert (missing.value.expected, missing.value.actual) == ("present", "absent")
    with pytest.raises(ExpectFailed) as left:
        o.expect_record("Gamma", exists=False)
    assert (left.value.expected, left.value.actual) == ("absent", "present")


@pytest.fixture()
def filtered(show, monkeypatch):
    """A list whose screen offers the ready filters `ready`. Returns it with the log of the conditions put on it."""
    def make(*ready):
        o, log = show(("Alpha", "Old one")), []

        def put(entry):
            log.append(entry)
            o.page.evaluate("archived = true; draw()")

        monkeypatch.setattr(o.list, "search_menu_items", lambda kind: [{"label": label} for label in ready])
        monkeypatch.setattr(o.list, "filter", lambda label, *, enabled: put(("filter", label, enabled)))
        monkeypatch.setattr(o.list, "filter_domain", lambda domain: put(("domain", domain)))
        monkeypatch.setattr(o.control, "debug", lambda enabled=True: log.append(("debug", enabled)))
        return o, log
    return make


ARCHIVED = [["active", "=", False]]


def test_the_filter_the_testcase_names_comes_before_the_domain(filtered):
    o, log = filtered("Archived")
    assert o.expect_record("Old one", filter="Archived", domain=ARCHIVED) == "present"
    assert log == [("filter", "Archived", True)]


def test_a_screen_without_that_filter_uses_the_domain_and_leaves_developer_mode(filtered):
    o, log = filtered("My records")
    assert o.expect_record("Old one", filter="Archived", domain=ARCHIVED) == "present"
    assert log == [("debug", True), ("domain", ARCHIVED), ("debug", False)]


def test_a_failed_check_on_a_domain_leaves_developer_mode_too(filtered):
    o, log = filtered()
    with pytest.raises(ExpectFailed):
        o.expect_record("Old one", exists=False, domain=ARCHIVED)
    assert log[-1] == ("debug", False)


def test_a_missing_filter_without_a_domain_is_no_verdict(filtered):
    with pytest.raises(ToolError, match="no ready filter 'Archived'"):
        filtered("My records")[0].expect_record("Old one", filter="Archived")


def test_a_filter_that_was_slow_the_first_time_is_set_again(filtered, monkeypatch):
    o, log = filtered("Archived")
    put, tries = o.list.filter, []

    def slow(label, *, enabled):
        tries.append(label)
        if len(tries) == 1:
            raise ToolError("Odoo search results did not stabilize after changing the filter.")
        put(label, enabled=enabled)

    monkeypatch.setattr(o.list, "filter", slow)
    assert o.expect_record("Old one", filter="Archived") == "present"
    assert len(tries) == 2


def test_a_list_that_is_still_loading_is_no_failure(show, monkeypatch):
    monkeypatch.setattr("oqa.ui.expect.LOAD_S", 0.2)
    monkeypatch.setattr("oqa.ui.expect.QUIET", "() => false")
    with pytest.raises(ToolError, match="still loading"):
        show().expect_record("Omega")
