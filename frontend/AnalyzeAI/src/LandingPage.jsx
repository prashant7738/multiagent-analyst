import React from "react";
import { Link } from "react-router-dom";
import { ArrowRight, CheckCircle, ChevronDown } from "lucide-react";
import AppNavbar from "@/components/AppNavbar";
import Button from "@/components/ui/button";
import { useAuth } from "@/contexts/AuthContext";
import { MAX_UPLOAD_MB } from "@/lib/api";

const FAQ = [
  {
    q: "What kind of data does AnalyzeAI accept?",
    a: "A CSV file of your sales with a date and an amount on each line: a till export, an online shop export, or your own spreadsheet saved as CSV. Item, quantity, payment type and refunds are used when they are there. Excel files need to be saved as CSV first.",
  },
  {
    q: "What happens to my file?",
    a: "Six agents run one after another: they read the file, work out what each column means, tidy it, calculate the figures, check them, and write the report.",
  },
  {
    q: "How do I know the numbers are right?",
    a: "The sales total is added up a second time from your original file and compared with the report. If they differ, no report is made and you are told why. If your file does not show whether 03/04 is March or April, the report says which one it used.",
  },
  {
    q: "What does the final report look like?",
    a: "A formatted PDF or HTML document with an executive summary, statistical tables, generated charts, plain-language insights, and recommendations, ready to share.",
  },
  {
    q: "Do I need any technical skills?",
    a: "None. Upload a CSV, press Analyze, and read the report. Cleaning, statistics, visualization, and writing all happen automatically.",
  },
  {
    q: "Is my uploaded data stored permanently?",
    a: "Your file and its report stay on the server until you delete the analysis from your History page. Only upload data you are allowed to share.",
  },
];

const STEPS = [
  { title: "Upload a CSV", body: `An export from your till, online shop or spreadsheet, up to ${MAX_UPLOAD_MB} MB.` },
  { title: "Watch it work", body: "Each step says in plain words what it is doing." },
  { title: "Read the results", body: "Total sales first, then your best days and best sellers." },
  { title: "Share the report", body: "Download it as a PDF or a web page." },
];

const PROMISES = [
  {
    title: "Your sales at a glance",
    body: "Total sales, refunds, average sale, best day, strongest weekday, best sellers and payment types, when your file has those columns.",
  },
  {
    title: "Numbers before words",
    body: "All figures are calculated by ordinary code. AI helps label your columns and write the summary; it does not do the adding up.",
  },
  {
    title: "Stops when totals disagree",
    body: "The sales total is added up a second time from your original file. If the two do not agree, you get an explanation instead of a report.",
  },
];

// Real output for backend/tests/sales_files/madeup_stationery_nepal.csv (made-up shop data).
const SAMPLE = {
  total: "98,130.00",
  items: [["School Bag", 72150], ["Geometry Box", 19840], ["Notebook", 5100], ["Pen", 1040]],
};

function SampleReport() {
  const most = SAMPLE.items[0][1];
  return (
    <figure className="rounded-panel border border-line bg-surface p-5 sm:p-7">
      <p className="text-sm text-ink-muted">Total sales, March</p>
      <p className="tnum mt-1 font-heading text-4xl font-bold">{SAMPLE.total}</p>
      <p className="mt-2 flex items-center gap-2 text-sm text-success">
        <CheckCircle size={16} aria-hidden="true" /> Totals match your file.
      </p>
      <dl className="mt-6 space-y-3 text-sm">
        {SAMPLE.items.map(([name, amount]) => (
          <div key={name}>
            <div className="flex justify-between gap-4">
              <dt>{name}</dt>
              <dd className="tnum text-ink-secondary">{amount.toLocaleString("en-US")}</dd>
            </div>
            <div aria-hidden="true" className="mt-1.5 h-2 rounded-full bg-accent" style={{ width: `${Math.max(1.5, (amount / most) * 100)}%` }} />
          </div>
        ))}
      </dl>
      <p className="mt-6 border-t border-line pt-4 text-sm text-ink-secondary">
        Your best day was 6 March, with 16,040.00 in sales.
      </p>
      <figcaption className="mt-1 text-sm text-ink-muted">Sample from a made-up stationery shop.</figcaption>
    </figure>
  );
}

const container = "mx-auto w-full max-w-6xl px-4 sm:px-6";

export default function LandingPage() {
  const { user } = useAuth();
  const start = user ? "/analyze" : "/signup";

  return (
    <div className="bg-canvas text-ink">
      <AppNavbar />

      <main>
        <section className={`${container} grid items-center gap-12 py-16 lg:grid-cols-[1.1fr_1fr] lg:py-24`}>
          <div>
            <h1 className="text-5xl font-bold sm:text-6xl">Your daily sales, made clear.</h1>
            <p className="mt-6 max-w-xl text-lg text-ink-secondary">
              For small shops. Upload your sales file and see what you sold, your best days, your best sellers and your refunds, with the total checked against your own file.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Button as={Link} to={start} size="lg">{user ? "Analyze a file" : "Get started"} <ArrowRight size={18} aria-hidden="true" /></Button>
              <Button as="a" href="#how-it-works" variant="secondary" size="lg">How it works</Button>
            </div>
          </div>
          <SampleReport />
        </section>

        <section id="how-it-works" className="scroll-mt-16 border-t border-line">
          <div className={`${container} py-16 lg:py-20`}>
            <h2 className="text-3xl font-bold">How it works</h2>
            <ol className="mt-8 grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
              {STEPS.map((step, i) => (
                <li key={step.title}>
                  <h3 className="text-lg font-semibold"><span className="tnum text-accent-ink">{i + 1}.</span> {step.title}</h3>
                  <p className="mt-2 text-ink-secondary">{step.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="border-t border-line bg-surface">
          <div className={`${container} grid gap-10 py-16 lg:grid-cols-[1fr_1.6fr] lg:py-20`}>
            <div>
              <h2 className="text-3xl font-bold">Made for shop owners</h2>
              <p className="mt-3 max-w-sm text-ink-secondary">The figures come from your file. If something is unclear, the report says so.</p>
            </div>
            <dl className="divide-y divide-line">
              {PROMISES.map((item) => (
                <div key={item.title} className="py-6 first:pt-0 last:pb-0">
                  <dt className="font-heading text-lg font-semibold">{item.title}</dt>
                  <dd className="mt-1.5 max-w-[65ch] text-ink-secondary">{item.body}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <section className="border-t border-line">
          <div className="mx-auto w-full max-w-3xl px-4 py-16 sm:px-6 lg:py-20">
            <h2 className="text-3xl font-bold">Questions</h2>
            <div className="mt-6 divide-y divide-line border-y border-line">
              {FAQ.map((item) => (
                <details key={item.q} className="group">
                  <summary className="flex list-none items-center justify-between gap-4 py-4 font-medium [&::-webkit-details-marker]:hidden">
                    {item.q}
                    <ChevronDown size={18} aria-hidden="true" className="shrink-0 text-ink-muted transition-transform duration-200 group-open:rotate-180" />
                  </summary>
                  <p className="max-w-[65ch] pb-5 text-ink-secondary">{item.a}</p>
                </details>
              ))}
            </div>
            <div className="mt-14 flex flex-wrap items-center justify-between gap-6">
              <div>
                <h2 className="text-2xl font-bold">See your own sales</h2>
                <p className="mt-1 text-ink-secondary">Upload a sales file and see how your shop is doing.</p>
              </div>
              <Button as={Link} to={start} size="lg">{user ? "Analyze a file" : "Get started"} <ArrowRight size={18} aria-hidden="true" /></Button>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-line px-4 py-6 text-center text-sm text-ink-muted">
        AnalyzeAI. Clear sales reports for small shops.
      </footer>
    </div>
  );
}
