import { useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";

function PrimarySidebar({
    includeSettings = true,
    includeSettingsCategories = false,
    includeMainNavigation = true,
    includeDashboardActions = false,
    onUpload,
}) {
    const [isOpen, setIsOpen] = useState(true);
    const navigate = useNavigate();
    const links = includeDashboardActions
        ? [
            { label: "Upload dataset", to: "/upload" },
            { label: "Download report", to: "/reports" },
            { label: "Settings", to: "/settings" },
        ]
        : [
            { label: "Home", to: "/", end: true },
            { label: "Dashboard", to: "/dashboard" },
            { label: "Upload dataset", to: "/upload" },
            { label: "Datasets", to: "/datasets" },
            { label: "Quality checks", to: "/quality" },
            { label: "Reports", to: "/reports" },
            { label: "About", to: "/about" },
            ...(includeSettings ? [{ label: "Settings", to: "/settings" }] : []),
        ];

    const handleLogout = () => {
        try {
            for (const key of ["adp-authenticated", "adp-access-token", "adp-refresh-token"]) {
                window.localStorage.removeItem(key);
            }
        } catch { /* Continue to the login page if browser storage is unavailable. */ }
        window.dispatchEvent(new Event("adp-auth-changed"));
        navigate("/login", { replace: true });
    };

    return (
        <>
            <aside className={`workspace-sidebar site-primary-sidebar${isOpen ? "" : " is-collapsed"}`} aria-label="Main sidebar" aria-hidden={!isOpen}>
                {(includeMainNavigation || includeSettingsCategories) && (
                    <div className="workspace-sidebar-header">
                        <button
                            className="workspace-hide-control"
                            type="button"
                            aria-label="Hide workspace"
                            aria-expanded={isOpen}
                            onClick={() => setIsOpen(false)}
                        >
                            ☰
                        </button>
                    </div>
                )}
                {includeMainNavigation && (
                    <nav className="site-primary-nav" aria-label="Workspace navigation">
                        {links.map((link) => (
                            link.to === "/upload" && includeDashboardActions ? <button key={link.label} className="workspace-nav-link workspace-nav-button" type="button" onClick={onUpload}>{link.label}</button> : <NavLink
                                key={link.label}
                                to={link.to}
                                end={link.end}
                                className={({ isActive }) => `workspace-nav-link${isActive ? " active" : ""}`}
                            >
                                {link.label}
                            </NavLink>
                        ))}
                        {includeDashboardActions && <button className="workspace-nav-link workspace-nav-button" type="button" onClick={handleLogout}>Logout</button>}
                    </nav>
                )}
                {includeSettingsCategories && (
                    <>
                        <div className="workspace-sidebar-divider" />
                        <nav className="site-primary-nav" aria-label="Settings categories">
                            <a className="workspace-nav-link" href="#settings-account">Account</a>
                            <a className="workspace-nav-link" href="#settings-security">Security</a>
                            <a className="workspace-nav-link" href="#settings-privacy">Privacy &amp; data</a>
                            <a className="workspace-nav-link" href="#settings-display">Display &amp; accessibility</a>
                            <a className="workspace-nav-link" href="#settings-preferences">Home preferences</a>
                        </nav>
                    </>
                )}
            </aside>
            {!isOpen && (
                <button
                    className="workspace-show-control site-primary-show-control"
                    type="button"
                    aria-label="Show workspace"
                    onClick={() => setIsOpen(true)}
                >
                    ☰
                </button>
            )}
        </>
    );
}

export default PrimarySidebar;
