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
  await expect(page.locator(".study .study-loss")).toContainText(
    /\d+ previously covered/,
  );
  await expect(page.locator(".study .sr-label.start")).toHaveCount(2);
  await button(/Extinguisher reach/).click();
  await expect(
    page.getByText("No extinguisher data in this plan"),
  ).toBeVisible();
  await button(/Test with zero units/).click();
  await button(/Try suggested extinguisher/).click();
  await expect(
    page.locator(".study .sr-label").filter({ hasText: "EXT 1" }).first(),
  ).toBeVisible();
  await button(/Ceiling gaps/).click();
  await expect(page.getByText("No sprinkler data in this plan")).toBeVisible();
  await button(/Test with zero units/).click();
  await button(/Try suggested sprinkler/).click();
  await expect(
    page.locator(".study .sr-label").filter({ hasText: "H 1" }),
  ).toBeVisible();
  await expect(page.locator(".study .study-readout.active")).toContainText(
    /uncovered/,
  );
  await button(/Save study as revision/).click();
  await expect(
    page.getByText(/Saved and checked a new revision/),
  ).toBeVisible();
  expect(errors).toEqual([]);
});
test("same start, blocked corridor, equipment checks and interactive repairs", async ({
  page,
}, info) => {
  const button = (name: RegExp) => page.getByRole("button", { name }).first();
  const current = page.locator(".study-readout.active");
  const shot = async (name: string) =>
    page
      .locator(".study-page")
      .screenshot({ path: info.outputPath(name + ".png") });
  await page.goto("/?demo=routes");
  await expect(current).toContainText("No route from Room 1");
  await expect(page.locator(".sr-label.fault")).toContainText("Start");
  await expect(page.locator(".sr-label.start")).toHaveCount(1);
  await shot("blocked");
  await button(/Move cabinet back/).click();
  await expect(current).toContainText("EXIT-01");
  await expect(current).toContainText("0 unreachable");
  await expect(page.locator(".sr-label.start")).toHaveCount(2);
  await shot("open");
  await button(/Block corridor again/).click();
  await expect(current).toContainText("234 unreachable");
  await button(/Extinguisher reach/).click();
  await expect(current).toContainText("No route from Room 1");
  await expect(page.locator(".study-readout").first()).toContainText("EXT 1");
  await shot("access");
  await button(/Try suggested extinguisher/).click();
  await expect(current).toContainText("EXT 2");
  await button(/Ceiling gaps/).click();
  await expect(current).toContainText("26 of");
  await shot("gap");
  await button(/Restore missing sprinkler/).click();
  await expect(current).toContainText("0 of");
  await expect(current).toContainText("0 warnings");
  await button(/Reset example/).click();
  await expect(current).toContainText("No route from Room 1");
  await button(/Use farthest point/).click();
  await expect(current).toContainText("Room 2");
  await button(/^Top$/).click();
  const frame = page.locator(".study .sr-frame").last();
  const size = await frame.boundingBox();
  await frame.click({
    position: { x: size!.width * 0.5, y: size!.height * 0.5 },
  });
  await expect(current).toContainText("No route from Main corridor");
});
