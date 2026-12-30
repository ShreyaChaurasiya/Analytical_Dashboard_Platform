import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { apiRequest } from "../api/client";
import Upload from "./Upload";

jest.mock("../api/client", () => ({
    apiRequest: jest.fn(),
}));

test("rejects non-streamable files above the analysis size limit", () => {
    render(
        <MemoryRouter initialEntries={["/upload"]}>
            <Upload />
        </MemoryRouter>,
    );

    const oversizedWorkbook = new File(
        ["x".repeat(8 * 1024 * 1024 + 1)],
        "large.xlsx",
        { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
    );
    fireEvent.change(screen.getByLabelText(/Select multiple data files/), {
        target: { files: [oversizedWorkbook] },
    });

    expect(screen.getByText(/large\.xlsx \(over 8 MB/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload datasets" })).toBeDisabled();
    expect(apiRequest).not.toHaveBeenCalled();
});
