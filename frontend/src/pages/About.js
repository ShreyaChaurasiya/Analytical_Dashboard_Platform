import { Link } from "react-router-dom";

const platformResources = [
  {
    title: "Platform overview",
    description: "Learn how datasets, analysis, quality checks, and reports work together.",
    href: "/",
  },
  {
    title: "Public data examples",
    description: "Explore source-linked examples and charts without an account.",
    href: "/public-examples",
  },
  {
    title: "Account access",
    description: "Register for the platform or recover access from the sign-in page.",
    href: "/login",
  },
];

function About() {
  return (
    <div className="about-page">
      <section className="about-hero">
        <div className="about-hero-copy">
          <p className="about-eyebrow">ABOUT THE PLATFORM</p>
          <h1>Make analysis easier to understand.</h1>
          <p className="about-lead">
            Analytical Dashboard Platform helps teams prepare datasets, inspect data quality,
            explore findings, and present results with the context people need to trust them.
          </p>
          <div className="about-actions">
            <Link className="about-button about-button-primary" to="/register">Get started</Link>
          </div>
        </div>
        <div className="about-hero-panel" aria-label="Platform workflow">
          <p className="about-panel-kicker">A connected workflow</p>
          <h2>From source file to clear result</h2>
          <div className="about-workflow-list">
            <div>
              <span className="about-workflow-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                  <path d="M14 2v6h6M12 18v-6m-3 3 3-3 3 3" />
                </svg>
              </span>
              <strong>Prepare</strong>
              <p>Upload a structured dataset and review its shape.</p>
            </div>
            <div>
              <span className="about-workflow-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <rect x="4" y="4" width="16" height="18" rx="2" />
                  <path d="M9 4V2h6v2m-7 7 2 2 4-4m-6 7h8" />
                </svg>
              </span>
              <strong>Check</strong>
              <p>Identify missing values, inconsistencies, and quality notes.</p>
            </div>
            <div>
              <span className="about-workflow-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                  <path d="M14 2v6h6m-11 5h6m-6 4h6" />
                </svg>
              </span>
              <strong>Present</strong>
              <p>Turn the result into a dashboard or report with source context.</p>
            </div>
          </div>
        </div>
      </section>

      <section className="about-section about-context-grid">
        <div>
          <p className="about-eyebrow">OUR CONTEXT</p>
          <h2>Built around responsible use of data</h2>
        </div>
        <div className="about-section-copy">
          <p>
            The platform is designed as an analytical workspace for clear, traceable communication.
            It encourages users to record the source, period, units, assumptions, and limitations
            behind a result instead of presenting an unexplained chart.
          </p>
          <p>
            This project uses C-DAC, Delhi as its institutional context. C-DAC is a premier
            research and development organisation of the Ministry of Electronics and Information
            Technology (MeitY), working in information technology, electronics, and associated areas.
          </p>
        </div>
      </section>

      <section className="about-section about-analysis-stages">
        <div className="about-section-heading">
          <p className="about-eyebrow">WHAT WE SUPPORT</p>
          <h2>Useful at every stage of an analysis</h2>
        </div>
        <div className="about-feature-grid">
          <article><span className="about-feature-number">01</span><h3>Prepare a dataset</h3><p>Bring a CSV or TSV file into one workspace and review columns, row counts, and sample values.</p></article>
          <article><span className="about-feature-number">02</span><h3>Review quality</h3><p>Capture completeness and data-quality observations before interpreting patterns or comparing groups.</p></article>
          <article><span className="about-feature-number">03</span><h3>Explain findings</h3><p>Keep summaries, reports, source notes, and the underlying data connected for future readers.</p></article>
        </div>
      </section>

      <section className="about-section about-principles">
        <div className="about-section-heading">
          <p className="about-eyebrow">DESIGN PRINCIPLES</p>
          <h2>Clarity is part of the result</h2>
        </div>
        <div className="about-principle-list">
          <div><strong>Source-first</strong><p>Record where the data came from and what period it covers.</p></div>
          <div><strong>Accessible by default</strong><p>Use readable layouts, clear labels, keyboard-friendly controls, and meaningful content structure.</p></div>
          <div><strong>Honest interpretation</strong><p>Show units, baselines, limitations, and enough context to avoid misleading conclusions.</p></div>
        </div>
      </section>

      <section className="about-section about-official">
        <div className="about-section-heading">
          <p className="about-eyebrow">PLATFORM RESOURCES</p>
          <h2>Explore the platform</h2>
          <p>Find practical starting points for public data, account access, and the ADP workspace.</p>
        </div>
        <div className="about-reference-grid">
          {platformResources.map((item) => (
            <Link key={item.title} className="about-reference-card" to={item.href}>
              <strong>{item.title}</strong>
              <span>{item.description}</span>
              <em>Explore resource →</em>
            </Link>
          ))}
        </div>
      </section>

    </div>
  );
}

export default About;
