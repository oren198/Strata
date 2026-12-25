// Shared formatting helpers for the Console's proof surfaces.
// The engine writes its times in UTC, and some of them do not say so: "2026-12-25 16:12:59". A browser
// takes those for local time, so every time from the server is read here.
const NO_ZONE = /^\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?$/;
function parseTime(value) {
  return new Date(NO_ZONE.test(value) ? `${value.replace(" ", "T")}Z` : value);
}

function humanAgo(iso) {
  if (!iso) return "never";
  const then = parseTime(iso).getTime();
  if (Number.isNaN(then)) return "unknown";
  const secs = Math.max(0, Math.round((Date.now() - then) / 1000));
  if (secs < 45) return "just now";
  const units = [
    [60, "minute"], [3600, "hour"], [86400, "day"],
    [604800, "week"], [2592000, "month"], [31536000, "year"],
  ];
  let value = secs, label = "second";
  for (const [size, name] of units) {
    if (secs < size) break;
    value = Math.floor(secs / size);
    label = name;
  }
  return `${value} ${label}${value === 1 ? "" : "s"} ago`;
}

// One style for every date, in the reader's own language, clock and time zone: "Nov 3, 2026",
// "Nov 3, 2026, 12:00 PM", and with the seconds in a tooltip, where two notes of one minute differ.
const DAY = { day: "numeric", month: "short", year: "numeric" };
const MINUTE = { ...DAY, hour: "numeric", minute: "2-digit" };
function inStyle(iso, style) {
  if (!iso) return "";
  const d = parseTime(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, style);
}
const dayOf = (iso) => inStyle(iso, DAY);
const absoluteTime = (iso) => inStyle(iso, MINUTE);
const exactTime = (iso) => inStyle(iso, { ...MINUTE, second: "2-digit" });
const monthOfYear = (iso) => inStyle(iso, { month: "long", year: "numeric" });

function formatNumber(n) {
  return new Intl.NumberFormat().format(n || 0);
}

// The mark on a contribution that came over the HTTP API (ADR 0019 D5). Shown wherever a person is
// shown the contribution's author. The words are the same as strata.console_marks.
function receivedViaMark(receivedVia) {
  const base =
    "Received over HTTP. The scope is as stated in the request and was not checked against a session binding.";
  if (receivedVia === "http") return base;
  if (receivedVia === "http+token") return base + " The request carried the Console token.";
  return "";
}

window.receivedViaMark = receivedViaMark;
window.parseTime = parseTime;
window.humanAgo = humanAgo;
window.dayOf = dayOf;
window.absoluteTime = absoluteTime;
window.exactTime = exactTime;
window.formatNumber = formatNumber;
