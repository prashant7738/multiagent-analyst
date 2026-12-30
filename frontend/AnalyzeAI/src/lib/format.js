/** Money the way it is printed in the report: 98,130.00 */
export const money = (value) =>
  Number(value).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Short axis labels: 12.5K */
export const compact = (value) =>
  Number(value).toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 2 });

/** "2024-03-06" as a calendar day, whatever the reader's time zone. */
export const parseDay = (text) => new Date(`${text}T00:00:00Z`);

const format = (options) => {
  const formatter = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...options });
  return (day) => formatter.format(typeof day === "string" ? parseDay(day) : day);
};
export const longDay = format({ day: "numeric", month: "long", year: "numeric" });
export const shortDay = format({ day: "numeric", month: "short" });
export const monthYear = format({ month: "short", year: "numeric" });
export const weekday = format({ weekday: "long" });
export const shortDate = format({ day: "numeric", month: "short", year: "numeric" });
