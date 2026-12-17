import { Link } from "react-router-dom";
import { RainfallChart, topicCards } from "./Home";

function PublicExamples() {
    return (
        <main className="public-examples-page">
            <header className="public-examples-header">
                <div>
                    <p className="home-section-kicker">EXPLORE A REAL EXAMPLE</p>
                    <h1>Public data examples</h1>
                    <p>Explore charts, summary values, source information, and underlying tables.</p>
                </div>
            </header>
            <section className="public-rainfall-feature" aria-labelledby="public-rainfall-heading">
                <div>
                    <p className="home-section-kicker">EXPLORE A REAL EXAMPLE</p>
                    <h2 id="public-rainfall-heading">India rainfall</h2>
                    <p>Monthly observed and normal rainfall · South-West monsoon 2015</p>
                </div>
                <div className="public-rainfall-chart">
                    <RainfallChart type="rain-monthly" />
                </div>
                <Link className="public-rainfall-link" to="/public-data/rainfall">View India rainfall example <span aria-hidden="true">→</span></Link>
            </section>
            <section className="public-guides" aria-labelledby="public-guides-heading">
                <div className="public-guides-heading">
                    <p className="home-section-kicker">GOOD ANALYSIS PRACTICE</p>
                    <h2 id="public-guides-heading">Using Public Data Responsibly</h2>
                </div>
                <div className="public-guides-grid">
                    <article><span>VERIFY</span><h3>Check the source and period</h3><p>Confirm who published the data, which dates and locations it covers, and when it was last updated.</p></article>
                    <article><span>COMPARE</span><h3>Use matching measures</h3><p>Compare like with like. Keep units, geographic scope and time intervals consistent across the chart.</p></article>
                    <article><span>EXPLAIN</span><h3>Show values behind the trend</h3><p>Pair a chart with the underlying table, define the baseline and state what the data cannot tell you.</p></article>
                </div>
            </section>
            <div className="public-examples-grid">
                {topicCards.map((card) => (
                    <article className="public-example-card" key={card.key}>
                        <span>{card.category}</span>
                        <h2>{card.title}</h2>
                        <p>{card.measures}</p>
                        <p>{card.example}</p>
                        <Link to={`/public-data/${card.key}`}>Explore a real example <span aria-hidden="true">→</span></Link>
                    </article>
                ))}
            </div>
        </main>
    );
}

export default PublicExamples;
