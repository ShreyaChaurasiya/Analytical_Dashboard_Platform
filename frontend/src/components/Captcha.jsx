import { useEffect, useState } from "react";
import { apiRequest } from "../api/client";

function Captcha({ code, onCodeChange, onTokenChange }) {
    const [image, setImage] = useState("");
    const [isLoading, setIsLoading] = useState(true);
    const [loadError, setLoadError] = useState("");

    async function loadCaptcha() {
        setIsLoading(true);
        setLoadError("");
        setImage("");
        onTokenChange("");
        onCodeChange("");
        try {
            const result = await apiRequest("/api/auth/captcha");
            if (!result.captcha_token || !result.image) {
                throw new Error("The CAPTCHA service returned an incomplete challenge.");
            }
            setImage(result.image);
            onTokenChange(result.captcha_token);
        } catch (error) {
            setLoadError(error.message || "Could not load CAPTCHA.");
        } finally {
            setIsLoading(false);
        }
    }

    useEffect(() => {
        loadCaptcha();
        // The CAPTCHA is intentionally loaded once when the form opens.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    return (
        <div className="captcha-field">
            <span className="captcha-label">Security check</span>
            <div className="captcha-row" aria-busy={isLoading}>
                {image ? <img src={image} alt="CAPTCHA code" className="captcha-image" /> : <span className="captcha-placeholder">{isLoading ? "Loading…" : "Unavailable"}</span>}
                <button className="captcha-refresh" type="button" onClick={loadCaptcha} disabled={isLoading} aria-label="Get a new CAPTCHA code">↻</button>
            </div>
            <input
                type="text"
                value={code}
                onChange={(event) => onCodeChange(event.target.value.toUpperCase().replace(/[^A-HJ-NP-Z2-9]/g, "").slice(0, 6))}
                placeholder="Enter the code above"
                autoComplete="off"
                maxLength={6}
                minLength={6}
                pattern="[A-HJ-NP-Z2-9]{6}"
                required
                disabled={isLoading || !image}
                aria-label="CAPTCHA code"
            />
            {loadError && <small className="captcha-error">{loadError}</small>}
        </div>
    );
}

export default Captcha;
