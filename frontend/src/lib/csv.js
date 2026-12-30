/* CSV generation + browser download. Dependency-free on purpose: the app
   already ships everything needed, and a spreadsheet round-trip is the
   format managers actually ask for.

   Quoting follows RFC 4180: cells containing a quote, comma, newline or
   edge whitespace are quoted, embedded quotes are doubled, rows are joined
   with CRLF. A UTF-8 BOM is prepended on download so Excel opens non-Latin
   labels (Amharic names, accented categories) instead of mojibake. */

export function csvCell(value) {
  if (value === null || value === undefined) return "";
  const text = String(value);
  return /[",\n\r]/.test(text) || /^\s|\s$/.test(text)
    ? `"${text.replace(/"/g, '""')}"`
    : text;
}

export function toCsv(rows) {
  return rows.map((row) => row.map(csvCell).join(",")).join("\r\n");
}

export function downloadCsv(filename, rows) {
  const blob = new Blob(["\uFEFF", toCsv(rows)], {
    type: "text/csv;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Revoke on the next tick: revoking synchronously cancels the download
  // in some browsers.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default toCsv;
