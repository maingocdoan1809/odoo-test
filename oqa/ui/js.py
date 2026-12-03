"""JavaScript run in the page. Kept in one place."""

RECORDS = ".o_data_row, .o_kanban_record:not(.o_kanban_ghost)"

# Count in-flight requests (fetch + XHR) so settle() waits on Odoo itself, not on a fixed delay.
PENDING_HOOK = """
(() => {
  if (window.__oqaHooked) return; window.__oqaHooked = true; window.__oqaPending = 0;
  const of = window.fetch;
  window.fetch = function(...a) { window.__oqaPending++; return of.apply(this, a).finally(() => { window.__oqaPending--; }); };
  const os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function(...a) { window.__oqaPending++; this.addEventListener('loadend', () => { window.__oqaPending--; }); return os.apply(this, a); };
})();
"""

QUIET = """() => (window.__oqaPending || 0) === 0
  && !document.querySelector('.o_loading_indicator, .o_blockUI, .o-main-components-container .o_loading')
  && !!document.querySelector('.o_action_manager, .o_web_client, body')"""

# What is on screen now: for diagnoses. Technical names first.
SNAPSHOT = """() => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const txt = e => (e.innerText || e.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 160);
  const out = {url: location.href, title: document.title};
  out.breadcrumb = [...document.querySelectorAll('.o_breadcrumb .breadcrumb-item, .o_breadcrumb .active, .o_last_breadcrumb_item')].filter(vis).map(txt);
  out.view = [...document.querySelectorAll('.o_action_manager .o_view_controller, .o_content > div')].filter(vis).map(e => e.className.split(' ').filter(c => /_view$|o_list|o_form|o_kanban/.test(c)).join(' ')).filter(Boolean).slice(0, 3);
  out.dialogs = [...document.querySelectorAll('.modal .modal-content, .o_dialog .modal-content')].filter(vis).map(txt);
  out.notifications = [...document.querySelectorAll('.o_notification, .o_notification_manager .o_notification_content')].filter(vis).map(txt);
  out.invalid = [...document.querySelectorAll('.o_field_invalid')].map(e => e.getAttribute('name') || txt(e));
  out.fields = [...document.querySelectorAll('.o_form_view .o_field_widget[name], .modal .o_field_widget[name]')].filter(vis).slice(0, 80).map(e => {
    const n = e.getAttribute('name'); const c = e.className;
    const v = e.querySelector('input,textarea,select'); const val = v ? (v.type === 'checkbox' ? v.checked : v.value) : txt(e);
    return n + (c.includes('o_readonly_modifier') ? '[ro]' : '') + (c.includes('o_required_modifier') ? '[req]' : '') + '=' + String(val).slice(0, 60);
  });
  out.buttons = [...document.querySelectorAll('button')].filter(vis).slice(0, 60).map(b => (b.getAttribute('name') ? b.getAttribute('name') + ' ' : '') + '"' + txt(b).slice(0, 40) + '"');
  out.rows = document.querySelectorAll('.o_data_row').length;
  out.pager = (document.querySelector('.o_pager_value, .o_pager_counter') || {}).innerText || '';
  return out;
}"""

HIGHLIGHT = """(els) => { for (const e of els) { e.dataset.oqaOutline = e.style.outline; e.style.outline = '4px solid #e5383b'; e.style.outlineOffset = '2px'; } }"""
UNHIGHLIGHT = """(els) => { for (const e of els) { e.style.outline = e.dataset.oqaOutline || ''; e.style.outlineOffset = ''; } }"""

FORM_VALUES = """() => {
  const out = {};
  for (const e of document.querySelectorAll('.o_form_view .o_field_widget[name]')) {
    const n = e.getAttribute('name'); if (n in out) continue;
    const i = e.querySelector('input:not([type=checkbox]),textarea,select'); const cb = e.querySelector('input[type=checkbox]');
    const v = cb ? cb.checked : (i ? i.value : (e.innerText || '').trim());
    out[n] = (v === '__None__' || v === 'false') ? '' : v;
  }
  return out;
}"""

CELL_VALUE = """cell => {
        const text = cell.innerText.trim();
        const values = [...cell.querySelectorAll('input, textarea, select')]
            .filter(input => input.getClientRects().length && !['checkbox', 'radio', 'hidden'].includes(input.type))
            .map(input => input.tagName === 'SELECT' ? input.selectedOptions[0]?.text : input.value)
            .filter(value => value && !['false', '__None__', text].includes(value));
        return [text, ...values].filter(Boolean).join(' ');
    }"""

ROW_CELLS = f"rows => rows.map(row => [...row.cells].filter(cell => cell.getClientRects().length).map({CELL_VALUE}))"
