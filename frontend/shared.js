const paths = {
  assistant: 'M11 2Q11 11 2 11Q11 11 11 20Q11 11 20 11Q11 11 11 2M19 16v6m-3-3h6',
  home: 'M3 10l9-8 9 8v11H3z M9 21v-7h6v7',
  product: 'M2 8l10-5 10 5-10 5z M2 13l10 5 10-5',
  workspace: 'M6 7l5 10m3 0 5-10M7 5h10 M4 3a2 2 0 1 0 .1 0M20 3a2 2 0 1 0 .1 0M12 17a2 2 0 1 0 .1 0',
  search: 'M10 3a7 7 0 1 0 .1 0M15 15l6 6',
  theme: 'M12 2a10 10 0 1 0 0 20q3 0 2-3t3-3q5 0 5-5Q21 2 12 2M7 10h.2M11 6h.2M16 8h.2',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  repository: 'M4 19V5q0-2 2-2h14v18H6q-4-2 0-5h14M9 3v7l2-2 2 2V3',
  graph: 'M12 8v4M5 16v-4h14v4 M9 2h6v6H9z M2 16h6v6H2z M16 16h6v6h-6z',
  files: 'M2 6q0-2 2-2h6l3 3h7q2 0 2 2v10q0 1-2 1H4q-2 0-2-2z M2 10h20',
  dependencies:
    'M6 8v8m0-4q12 0 12-4 M3 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0 M3 19a3 3 0 1 0 6 0 3 3 0 1 0-6 0 M15 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  quality: 'M12 2l9 4v6q0 6-9 10-9-4-9-10V6z M8 12l3 3 5-6',
  risk: 'M2 12h5l3-8 4 16 3-8h5',
  reports: 'M5 2h10l4 4v16H5z M9 16v-3m3 3V8m3 8v-5',
  code: 'M7 7l-5 5 5 5 M17 7l5 5-5 5 M14 3l-4 18',
  box: 'M12 2L2 7v10l10 5 10-5V7z M2 7l10 5 10-5M12 12v10',
  download: 'M12 3v12m-5-5 5 5 5-5 M4 16v5h16v-5',
  expand: 'M15 3h6v6m-6 0 6-6M9 21H3v-6m6 0-6 6',
  file: 'M5 2h9l5 5v15H5z M14 2v6h5 M9 13h6m-6 4h4',
  clock: 'M12 6v6l4 2 M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0',
  fit: 'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6 M9 9h6v6H9z',
}
export const icon = (key) =>
  `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[key]}"/></svg>`
export const $ = (selector) => document.querySelector(selector)
export const esc = (value) =>
  String(value ?? '').replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';')
export const fmt = (number) => (Number.isFinite(number) ? number.toLocaleString('en-US') : '—')
export const match = (value, term) => value.toLowerCase().includes(term.trim().toLowerCase())
export const empty = (message) => '<p class="empty">' + esc(message) + '</p>'
