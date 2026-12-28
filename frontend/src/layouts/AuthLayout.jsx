import { Outlet, useLocation } from "react-router-dom";
import Header from "../components/Header";
import Footer from "../components/Footer";
import ScrollToTop from "../components/ScrollToTop";

function AuthLayout() {
    const { pathname } = useLocation();
    const isRegistration = pathname === "/register" || pathname === "/registration";

    return (
        <div className={`layout auth-layout${isRegistration ? " registration-layout" : ""}`}>
            <ScrollToTop />
            <Header variant="auth" />
            <div className="site-content-shell">
                <main id="main-content" className="layout-content"><Outlet /></main>
            </div>
            <Footer variant="auth" />
        </div>
    );
}
export default AuthLayout;
