import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { AnimatedOmnigentPanel } from "./AnimatedOmnigentPanel";

afterEach(cleanup);

describe("AnimatedOmnigentPanel", () => {
  it("shows the Zof mascot when no operator logo is given", () => {
    render(<AnimatedOmnigentPanel />);
    const region = screen.getByRole("region", { name: "Omnigent onboarding" });
    const mark = screen.getByRole("img", { name: "Zof" });
    expect(region).toContainElement(mark);
    expect(mark).toHaveClass("omnigent-panel-logo");
    expect(screen.queryByAltText("Omnigent")).toBeNull();
  });

  it("shows the operator logo instead of the mascot", () => {
    render(<AnimatedOmnigentPanel branding={{ name: "Acme", logo: <span>acme logo</span> }} />);
    expect(screen.getByText("acme logo")).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: "Zof" })).toBeNull();
  });
});
