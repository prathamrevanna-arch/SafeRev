import { test, expect } from "@playwright/test";
import { dirname, resolve } from "node:path";

for (const [width, height] of [
  [1440, 900],
  [390, 844],
]) {
  test("IFC office preview " + width, async ({ page }, info) => {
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
    ])
      await button(action).click();
    await button(/Import IFC/).scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("upload.png") });
    const choose = page.waitForEvent("filechooser");
    await button(/Import IFC/).click();
    const imported = page.waitForResponse((r) =>
      r.url().endsWith("/ifc/import"),
    );
    await (
      await choose
    ).setFiles(
      resolve(dirname(info.file), "../../fixtures/layouts/sample_office.ifc"),
    );
    const response = await imported;
    expect(response.status()).toBe(201);
    const { layout, warnings } = await response.json();
    expect(
      warnings.filter((s: string) => s.includes("Unknown swing")),
    ).toHaveLength(2);
    const writes: string[] = [];
    page.on("request", (r) => {
      if (r.method() === "POST") writes.push(new URL(r.url()).pathname);
    });
    const panel = page.locator("section.conditional").first();
    await expect(panel.getByText(/Unknown swings/)).toBeVisible();
    const preview = page.waitForResponse((r) =>
      r.url().endsWith("/conditional-repair"),
    );
    await panel.getByRole("button", { name: "Check Unknown Doors" }).click();
    const report = await (await preview).json();
    expect(report.request.plan).toEqual(layout);
    expect(report.request.additional).toHaveLength(3);
    for (const c of report.candidates) {
      expect(c.status, c.reason).not.toBe("NOT_VERIFIED");
      expect(c.cases).toHaveLength(16);
    }
    await expect(panel.getByText(/Missing swing direction/)).toHaveCount(2);
    await panel.evaluate((e) =>
      e.scrollIntoView({ block: "center", behavior: "instant" }),
    );
    await expect
      .poll(() => panel.evaluate((e) => e.scrollWidth - e.clientWidth))
      .toBeLessThanOrEqual(1);
    await page.screenshot({ path: info.outputPath("preview.png") });
    await panel.getByRole("button", { name: /Evidence.*Move 1/ }).click();
    const canvas = panel.locator("canvas");
    await expect(canvas).toBeVisible();
    await canvas.evaluate((e) =>
      e.scrollIntoView({ block: "center", behavior: "instant" }),
    );
    const box = await canvas.boundingBox();
    expect(box!.width).toBeGreaterThan(180);
    expect(box!.height).toBeGreaterThan(120);
    await canvas.dragTo(canvas, {
      sourcePosition: { x: 45, y: 70 },
      targetPosition: { x: 100, y: 100 },
    });
    await page.screenshot({ path: info.outputPath("evidence.png") });
    // The standard intake assessment posts /check and /study before preview.
    expect(
      writes.filter(
        (path) => !/^\/api\/v1\/(projects\/[^/]+\/check|study)$/.test(path),
      ),
    ).toEqual(["/api/v1/conditional-repair", "/api/v1/conditional-repair"]);
    expect(errors).toEqual([]);
    console.log(width, box, errors);
  });
}
