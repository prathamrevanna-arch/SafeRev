import { test, expect } from "@playwright/test";
import { appendFileSync } from "node:fs";
import { readFile } from "node:fs/promises";

test("revision review, constrained repair, adoption, export and reopen", async ({
  page,
}, info) => {
  const errors: string[] = [];
  page.on("response", (res) => {
    if (res.url().includes("/api/"))
      appendFileSync(
        info.outputPath("status.log"),
        res.status() + " " + res.url() + "\n",
      );
  });
  page.on("pageerror", (e) => errors.push(e.message));
  const button = (name: RegExp) => page.getByRole("button", { name }).first();
  await page.goto("/");
  await button(/Choose or create a project/).click();
  await button(/Create a new project/).click();
  await button(/Create and continue/).click();
  await button(/Add a plan/).click();
  await button(/A \/ B revision/).click();
  await button(/Create sample project/).click();
  await expect(page.locator(".sr-frame canvas")).toHaveCount(2);
  await expect(page.locator(".sr-label.fault").first()).toBeVisible();
  await expect(page.locator(".finding-card")).toHaveCount(13);
  await button(/Compare plans and run checks/).click();
  await expect(button(/Compare plans and run checks/)).toBeEnabled();
  await expect(page.locator(".finding-card")).toHaveCount(13);
  await button(/Locate in 3D/).click();
  await page
    .locator(".workspace-grid")
    .screenshot({ path: info.outputPath("review.png") });
  await page.getByText(/Placement preferences/).click();
  await page.getByLabel("Allowed room").selectOption("ROOM-02");
  await page.getByLabel("Ask Agnes to choose").uncheck();
  await button(/Find checked placements/).click();
  await expect(
    page.getByText("Target resolved on the candidate"),
  ).toBeVisible();
  await button(/Option 2/).click();
  await page.locator("#reviewer-note").fill("Confirmed east room");
  await button(/Approve and apply/).click();
  await expect(page.getByText(/Applied to a new version/)).toBeVisible();
  await expect(page.locator(".state-fail")).toHaveCount(0);
  const download = page.waitForEvent("download");
  await button(/Download project history/).click();
  expect(await readFile(await (await download).path(), "utf8")).toContain(
    "Confirmed east room",
  );
  await page.reload();
  await button(/Choose or create a project/).click();
  await page.locator(".project-row").first().click();
  await expect(page.locator(".finding-card")).toHaveCount(13);
  await expect(page.locator(".state-fail")).toHaveCount(0);
  await page.getByLabel("Current plan B").selectOption({ index: 0 });
  await expect(page.locator(".finding-card")).toHaveCount(0);
  await button(/Compare plans and run checks/).click();
  await expect(page.locator(".state-fail")).toHaveCount(3);
  const evidence = page.waitForEvent("download");
  await button(/Download review evidence/).click();
  const snapshot = JSON.parse(
    await readFile(await (await evidence).path(), "utf8"),
  );
  expect(snapshot.revisions.length).toBeGreaterThanOrEqual(3);
  expect(snapshot.revisions[0].layout.elements.length).toBeGreaterThan(0);
  await button(/^Exit routes/).click();
  await expect(page.locator(".sr-label.start")).toHaveCount(2);
  await button(/^Extinguishers/).click();
  await expect(page.locator(".planning-note")).toContainText(
    "No extinguisher data",
  );
  await expect(page.locator(".placement-list button").first()).toBeVisible();
  await button(/^Try all|^Try this location/).click();
  await expect(page.locator(".inventory-state")).toHaveText(
    "All sampled points covered",
  );
  await button(/^Sprinklers/).click();
  await expect(page.locator(".sr-frame[data-roof=true]")).toHaveCount(2);
  await expect(page.locator(".placement-list button")).toHaveCount(10);
  await page
    .locator(".workspace-grid")
    .screenshot({ path: info.outputPath("roof.png") });
  await button(/^Try all/).click();
  await expect(page.locator(".inventory-state")).toHaveText(
    "All sampled points covered",
  );
  await button(/Save as new revision/).click();
  await expect(
    page.getByText(/Saved and checked a new revision/),
  ).toBeVisible();
  await expect(
    page.locator(".sr-label").filter({ hasText: "H 1" }).first(),
  ).toBeVisible();
  expect(errors).toEqual([]);
});
test("one workspace, independent cameras and example equipment", async ({
  page,
}, info) => {
  const btn = (name: RegExp) => page.getByRole("button", { name }).first();
  await page.goto("/");
  await btn(/Try an example plan/).click();
  await expect(page.locator(".sr-frame canvas")).toHaveCount(2);
  await expect(page.locator(".state-fail").first()).toBeVisible();
  await expect(page.locator(".sr-label.fault").first()).toBeVisible();
  await expect(btn(/Sprinklers/)).toContainText("+1");
  const a = page.locator(".sr-frame").first(),
    b = page.locator(".sr-frame").last();
  await page
    .locator(".workspace-grid")
    .screenshot({ path: info.outputPath("faults.png") });
  const imgB = await b.screenshot(),
    imgA = await a.screenshot();
  const bounds = await a.boundingBox();
  const x = bounds!.x + bounds!.width * 0.5,
    y = bounds!.y + bounds!.height * 0.5;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 110, y + 26, { steps: 6 });
  await page.mouse.up();
  await expect(page.getByLabel("Camera controls for")).toHaveValue("A");
  expect(imgA.equals(await a.screenshot())).toBe(false);
  expect(imgB.equals(await b.screenshot())).toBe(true);
  await btn(/^Fit 3D/).click();
  await btn(/^Extinguishers/).click();
  await expect(page.locator(".placement-list button")).toHaveCount(1);
  await page
    .locator(".workspace-grid")
    .screenshot({ path: info.outputPath("ext.png") });
  await btn(/^Try this location/).click();
  await expect(page.locator(".inventory-state")).toHaveText(
    "All sampled points covered",
  );
  await btn(/^Sprinklers/).click();
  await expect(page.locator(".placement-list button")).toHaveCount(1);
  await page
    .locator(".workspace-grid")
    .screenshot({ path: info.outputPath("example.png") });
  await btn(/^Try this location/).click();
  await expect(page.locator(".inventory-state")).toHaveText(
    "All sampled points covered",
  );
  await btn(/^Plan faults/).click();
  await expect(page.locator(".finding-card").first()).toBeVisible();
  await expect(page.locator(".sr-frame[data-roof=true]")).toHaveCount(0);
});
