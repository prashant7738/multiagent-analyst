import React from "react";
import { Link } from "react-router-dom";
import { ChevronDown } from "lucide-react";
import AppNavbar from "@/components/AppNavbar";
import SalesChart from "@/components/SalesChart";
import SalesTable from "@/components/SalesTable";
import Button from "@/components/ui/button";
import { Footer } from "@/layouts/AppLayout";
import { useAuth } from "@/contexts/AuthContext";
import { MAX_UPLOAD_MB } from "@/lib/api";
import { money } from "@/lib/format";
import { SAMPLE_SALES } from "@/lib/sampleSales";

const FAQ = [
  {
    q: "What kind of file can I upload?",
    a: "A CSV file of your sales with a date and an amount on each line: a till export, an online shop export, or your own spreadsheet saved as CSV. Item, quantity, payment type and refunds are used when they are there. Excel files need to be saved as CSV first.",
  },
  {
    q: "How do I know the numbers are right?",
    a: "The sales total is added up a second time from your original file and compared with the report. If they differ, no report is made and you are told why. If your file does not show whether 03/04 is March or April, the report says which one it used.",
  },
  {
    q: "What does the AI do?",
    a: "It helps work out what each column means and writes the summary. It does not do the adding up: all figures are calculated by ordinary code.",
  },
  {
    q: "Do I need any technical skills?",
    a: "No. Choose your file, press one button and read the report.",
  },
  {
    q: "Is my file kept?",
    a: "Your file and its report stay on the server until you delete them from your reports page. Only upload data you are allowed to share.",
  },
];

const STEPS = [
  { title: "Choose your sales file", body: `A CSV from your till, online shop or spreadsheet, up to ${MAX_UPLOAD_MB} MB.` },
  { title: "Wait about a minute", body: "Each step says in plain words what it is doing." },
  { title: "Read your results", body: "Total sales first, then your best days and best sellers." },
  { title: "Keep the report", body: "Download it to print, or send it to your accountant." },
];

const FILE_ROWS = [
  ["2024-03-01", "Pen", "4", "80", "Cash"],
  ["2024-03-02", "Geometry Box", "3", "960", "Card"],
  ["2024-03-03", "School Bag", "2", "3,700", "Cash"],
];

const container = "mx-auto w-full max-w-6xl px-4 sm:px-6";
const sectionTitle = "text-3xl font-bold sm:text-4xl";

/** The idea of the product in one object: a bill, and the carbon copy that has to agree with it. */
function BillWithCopy() {
  return (
    <figure className="mx-auto w-full max-w-md pb-24 pr-5 sm:pr-8">
      <div className="relative">
        <div aria-hidden="true" className="copy-out absolute inset-0 translate-x-5 translate-y-[5.5rem] rotate-[1.5deg] bg-[#fbdfe7] text-[#1a2142] shadow-lg shadow-black/20 sm:translate-x-8">
          <div className="absolute inset-x-6 bottom-4 flex items-baseline justify-between gap-4">
            <span className="text-base">Your file, added again</span>
            <span className="tnum text-xl font-bold">{money(SAMPLE_SALES.total)}</span>
          </div>
        </div>
        <div className="torn relative bg-white px-6 pb-6 pt-8 text-[#1a2142] shadow-lg shadow-black/20" style={{ "--rule": "#2c3f9f", "--line": "#d3d8e8", "--surface": "#fff", "--accent-ink": "#2c3f9f" }}>
          <div className="flex items-baseline justify-between gap-4">
            <p className="text-2xl font-bold">Sales report</p>
            <p className="text-base text-[#555e80]">1 to 25 March</p>
          </div>
          <table className="bill mt-5 text-base">
            <thead><tr><th scope="col">Item</th><th scope="col" className="amount">Sales</th></tr></thead>
            <tbody>
              {SAMPLE_SALES.items.map((item) => (
                <tr key={item.name}><td>{item.name}</td><td className="amount">{money(item.total)}</td></tr>
              ))}
            </tbody>
            <tfoot><tr className="text-xl"><td>Total</td><td className="amount">{money(SAMPLE_SALES.total)}</td></tr></tfoot>
          </table>
        </div>
      </div>
      <figcaption className="sr-only">
        A sample report for a made-up stationery shop. The total, {money(SAMPLE_SALES.total)}, matches the file when it is added up a second time.
      </figcaption>
    </figure>
  );
}

export default function LandingPage() {
  const { user } = useAuth();
  const start = user ? "/analyze" : "/signup";
  const startLabel = user ? "Make a report" : "Get started";

  return (
    <div className="bg-canvas text-ink">
      <AppNavbar />

      <main>
        <section className="on-field overflow-hidden bg-field text-white">
          <div className={`${container} grid items-center gap-14 py-14 lg:min-h-[calc(100dvh-4.1rem)] lg:grid-cols-[1.15fr_1fr] lg:py-16`}>
            <div>
              <h1 className="max-w-[11ch] text-5xl font-bold sm:text-7xl sm:leading-[1.02]">Know what your shop sold</h1>
              <p className="mt-6 max-w-[34ch] text-xl text-[#dfe4fb]">
                Upload your sales file. Get a clear report, with the total added up twice.
              </p>
              <div className="mt-9 flex flex-wrap items-center gap-x-7 gap-y-4">
                <Button as={Link} to={start} size="lg" variant="paper">{startLabel}</Button>
                <a href="#sample" className="text-lg font-semibold underline decoration-2 underline-offset-4 hover:decoration-[#fbdfe7]">See a sample</a>
              </div>
            </div>
            <BillWithCopy />
          </div>
        </section>

        <section id="sample" className="scroll-mt-16 bg-surface">
          <div className={`${container} py-16 lg:py-24`}>
            <h2 className={sectionTitle}>See which days earned the money</h2>
            <p className="mt-3 max-w-[56ch] text-lg text-ink-secondary">
              This is a sample from a made-up stationery shop. Move over the days to read each one.
            </p>
            <div className="mt-10"><SalesChart sales={SAMPLE_SALES} /></div>
          </div>
        </section>

        <section className={`${container} grid gap-10 py-16 lg:grid-cols-[1fr_1.7fr] lg:gap-16 lg:py-24`}>
          <div>
            <h2 className={sectionTitle}>And which items</h2>
            <p className="mt-3 max-w-[40ch] text-lg text-ink-secondary">
              Best sellers are ranked by the money they bring in. If your file has them, you also see payment types, refunds and your strongest weekday.
            </p>
          </div>
          <div className="space-y-8">
            <SalesTable name="Item" rows={SAMPLE_SALES.items} />
            <SalesTable name="Payment" rows={SAMPLE_SALES.payments} />
          </div>
        </section>

        <section className="bg-copy">
          <div className={`${container} py-16 lg:py-24`}>
            <h2 className="max-w-[16ch] text-4xl font-bold sm:text-5xl">Every total is added up twice</h2>
            <div className="mt-10 grid gap-10 lg:grid-cols-[1.5fr_1fr] lg:gap-16">
              <dl className="tnum divide-y divide-copy-line border-y border-copy-line text-xl sm:text-3xl">
                {[["Your file, added again", SAMPLE_SALES.total], ["The report", SAMPLE_SALES.total], ["Difference", 0]].map(([label, value]) => (
                  <div key={label} className="flex items-baseline justify-between gap-4 py-4 last:font-bold">
                    <dt>{label}</dt><dd>{money(value)}</dd>
                  </div>
                ))}
              </dl>
              <p className="max-w-[40ch] self-end text-lg text-ink-secondary">
                The second time, the sales are added up straight from your original file. If the two totals do not agree, you get an explanation instead of a report.
              </p>
            </div>
          </div>
        </section>

        <section className="overflow-hidden bg-surface">
          <div className={`${container} grid items-center gap-12 py-16 lg:grid-cols-[1fr_1.5fr] lg:py-24`}>
            <div>
              <h2 className={sectionTitle}>A report you can hand over</h2>
              <p className="mt-3 max-w-[40ch] text-lg text-ink-secondary">
                Print it, file it, or send it to your accountant. It lists every day, what sold, how people paid, and how the figures were made.
              </p>
            </div>
            <div className="grid grid-cols-2 gap-4 sm:gap-6">
              <img src="/report-page-1.webp" width="745" height="1053" loading="lazy" alt="First page of a sample sales report: the total, key figures, a summary and the totals check." className="w-full border border-line" />
              <img src="/report-page-2.webp" width="745" height="1053" loading="lazy" alt="Second page of the sample report: sales over time, what sold and how customers paid." className="mt-10 w-full border border-line" />
            </div>
          </div>
        </section>

        <section id="how-it-works" className={`${container} scroll-mt-16 py-16 lg:py-24`}>
          <h2 className={sectionTitle}>How it works</h2>
          <ol className="mt-8 border-[1.5px] border-rule bg-surface">
            {STEPS.map((step, i) => (
              <li key={step.title} className="grid grid-cols-[3.25rem_1fr] border-line [&+li]:border-t">
                <span aria-hidden="true" className="tnum border-r border-line py-4 text-center text-xl font-bold text-accent-ink">{i + 1}</span>
                <div className="px-5 py-4 md:grid md:grid-cols-[1fr_1.4fr] md:gap-6">
                  <h3 className="text-xl font-semibold">{step.title}</h3>
                  <p className="text-lg text-ink-secondary">{step.body}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section className="bg-surface">
          <div className={`${container} grid gap-10 py-16 lg:grid-cols-[1fr_1.7fr] lg:gap-16 lg:py-24`}>
            <div>
              <h2 className={sectionTitle}>What your file needs</h2>
              <p className="mt-3 max-w-[40ch] text-lg text-ink-secondary">
                A date and an amount on each line. Everything else is a bonus, and your columns can have any names.
              </p>
            </div>
            <div className="overflow-x-auto">
              <table className="bill">
                <thead><tr><th scope="col">Date</th><th scope="col">Item Name</th><th scope="col" className="amount">Qty</th><th scope="col" className="amount">Amt (NPR)</th><th scope="col">Paid By</th></tr></thead>
                <tbody>
                  {FILE_ROWS.map(([date, item, qty, amount, paid]) => (
                    <tr key={date}>
                      <td className="whitespace-nowrap font-semibold">{date}</td>
                      <td className="text-ink-muted">{item}</td>
                      <td className="amount text-ink-muted">{qty}</td>
                      <td className="amount font-semibold">{amount}</td>
                      <td className="text-ink-muted">{paid}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <section className={`${container} grid gap-8 py-16 lg:grid-cols-[1fr_1.7fr] lg:gap-16 lg:py-24`}>
          <h2 className={sectionTitle}>Questions</h2>
          <div className="divide-y divide-line-strong border-y border-line-strong">
            {FAQ.map((item) => (
              <details key={item.q} className="group">
                <summary className="flex list-none items-center justify-between gap-4 py-4 text-xl font-semibold [&::-webkit-details-marker]:hidden">
                  {item.q}
                  <ChevronDown size={20} aria-hidden="true" className="shrink-0 text-ink-muted transition-transform duration-200 group-open:rotate-180" />
                </summary>
                <p className="max-w-[62ch] pb-5 text-lg text-ink-secondary">{item.a}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="on-field bg-field text-white">
          <div className={`${container} flex flex-wrap items-center justify-between gap-8 py-14 lg:py-20`}>
            <h2 className="max-w-[18ch] text-4xl font-bold sm:text-5xl">Try it with last month&apos;s sales</h2>
            <Button as={Link} to={start} size="lg" variant="paper">{startLabel}</Button>
          </div>
        </section>
      </main>

      <Footer />
    </div>
  );
}
