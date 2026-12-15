// 通用工具：默认转义的 html 模板、数字格式化、DOM 助手

const RAW = Symbol('raw-html');

export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/** 标记一段"已确认安全"的 HTML，不再二次转义。 */
export function raw(str) {
  return { [RAW]: String(str ?? '') };
}

function render(value) {
  if (value === null || value === undefined || value === false) return '';
  if (Array.isArray(value)) return value.map(render).join('');
  if (typeof value === 'object' && RAW in value) return value[RAW];
  return escapeHtml(value);
}

/**
 * 标签模板：插值默认转义；嵌套 html`` 片段、数组（自动拼接）原样保留。
 * 用法：html`<td>${row.name}</td>${rows.map(r => html`<tr>…</tr>`)}`
 */
export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((v, i) => { out += render(v) + strings[i + 1]; });
  return raw(out);
}

export const $ = (id) => document.getElementById(id);

/** 把 html`` 片段写入元素 */
export function setHtml(target, fragment) {
  const el = typeof target === 'string' ? $(target) : target;
  if (el) el.innerHTML = fragment && RAW in fragment ? fragment[RAW] : render(fragment);
}

export function setText(target, text) {
  const el = typeof target === 'string' ? $(target) : target;
  if (el) el.textContent = text;
}

/** +12.5 / -3 形式的带符号数 */
export const signed = (n) => (Number(n) >= 0 ? '+' : '') + n;
export const signedClass = (n) => (Number(n) >= 0 ? 'pos' : 'neg');
export const pct = (x, digits = 1) => `${(Number(x) * 100).toFixed(digits)}%`;

export function formatSalesRmb(val) {
  const n = Number(val || 0);
  if (!n || Number.isNaN(n)) return '-';
  if (n >= 1e8) return `${(n / 1e8).toFixed(2)} 亿`;
  if (n >= 1e4) return `${(n / 1e4).toFixed(1)} 万`;
  return `${n.toLocaleString('zh-CN')} 元`;
}

export const shortHash = (h, n = 12) => String(h ?? '').slice(0, n);
