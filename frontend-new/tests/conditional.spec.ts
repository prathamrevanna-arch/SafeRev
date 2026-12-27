import { test, expect } from "@playwright/test";

for (const [width, height] of [
  [1440, 900],
  [390, 844],
]) {
  test("conditional preview " + width, async ({ page }, info) => {
    await page.setViewportSize({ width, height });
    const errors: string[] = [];
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("pageerror", (e) => errors.push(e.message));
    const button = (name: RegExp) => page.getByRole("button", { name }).first();
    await page.goto("/");
    for (const action of [
      /Choose or create a project/,
      /Create a new project/,
      /Create and continue/,
      /Add a plan/,
      /A \/ B revision/,
      /Create sample project/,
    ])
      await button(action).click();
    await page.getByText(/Placement preferences/).click();
    await page.getByLabel("Allowed room").selectOption("ROOM-02");
    await page.getByLabel("Ask Agnes to choose").uncheck();
    await button(/Find checked placements/).click();
    const panel = page.locator("details.conditional");
    await panel.locator("summary").click();
    await button(/Try D2 example/).click();
    await expect(panel.getByText("PASSES ALL TESTED")).toBeVisible();
    await expect(panel.getByText("DEPENDS ON ANSWER")).toBeVisible();
    await expect(panel.getByText("REJECTED", { exact: true })).toBeVisible();
    await expect(panel.getByText(/8 inspections run, 0 reused/)).toBeVisible();
    await button(/Evidence.*Spot B/).click();
    await expect(panel.getByText(/D2 swing intersects Cabinet/)).toBeVisible();
    const canvas = panel.locator("canvas");
    await expect(canvas).toBeVisible();
    await canvas.scrollIntoViewIfNeeded();
    const box = await canvas.boundingBox();
    expect(box!.width).toBeGreaterThan(180);
    expect(box!.height).toBeGreaterThan(120);
    await canvas.dragTo(canvas, {
      sourcePosition: { x: 45, y: 70 },
      targetPosition: { x: 100, y: 100 },
    });
    await panel.getByRole("button", { name: /right swing/ }).click();
    await expect(
      panel.getByRole("button", { name: /right swing/ }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect
      .poll(() => panel.evaluate((e) => e.scrollWidth - e.clientWidth))
      .toBeLessThanOrEqual(1);
    await canvas.evaluate((e) =>
      e.scrollIntoView({ block: "center", behavior: "instant" }),
    );
    await expect(panel.locator(".sr-label").first()).toBeVisible();
    await page.screenshot({ path: info.outputPath("drawing.png") });
    await panel
      .locator(":scope > summary")
      .evaluate((e) =>
        e.scrollIntoView({ block: "start", behavior: "instant" }),
      );
    await page.evaluate(() =>
      window.scrollBy({ top: -85, behavior: "instant" }),
    );
    await page.screenshot({ path: info.outputPath("paired.png") });
    await panel.getByRole("button", { name: "Left", exact: true }).click();
    await expect(panel.getByText(/Confirmed left swing/)).toBeVisible();
    await panel.getByRole("button", { name: "I don't know" }).click();
    await expect(panel.getByText(/Missing swing direction/)).toBeVisible();
    await expect(panel.getByText("DEPENDS ON ANSWER")).toBeVisible();
    await button(/Try two doors/).click();
    await expect(panel.getByText(/Interacting details/)).toBeVisible();
    await expect(panel.getByText(/D2 right, D3 left/).first()).toBeVisible();
    await expect(panel.getByText(/Check Door D2 first/)).toBeVisible();
    await panel
      .getByText(/Interacting details/)
      .evaluate((e) =>
        e.scrollIntoView({ block: "center", behavior: "instant" }),
      );
    await page.screenshot({ path: info.outputPath("joint.png") });
    expect(
      await panel.evaluate((e) => e.scrollWidth - e.clientWidth),
    ).toBeLessThanOrEqual(1);
    await panel.getByRole("button", { name: "Right", exact: true }).click();
    await expect(panel.getByText(/Stale evidence/)).toBeVisible();
    await expect(panel.getByText(/Interacting details/)).toHaveCount(0);
    await expect(panel.getByText(/Check Door D3 first/)).toBeVisible();
    await panel.getByRole("button", { name: "Left", exact: true }).click();
    await expect(panel.getByText("PASSES ALL TESTED")).toBeVisible();
    expect(errors).toEqual([]);
    console.log({ width, height, errors, canvas: box });
  });
}
