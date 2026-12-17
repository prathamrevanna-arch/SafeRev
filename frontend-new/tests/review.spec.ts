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
  await page.locator(".study summary").click();
  await button(/Run 3D study/).click();
  await expect(page.getByText(/[1-9]\d* previously covered/)).toBeVisible();
  await page
    .locator(".study .sr-viewer")
    .screenshot({ path: info.outputPath("routes.png") });
  await page.locator(".study").getByLabel("Extinguishers").selectOption("none");
  await page.locator(".study").getByLabel("Sprinklers").selectOption("none");
  await button(/Run 3D study/).click();
  await expect(page.getByText(/samples outside limit/)).toBeVisible();
  await button(/Try addition/).click();
  await button(/Run 3D study/).click();
  await expect(page.getByText(/samples outside limit/)).toBeVisible();
  await page
    .locator(".study .sr-viewer")
    .screenshot({ path: info.outputPath("study.png") });
  await button(/Extinguisher reach/).click();
  await button(/Try addition/).click();
  await button(/Run 3D study/).click();
  await expect(page.getByText(/samples outside limit/)).toBeVisible();
  await expect(
    page.locator(".study .sr-label").filter({ hasText: "EXT 1" }),
  ).toBeVisible();
  await expect(
    page.locator(".study .sr-label").filter({ hasText: "H 1" }),
  ).toBeVisible();
  await page
    .locator(".study .sr-viewer")
    .screenshot({ path: info.outputPath("equipment.png") });
  await button(/Save study as revision/).click();
  await expect(
    page.getByText(/Saved and checked a new revision/),
  ).toBeVisible();
  expect(errors).toEqual([]);
});
