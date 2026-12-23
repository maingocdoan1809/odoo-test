"""The layout of the screen on display: every element worth reading or acting on, with its place, attributes and a CSS selector,
and the data of each chart. Analysis reads it before writing Playwright code."""

_MAP_JS = """() => {
  const seen = e => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1 && getComputedStyle(e).visibility !== 'hidden'; };
  const only = s => document.querySelectorAll(s).length === 1;
  const css = e => {
    if (e.id && only('#' + CSS.escape(e.id))) return '#' + CSS.escape(e.id);
    const path = [];
    for (let n = e; n && n !== document.body; n = n.parentElement) {
      const classes = [...n.classList].slice(0, 3).map(c => '.' + CSS.escape(c)).join('');
      let part = n.tagName.toLowerCase() + classes;
      const twins = n.parentElement ? [...n.parentElement.children].filter(c => c.tagName === n.tagName) : [];
      if (twins.length > 1) part += `:nth-of-type(${twins.indexOf(n) + 1})`;
      path.unshift(part);
      if (only(path.join(' > '))) break;
    }
    return path.join(' > ');
  };
  const out = [];
  for (const e of document.body.querySelectorAll('*')) {
    if (['SCRIPT', 'STYLE', 'OPTION'].includes(e.tagName) || e.closest('svg') && e.tagName !== 'svg' || !seen(e)) continue;
    const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join(' ').trim();
    const style = getComputedStyle(e), parent = e.parentElement;
    const clickable = ['BUTTON', 'A', 'SELECT'].includes(e.tagName) || e.getAttribute('role') === 'button'
      || style.cursor === 'pointer' && getComputedStyle(parent).cursor !== 'pointer';
    const control = ['INPUT', 'TEXTAREA', 'CANVAS', 'svg', 'TABLE', 'LABEL'].includes(e.tagName);
    if (!own && !clickable && !control && !e.getAttribute('title') && !e.getAttribute('role')) continue;
    const r = e.getBoundingClientRect();
    const attrs = {};
    for (const a of e.attributes) if (a.name !== 'style' && a.value) attrs[a.name] = a.value.slice(0, 80);
    const item = {tag: e.tagName.toLowerCase(), css: css(e), box: [r.x, r.y, r.width, r.height].map(Math.round), attrs};
    if (own) item.text = own.slice(0, 80);
    if (clickable) item.clickable = true;
    if ('value' in e && typeof e.value === 'string' && e.value) item.value = e.value.slice(0, 80);
    if (clickable || control || own) item.color = style.color;
    const chart = e.tagName === 'CANVAS' && window.Chart && window.Chart.getChart(e);
    if (chart) item.chart = {type: chart.config.type, series: chart.data.datasets.map(s => ({label: s.label || '', points: s.data.length,
      first: s.data.slice(0, 3), color: typeof s.borderColor === 'string' ? s.borderColor : undefined})),
      at: chart.getDatasetMeta(0).data.slice(0, 3).map(p => [Math.round(p.x), Math.round(p.y)])};
    out.push(item);
  }
  return out;
}"""


def screen_map(page):
    return page.evaluate(_MAP_JS)
