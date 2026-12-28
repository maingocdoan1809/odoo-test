({
  pending: () => {
  if (window.__oqaHooked) return; window.__oqaHooked = true; window.__oqaPending = 0; window.__oqaLastIdle = 0;
  const ignore = u => /\/(?:longpolling|bus|websocket)\b/i.test(String(u || ''));
  const dec = () => { window.__oqaPending = Math.max(0, window.__oqaPending - 1); if (window.__oqaPending === 0) window.__oqaLastIdle = Date.now(); };
  const of = window.fetch;
  window.fetch = function(...a) {
    const url = typeof a[0] === 'string' ? a[0] : (a[0] && a[0].url) || '';
    if (ignore(url)) return of.apply(this, a);
    let done = false; const finish = () => { if (!done) { done = true; dec(); } };
    window.__oqaPending++;
    try { return of.apply(this, a).finally(finish); } catch (e) { finish(); throw e; }
  };
  const oo = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function(m, url, ...rest) { this.__oqaUrl = url; return oo.call(this, m, url, ...rest); };
  const os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function(...a) {
    if (ignore(this.__oqaUrl)) return os.apply(this, a);
    let done = false; const finish = () => { if (!done) { done = true; dec(); } };
    window.__oqaPending++; this.addEventListener('loadend', finish, {once: true});
    try { return os.apply(this, a); } catch (e) { finish(); throw e; }
  };
},

  quiet: () => (window.__oqaPending || 0) === 0
  && (!window.__oqaLastIdle || (Date.now() - window.__oqaLastIdle) >= 100)
  && !document.querySelector('.o_loading_indicator, .o_blockUI, .o-main-components-container .o_loading')
  && !!document.querySelector('.o_action_manager, .o_web_client, body'),

  snapshot: () => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const txt = e => (e.innerText || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 160);
  const out = {url: location.href, title: document.title};
  out.breadcrumb = [...document.querySelectorAll('.o_breadcrumb .breadcrumb-item, .o_breadcrumb .active, .o_last_breadcrumb_item')].filter(vis).map(txt);
  out.view = [...document.querySelectorAll('.o_action_manager .o_view_controller, .o_content > div')].filter(vis).map(e => e.className.split(' ').filter(c => /_view$|o_list|o_form|o_kanban/.test(c)).join(' ')).filter(Boolean).slice(0, 3);
  const dialogs = [...document.querySelectorAll('.modal:not(.o_inactive_modal) .modal-content')].filter(vis);
  const scope = dialogs.at(-1) || document;
  out.dialogs = dialogs.map(txt);
  out.notifications = [...document.querySelectorAll('.o_notification, .o_notification_manager .o_notification_content')].filter(vis).map(txt);
  out.invalid = [...scope.querySelectorAll('.o_field_invalid')].filter(vis)
    .map(e => e.closest('.o_field_widget[name]')?.getAttribute('name') || e.getAttribute('name') || txt(e));
  const fieldWidgets = scope === document ? '.o_form_view .o_field_widget[name]' : '.o_field_widget[name]';
  out.fields = [...scope.querySelectorAll(fieldWidgets)].filter(vis).slice(0, 80).map(e => {
    const n = e.getAttribute('name'); const c = e.className;
    const v = e.querySelector('input,textarea,select'); const val = v ? (v.type === 'checkbox' ? v.checked : v.value) : txt(e);
    return n + (c.includes('o_readonly_modifier') ? '[ro]' : '') + (c.includes('o_required_modifier') ? '[req]' : '') + '=' + String(val).slice(0, 60);
  });
  out.buttons = [...scope.querySelectorAll('button')].filter(vis).slice(0, 60).map(b => (b.getAttribute('name') ? b.getAttribute('name') + ' ' : '') + '"' + txt(b).slice(0, 40) + '"');
  out.controls = [...scope.querySelectorAll('button, a, [role="button"], [role="tab"], [role="menuitem"]')].filter(vis).slice(0, 100).map(e => ({
    tag: e.tagName.toLowerCase(), role: e.getAttribute('role') || '', name: e.getAttribute('name') || '',
    label: e.getAttribute('aria-label') || e.getAttribute('title') || txt(e).slice(0, 80),
    disabled: !!e.disabled || e.getAttribute('aria-disabled') === 'true'
  }));
  out.rows = scope.querySelectorAll('.o_data_row').length;
  out.pager = (scope.querySelector('.o_pager_value, .o_pager_counter') || {}).innerText || '';
  return out;
},

  // The frame is a separate fixed layer on top of the page, one box per target. An outline on the element itself is clipped by
  // every ancestor with overflow (toolbars, list cells, button groups) and painted over by the next sibling: a "C" instead of a frame.
  highlight: ([els, color, numbered]) => {
    document.getElementById('__oqa_frames')?.remove();
    const layer = document.createElement('div');
    layer.id = '__oqa_frames'; layer.setAttribute('aria-hidden', 'true');
    layer.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';
    let number = 0;
    for (const e of els) {
      const r = e.getBoundingClientRect();
      if (!r.width && !r.height) continue;
      const pad = 4, box = document.createElement('div');
      box.style.cssText = 'position:fixed;box-sizing:border-box;border:3px solid ' + color + ';border-radius:7px;' +
        'left:' + (r.left - pad) + 'px;top:' + (r.top - pad) + 'px;width:' + (r.width + 2 * pad) + 'px;height:' + (r.height + 2 * pad) + 'px;';
      layer.appendChild(box);
      if (!numbered) continue;
      const badge = document.createElement('div');          // the number the explanation under the picture refers to
      badge.textContent = ++number;
      badge.style.cssText = 'position:fixed;min-width:18px;height:18px;border-radius:9px;color:#fff;text-align:center;' +
        'font:700 12px/18px sans-serif;background:' + color + ';' +
        'left:' + Math.min(r.right + pad - 9, window.innerWidth - 18) + 'px;top:' + Math.max(r.top - pad - 9, 0) + 'px;';
      layer.appendChild(badge);
    }
    document.documentElement.appendChild(layer);
  },

  unhighlight: () => { document.getElementById('__oqa_frames')?.remove(); },

  formValues: () => {
  const out = {};
  for (const e of document.querySelectorAll('.o_form_view .o_field_widget[name]')) {
    const n = e.getAttribute('name'); if (n in out) continue;
    const i = e.querySelector('input:not([type=checkbox]),textarea,select'); const cb = e.querySelector('input[type=checkbox]');
    const stage = e.querySelector('.o_arrow_button_current, [aria-current=step]');   // a statusbar reads as its current stage, not all of them
    const v = cb ? cb.checked : (i ? i.value : (stage ? stage.innerText.trim() : (e.innerText || '').trim()));
    out[n] = (v === '__None__' || v === 'false') ? '' : v;
  }
  return out;
},

  cellValue: cell => {
        const text = cell.innerText.trim();
        const selector = 'input, textarea, select';
        const editors = cell.matches(selector) ? [cell] : [...cell.querySelectorAll(selector)];
        const values = editors
            .filter(input => input.getClientRects().length && !['checkbox', 'radio', 'hidden'].includes(input.type))
            .map(input => input.tagName === 'SELECT' ? input.selectedOptions[0]?.text : input.value)
            .filter(value => value && !['false', '__None__', text].includes(value));
        return [text, ...values].filter(Boolean).join(' ');
    }
})
