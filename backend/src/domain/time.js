const collegeDate = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
});

export function today(now = new Date()) {
  const parts = Object.fromEntries(collegeDate.formatToParts(now).map(({ type, value }) => [type, value]));
  return [parts.year, parts.month, parts.day].join('-');
}

export function utc(value) {
  return value == null ? null : value.replace(' ', 'T') + 'Z';
}
