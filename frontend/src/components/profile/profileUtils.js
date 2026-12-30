export function formatProfileDate(value) {
  if (!value) return "";
  return new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short" })
    .format(new Date(`${value}T00:00:00`));
}
