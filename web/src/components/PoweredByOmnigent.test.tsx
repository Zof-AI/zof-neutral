import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { PoweredByOmnigent } from "./PoweredByOmnigent";

afterEach(cleanup);

describe("PoweredByOmnigent", () => {
  it("credits Omnigent with Otto, not the Zof mark", () => {
    render(<PoweredByOmnigent />);
    const credit = screen.getByTestId("powered-by-omnigent");
    const otto = within(credit).getByRole("img", { name: "Omnigent" });
    expect(otto.querySelectorAll("g.otto-pupil")).toHaveLength(2);
    expect(within(credit).queryByRole("img", { name: "Zof" })).toBeNull();
  });
});
