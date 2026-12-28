/**
 * The pop-ups of this page: one build for all of them. A title that says what is pointed at, a table
 * whose columns have names, and a mark in front of each row in the colour it has in the picture.
 * Plain HTML, because pointing at the big table must not re-render it. Style: components/tips.css.
 */
const CALL = 'var(--call)';
const PUT = 'var(--put)';
export const MARK = {
  call: ['dot', CALL],
  put: ['dot', PUT],
  callWall: ['line', CALL],
  putWall: ['line', PUT],
  spot: ['line', 'var(--ink)'],
  pain: ['gem', 'var(--amber)'],
};

/** A signed figure in the colour of its meaning: red = calls built or puts cut, green = the opposite. */
export const toned = (side, v, text) => ({ text, tone: !v ? '' : (side === 'call') === v > 0 ? 'call' : 'put' });

const cell = (c) => (c && typeof c === 'object' ? `<td class="${c.tone || ''}">${c.text}</td>` : `<td>${c ?? ''}</td>`);
const mark = (m) => (m ? `<i class="tp-${m[0]}" style="--k:${m[1]}"></i>` : '');

/**
 * title, sub: what and when. tags: [mark, text] next to the title. heads: names of the value columns.
 * rows: [mark, name, ...values], or null for a dividing line. notes: sentences; flags: [tone, text] that stand out.
 */
export function tipHtml({ title, sub, tags = [], heads, rows = [], flags = [], notes = [] }) {
  const table = rows.length
    ? `<table>${heads ? `<thead><tr><th></th>${heads.map((h) => `<th>${h}</th>`).join('')}</tr></thead>` : ''}${rows
        .reduce((groups, r) => (r ? groups.at(-1).push(r) : groups.push([]), groups), [[]])
        .map((g) => `<tbody>${g.map(([m, name, ...v]) => `<tr><th>${mark(m)}${name}</th>${v.map(cell).join('')}</tr>`).join('')}</tbody>`)
        .join('')}</table>`
    : '';
  return `<div class="tp-h"><b>${title}</b>${tags.map(([k, x]) => `<em class="${k}">${x}</em>`).join('')}${sub ? `<span>${sub}</span>` : ''}</div>${flags
    .map(([k, x]) => `<p class="tp-f ${k}">${x}</p>`)
    .join('')}${table}${notes.map((n) => `<p>${n}</p>`).join('')}`;
}
