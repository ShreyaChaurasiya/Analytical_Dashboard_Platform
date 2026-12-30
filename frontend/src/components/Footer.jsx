import { Link } from "react-router-dom";

function Footer({ variant }) {
    const year = new Date().getFullYear();

    return (
        <footer className={`site-footer site-footer-${variant}`}>
            {variant !== "login" && (
                <div className="site-footer-grid">
                    <div className="site-footer-column site-footer-about">
                        <Link to="/" className="site-footer-title">Analytical Dashboard Platform</Link>
                        <p>Upload a dataset and get cleaned data, interactive dashboards and downloadable reports.</p>
                        <address>Centre for Development of Advanced Computing (C-DAC), Delhi</address>
                    </div>

                    <nav className="site-footer-column" aria-label="Explore links">
                        <h2>Explore</h2>
                        <Link to="/">Home</Link>
                        <Link to="/about">About</Link>
                        <Link to="/public-examples">Public Data</Link>
                    </nav>

                    <nav className="site-footer-column" aria-label="Resources">
                        <h2>Resources</h2>
                        <Link to="/public-examples">Templates</Link>
                        <Link to="/dashboard">Download dashboard</Link>
                    </nav>

                    <nav className="site-footer-column" aria-label="Help and support">
                        <h2>Help &amp; support</h2>
                        <Link to="/#home-help">FAQ</Link>
                    </nav>

                    <div className="site-footer-column site-footer-contact">
                        <h2>Contact</h2>
                        <address>
                            C-DAC, Delhi<br />
                            support@example.com<br />
                            +91 11 0000 0000<br />
                            Mon–Fri, 9:00 AM–5:30 PM
                        </address>
                    </div>
                </div>
            )}

            <div className="site-footer-bottom">
                <span>© {year} Analytical Dashboard Platform, C-DAC. All rights reserved.</span>
                <nav className="site-footer-legal" aria-label="Legal links">
                    {variant !== "login" && <strong>Legal:</strong>}
                    <Link to="/about">Privacy policy</Link>
                    <Link to="/about">Terms &amp; conditions</Link>
                    <Link to="/about">Cookie policy</Link>
                    <Link to="/about">Security</Link>
                    <Link to="/about">Accessibility statement</Link>
                </nav>
            </div>
        </footer>
    );
}

export default Footer;
