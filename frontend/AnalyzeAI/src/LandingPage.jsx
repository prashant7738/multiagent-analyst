import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import { ArrowRight, ChevronDown } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import AppNavbar from "@/components/AppNavbar";

export default function LandingPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [faqOpen, setFaqOpen] = useState(null);

  const faqItems = [
    {
      q: "What kind of data does AnalyzeAI accept?",
      a: "A CSV file of your sales with a date and an amount on each line: a till export, an online shop export, or your own spreadsheet saved as CSV. Item, quantity, payment type and refunds are used when they are there. Excel files need to be saved as CSV first.",
    },
    {
      q: "How does the multi-agent pipeline work?",
      a: "Six agents run in sequence: Structural Profiler, Semantic Tagger, Preprocessor, Statistics & Visualization, Quality Guardrail, and Report Assembly. Each hands verified state to the next.",
    },
    {
      q: "How do I know the numbers are right?",
      a: "The sales total is added up a second time from your original file and compared with the report. If they differ, no report is made and you are told why. If your file does not show whether 03/04 is March or April, the report says which one it used.",
    },
    {
      q: "What does the final report look like?",
      a: "A formatted PDF or HTML document with an executive summary, statistical tables, generated charts, plain-language insights, and recommendations — ready to share.",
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

  const steps = [
    { n: "01", title: "Upload a CSV", body: "An export from your till, online shop or spreadsheet, up to 100 MB." },
    { n: "02", title: "Agents run live", body: "Watch each stage complete with plain-language status." },
    { n: "03", title: "Read the results", body: "Total sales first, then your best days and best sellers." },
    { n: "04", title: "Share the report", body: "Download a formatted PDF or HTML deliverable." },
  ];

  return (
    <div className="bg-canvas text-ink">
      <AppNavbar />

      {/* ─── HERO SECTION ─── */}
      <section className="min-h-screen flex items-center pt-24 pb-24 px-4 md:px-8">
        <div className="max-w-5xl mx-auto w-full">
          {/* Marginalia */}
          <motion.div
            initial={{ opacity: 0, y: -20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            className="mb-8 text-xs tracking-widest uppercase text-accent"
          >
            <span className="opacity-50">v1.0.0</span>
            <span className="mx-2 opacity-30">·</span>
            <span className="opacity-50">Sales reports</span>
            <span className="mx-2 opacity-30">·</span>
            <span className="opacity-50">For small shops</span>
          </motion.div>

          {/* Main Headline */}
          <motion.h1
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.8, delay: 0.1 }}
            className="text-5xl md:text-7xl leading-tight mb-6 font-serif font-bold"
          >
            Your daily sales,<br />
            made clear.
          </motion.h1>

          {/* Subheading */}
          <motion.p
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.8, delay: 0.2 }}
            className="text-lg md:text-xl text-ink-secondary max-w-2xl mb-8 leading-relaxed"
          >
            For small shops. Upload your sales file and see what you sold, your best days, your best sellers and your refunds, with the total checked against your own file.
          </motion.p>

          {/* CTA Buttons */}
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.8, delay: 0.3 }}
            className="flex gap-4 flex-wrap"
          >
            <motion.button
              whileHover={{ y: -2 }}
              whileTap={{ scale: 0.98 }}
              onClick={() => navigate(user ? "/analyze" : "/login")}
              className="px-8 py-3 bg-amber-700 hover:bg-amber-800 text-white font-medium text-base flex items-center gap-2 transition-all"
            >
              Get Started
              <ArrowRight className="w-4 h-4" />
            </motion.button>

            <motion.button
              whileHover={{ y: -2 }}
              whileTap={{ scale: 0.98 }}
              onClick={() =>
                document.getElementById("how-it-works")?.scrollIntoView({ behavior: "smooth" })
              }
              className="px-8 py-3 border border-line text-ink hover:bg-raised font-medium text-base transition-all"
            >
              Learn More
            </motion.button>
          </motion.div>

          {/* Technical specs marginalia */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.8, delay: 0.5 }}
            className="mt-16 pt-8 border-t border-line flex flex-wrap gap-8 text-xs"
          >
            <div>
              <div className="text-accent font-mono text-xs mb-1">YOUR TOTAL, CHECKED</div>
              <div className="text-ink-secondary">Added up twice from your file</div>
            </div>
            <div>
              <div className="text-accent font-mono text-xs mb-1">NOTHING FILLED IN</div>
              <div className="text-ink-secondary">Blank amounts stay blank</div>
            </div>
            <div>
              <div className="text-accent font-mono text-xs mb-1">PLAIN WORDS</div>
              <div className="text-ink-secondary">No statistics knowledge needed</div>
            </div>
          </motion.div>
        </div>
      </section>

      {/* ─── HOW IT WORKS ─── */}
      <section id="how-it-works" className="scroll-mt-24 py-24 px-4 md:px-8 border-t border-line">
        <div className="max-w-5xl mx-auto w-full">
          <motion.h2
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            className="text-4xl md:text-5xl font-serif font-bold mb-4"
          >
            How it works.
          </motion.h2>
          <motion.p
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.1 }}
            className="text-ink-secondary text-lg mb-12 max-w-2xl"
          >
            Your file goes through six steps: read, understand, clean, calculate, check and explain.
          </motion.p>

          {/* Steps Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
            {steps.map((step, i) => (
              <motion.div
                key={i}
                initial={{ opacity: 0, y: 20 }}
                whileInView={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, delay: i * 0.1 }}
                viewport={{ once: true }}
                className="border border-line p-8"
              >
                <div className="text-accent text-sm font-mono font-bold mb-3 opacity-60">
                  {step.n}
                </div>
                <h3 className="text-xl font-serif font-bold mb-3">{step.title}</h3>
                <p className="text-ink-secondary text-sm">{step.body}</p>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* ─── FEATURES ─── */}
      <section className="py-24 px-4 md:px-8 border-t border-line bg-neutral-50 dark:bg-neutral-900">
        <div className="max-w-5xl mx-auto w-full">
          <motion.h2
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            className="text-4xl md:text-5xl font-serif font-bold mb-4"
          >
            Made for shop owners.
          </motion.h2>
          <motion.p
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.1 }}
            className="text-ink-secondary text-lg mb-12 max-w-2xl"
          >
            The figures come from your file. If something is unclear, the report says so.
          </motion.p>

          <div className="space-y-8">
            {[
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
            ].map((feature, i) => (
              <motion.div
                key={i}
                initial={{ opacity: 0, x: -20 }}
                whileInView={{ opacity: 1, x: 0 }}
                transition={{ duration: 0.6, delay: i * 0.1 }}
                viewport={{ once: true }}
                className="border border-line p-8"
              >
                <h3 className="text-2xl font-serif font-bold mb-3">{feature.title}</h3>
                <p className="text-ink-secondary">{feature.body}</p>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* ─── FAQ ─── */}
      <section className="py-24 px-4 md:px-8 border-t border-line">
        <div className="max-w-3xl mx-auto w-full">
          <motion.h2
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            className="text-4xl md:text-5xl font-serif font-bold mb-12"
          >
            Questions.
          </motion.h2>

          <div className="space-y-4">
            {faqItems.map((item, i) => (
              <motion.div
                key={i}
                initial={{ opacity: 0, y: 10 }}
                whileInView={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, delay: i * 0.05 }}
                viewport={{ once: true }}
                className="border border-line"
              >
                <button
                  onClick={() => setFaqOpen(faqOpen === i ? null : i)}
                  className="w-full px-8 py-6 flex items-start justify-between gap-4 hover:bg-neutral-50 dark:hover:bg-neutral-900 transition-colors"
                >
                  <h3 className="text-left font-serif text-lg font-bold">{item.q}</h3>
                  <motion.div
                    animate={{ rotate: faqOpen === i ? 180 : 0 }}
                    transition={{ duration: 0.3 }}
                    className="flex-shrink-0 mt-1"
                  >
                    <ChevronDown className="w-5 h-5 text-accent" />
                  </motion.div>
                </button>

                <motion.div
                  animate={{ height: faqOpen === i ? "auto" : 0 }}
                  transition={{ duration: 0.3 }}
                  className="overflow-hidden"
                >
                  <p className="px-8 pb-6 text-ink-secondary border-t border-line pt-6">
                    {item.a}
                  </p>
                </motion.div>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* ─── FOOTER CTA ─── */}
      <section className="py-24 px-4 md:px-8 border-t border-line">
        <div className="max-w-3xl mx-auto w-full text-center">
          <motion.h2
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            viewport={{ once: true }}
            className="text-4xl md:text-5xl font-serif font-bold mb-6"
          >
            See your own sales.
          </motion.h2>
          <motion.p
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.1 }}
            viewport={{ once: true }}
            className="text-ink-secondary text-lg mb-8"
          >
            Upload a sales file and see how your shop is doing.
          </motion.p>

          <motion.button
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.2 }}
            whileHover={{ y: -2 }}
            whileTap={{ scale: 0.98 }}
            viewport={{ once: true }}
            onClick={() => navigate(user ? "/analyze" : "/login")}
            className="px-8 py-4 bg-amber-700 hover:bg-amber-800 text-white font-semibold text-lg flex items-center gap-2 mx-auto transition-all"
          >
            Start Now
            <ArrowRight className="w-5 h-5" />
          </motion.button>
        </div>
      </section>

      {/* ─── FOOTER ─── */}
      <footer className="border-t border-line py-12 px-4 md:px-8">
        <div className="max-w-5xl mx-auto w-full">
          <div className="flex flex-col md:flex-row justify-between items-center gap-8 text-sm text-ink-secondary">
            <div>
              <div className="font-serif font-bold text-neutral-900 dark:text-white mb-1">AnalyzeAI</div>
              <div className="text-xs">Clear sales reports for small shops.</div>
            </div>
            <div className="flex gap-8">
              <a href="#" className="hover:text-neutral-900 dark:hover:text-white transition-colors">
                Docs
              </a>
              <a href="#" className="hover:text-neutral-900 dark:hover:text-white transition-colors">
                GitHub
              </a>
              <a href="#" className="hover:text-neutral-900 dark:hover:text-white transition-colors">
                Status
              </a>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
