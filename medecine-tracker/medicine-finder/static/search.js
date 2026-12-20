// How old the information is. Both dates are "YYYY-MM-DD".
function ageLabel(updated, today) {
  const days = (Date.parse(today) - Date.parse(updated)) / (24 * 60 * 60 * 1000);
  if (days <= 0) return "updated today";
  if (days === 1) return "updated 1 day ago";
  return `updated ${days} days ago`;
}

// Node (the tests) needs the export; in the browser this is already a global.
if (typeof module !== "undefined") module.exports = { ageLabel };
