import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { apiRequest } from "../api/client";
import Login from "./Login";

jest.mock("../api/client", () => ({
    apiRequest: jest.fn(),
}));

test("refreshes the one-use CAPTCHA after a rejected login", async () => {
    let captchaCount = 0;
    apiRequest.mockImplementation((path) => {
        if (path === "/api/auth/captcha") {
            captchaCount += 1;
            return Promise.resolve({
                captcha_token: `captcha-token-${captchaCount}`,
                image: "data:image/png;base64,test",
            });
        }
        if (path === "/api/auth/login") {
            return Promise.reject(Object.assign(
                new Error("The CAPTCHA code is invalid or has expired."),
                { status: 400 },
            ));
        }
        throw new Error(`Unexpected request: ${path}`);
    });

    render(
        <MemoryRouter>
            <Login />
        </MemoryRouter>,
    );

    await screen.findByRole("img", { name: "CAPTCHA code" });
    fireEvent.change(screen.getByLabelText("Username or Email"), {
        target: { value: "analyst" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
        target: { value: "example-password" },
    });
    fireEvent.change(screen.getByLabelText("CAPTCHA code"), {
        target: { value: "ABC234" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
        "The CAPTCHA code is invalid or has expired.",
    );
    await waitFor(() => expect(captchaCount).toBe(2));
    expect(screen.getByLabelText("CAPTCHA code")).toHaveValue("");
});
