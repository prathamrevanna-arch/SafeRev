import { earlier, current } from "../src/StudyDemo";
import { test, expect, type Page } from "@playwright/test";
import { resolve, dirname } from "node:path";
import { appendFileSync } from "node:fs";
import { readFile } from "node:fs/promises";

async function choosePlanTool(page: Page, name: RegExp) {
  await page.locator(".stage-tool-picker > summary").click();
  const menu = page.getByRole("group", { name: "Plan views" });
  await menu.getByRole("button", { name }).click();
  await expect(menu).toBeHidden();
}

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
  const stage = page.getByRole("region", { name: "3D plan drawing" });
  const results = page.getByRole("complementary", {
    name: "Review findings and changes",
  });
  const stageBox = await stage.boundingBox(),
    resultBox = await results.boundingBox();
  expect(stageBox?.width).toBeGreaterThan(1150);
  expect(resultBox!.y).toBeGreaterThanOrEqual(stageBox!.y + stageBox!.height);
  await expect(page.getByRole("group", { name: "Plan views" })).toBeHidden();

  await expect(page.locator(".sr-label.fault").first()).toBeVisible();
  await expect(page.locator(".finding-card")).toHaveCount(13);
  await button(/Compare plans and run checks/).click();
  await expect(button(/Compare plans and run checks/)).toBeEnabled();
  await expect(page.locator(".finding-card")).toHaveCount(13);
  await button(/Locate in 3D/).click();
  await page
    .locator(".review-stage")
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
  await page.getByText("Plan versions", { exact: true }).click();
  await page.getByLabel("Current plan B").selectOption({ index: 0 });
  await page.getByText("Plan versions", { exact: true }).click();
  await expect(page.locator(".finding-card")).toHaveCount(0);
  await button(/Compare plans and run checks/).click();
  await expect(page.locator(".state-fail")).toHaveCount(3);
  await page.getByText("Export a copy", { exact: true }).click();
  const evidence = page.waitForEvent("download");
  await button(/Download review evidence/).click();
  const snapshot = JSON.parse(
    await readFile(await (await evidence).path(), "utf8"),
  );
  expect(snapshot.revisions.length).toBeGreaterThanOrEqual(3);
  expect(snapshot.revisions[0].layout.elements.length).toBeGreaterThan(0);
  await choosePlanTool(page, /^Exit routes/);
  await expect(page.locator(".sr-label.start")).toHaveCount(2);
  await choosePlanTool(page, /^Extinguishers/);
  await expect(page.locator(".planning-note")).toContainText(
    "No extinguisher data",
  );
  await expect(page.locator(".placement-list button").first()).toBeVisible();
  await button(/^Try all|^Try this location/).click();
  await expect(page.locator(".inventory-state")).toHaveText(
    "All sampled points covered",
  );
  await choosePlanTool(page, /^Sprinklers/);
  await expect(page.locator(".sr-frame[data-roof=true]")).toHaveCount(2);
  await expect(page.locator(".placement-list button")).toHaveCount(10);
  await page
    .locator(".review-stage")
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
  await expect(page.getByText(/Try an example plan/)).toHaveCount(0);
  await btn(/Choose or create a project/).click();
  await expect(page.getByText(/Try an example plan/)).toHaveCount(0);
  await btn(/Create a new project/).click();
  await btn(/Create and continue/).click();
  await btn(/Add a plan/).click();
  await btn(/A \/ B revision/).click();
  await btn(/SafeRev JSON/).click();
  for (const [index, plan] of [earlier, current].entries()) {
    await page
      .locator('input[type="file"]')
      .nth(index)
      .setInputFiles({
        name: "test" + index + ".json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(plan)),
      });
  }
  await btn(/Save plans and run review/).click();
  await expect(page.locator(".sr-frame canvas")).toHaveCount(2);
  await expect(page.locator(".state-fail").first()).toBeVisible();
  await expect(page.locator(".sr-label.fault").first()).toBeVisible();
  const picker = page.locator(".stage-tool-picker > summary");
  await picker.click();
  await expect(
    page
      .getByRole("group", { name: "Plan views" })
      .getByRole("button", { name: /Sprinklers/ }),
  ).toContainText("+1");
  await picker.press("Escape");
  const a = page.locator(".sr-frame").first(),
    b = page.locator(".sr-frame").last();
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("faults.png") });
  // Fractional flex heights make locator screenshots include the neighboring
  // canvas in the first pixel row. Compare only pixels inside each frame.
  const interior = async (frame: typeof a) => {
    const rect = await frame.boundingBox();
    if (!rect) throw new Error("3D frame is missing");
    return page.screenshot({
      clip: {
        x: Math.ceil(rect.x) + 1,
        y: Math.ceil(rect.y) + 1,
        width: Math.floor(rect.width) - 3,
        height: Math.floor(rect.height) - 3,
      },
    });
  };
  const imgB = await interior(b),
    imgA = await interior(a);
  const bounds = await a.boundingBox();
  const x = bounds!.x + bounds!.width * 0.5,
    y = bounds!.y + bounds!.height * 0.5;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 110, y + 26, { steps: 6 });
  await page.mouse.up();
  await expect(page.getByLabel("Camera controls for")).toHaveValue("A");
  expect(imgA.equals(await interior(a))).toBe(false);
  expect(imgB.equals(await interior(b))).toBe(true);
  await btn(/^Fit 3D/).click();
  await choosePlanTool(page, /^Extinguishers/);
  await expect(page.locator(".placement-list button")).toHaveCount(1);
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("ext.png") });
  await btn(/^Try this location/).click();
  await expect(page.locator(".inventory-state")).toHaveText(
    "All sampled points covered",
  );
  await choosePlanTool(page, /^Sprinklers/);
  await expect(page.locator(".placement-list button")).toHaveCount(1);
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("example.png") });
  await btn(/^Try this location/).click();
  await expect(page.locator(".inventory-state")).toHaveText(
    "All sampled points covered",
  );
  await choosePlanTool(page, /^Plan faults/);
  await expect(page.locator(".finding-card").first()).toBeVisible();
  await expect(page.locator(".sr-frame[data-roof=true]")).toHaveCount(0);
});

test("single plan uses the equipment draft for Agnes and explains its markers", async ({
  page,
}, info) => {
  const btn = (name: RegExp) => page.getByRole("button", { name }).first();
  await page.goto("/");
  await btn(/Choose or create a project/).click();
  await btn(/Create a new project/).click();
  await btn(/Create and continue/).click();
  await btn(/Add a plan/).click();
  await btn(/SafeRev JSON/).click();
  const fixture = JSON.parse(
    (
      await readFile(
        resolve(dirname(info.file), "../../fixtures/layouts/c03_vB.json"),
        "utf8",
      )
    ).replace(/^\\uFEFF/, ""),
  );
  fixture.study = {
    heads: [
      [1, 3],
      [11, 1],
    ],
  };
  await page
    .locator('input[type=file][accept*=".json"]')
    .setInputFiles({
      name: "single.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(fixture)),
    });
  await btn(/Save plans and run review/).click();
  await btn(/How were exits/).click();
  await expect(page.locator(".exit-list")).toContainText("EXIT-01");
  await choosePlanTool(page, /^Sprinklers/);
  await expect(page.locator(".coverage-summary")).toContainText("803 / 803");
  await btn(/^Try all/).click();
  await expect(page.locator(".inventory-state")).toContainText(
    "All sampled points covered",
  );
  await choosePlanTool(page, /^Extinguishers/);
  await expect(page.locator(".placement-list")).toContainText(
    "234 new floor samples",
  );
  await expect(page.locator(".placement-list")).toContainText(
    "169 new floor samples",
  );
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("single.png") });
  await btn(/^Try all/).click();
  await expect(page.locator(".inventory-state")).toContainText(
    "All sampled points covered",
  );
  await choosePlanTool(page, /^Plan faults/);
  await page.getByText(/Placement preferences/).click();
  await page.getByLabel("Ask Agnes to choose").uncheck();
  const request = page.waitForRequest((r) => r.url().endsWith("/agnes/runs"));
  await btn(/Save and find checked placements/).click();
  const id = (await request).postDataJSON().layout_version_id;
  expect(id).not.toBe(fixture.layout_version_id);
  await expect(
    page.getByText("Target resolved on the candidate"),
  ).toBeVisible();
  await expect(
    page.locator(".sr-label").filter({ hasText: "EXT 1" }).first(),
  ).toBeVisible();
});

test("3D route scenarios use an uploaded plan and keep the source intact", async ({
  page,
}, info) => {
  const btn = (name: RegExp) => page.getByRole("button", { name }).first();
  await page.goto("/");
  await btn(/Choose or create a project/).click();
  await btn(/Create a new project/).click();
  await btn(/Create and continue/).click();
  await btn(/Add a plan/).click();
  await btn(/SafeRev JSON/).click();
  const fixture = JSON.parse(
    (
      await readFile(
        resolve(dirname(info.file), "../../fixtures/layouts/c03_vA.json"),
        "utf8",
      )
    ).replace(/^\\uFEFF/, ""),
  );
  await page
    .locator('input[type=file][accept*=".json"]')
    .setInputFiles({
      name: "single.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(fixture)),
    });
  await btn(/Save plans and run review/).click();

  await choosePlanTool(page, /^Exit routes/);
  await btn(/^Block an exit/).click();
  await expect(page.locator(".check-result")).toContainText(
    "394 floor samples",
  );
  await btn(/^Top$/).click();
  await page.locator(".sr-frame").first().click();
  await expect(btn(/Clear fire marker/)).toBeVisible();
  await expect(page.locator(".room-check")).toHaveCount(3);
  await btn(/^Fit 3D/).click();
  await expect(
    page.locator(".sr-label").filter({ hasText: "Blocked" }),
  ).toBeVisible();
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("fire.png") });
  await btn(/^Door swings/).click();
  await expect(page.locator(".check-result")).toContainText("2 unmodeled");
  await page.getByLabel("Preview hinge").selectOption("start");
  await page.getByLabel("Preview swing").selectOption("right");
  await expect(page.locator(".clash").first()).toContainText("0.50 m");
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("doors.png") });
  await btn(/^Exit signs/).click();
  await expect(btn(/Show without signs/)).toBeVisible();
  await expect(
    page.locator(".sr-label").filter({ hasText: "Sign 1" }),
  ).toBeVisible();
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("signs.png") });
  await btn(/Show without signs/).click();
  await expect(
    page.locator(".sr-label").filter({ hasText: "Sign 1" }),
  ).toHaveCount(0);
  await btn(/^Walking routes/).click();
  await expect(page.locator(".sr-label.start")).toHaveCount(1);
  await choosePlanTool(page, /^Plan faults/);
  await expect(btn(/^Run plan checks/)).toBeVisible();
  await expect(page.locator(".draft-warning")).toHaveCount(0);
});

test("two exits, blocked equipment and sign relays", async ({ page }, info) => {
  const btn = (name: RegExp) => page.getByRole("button", { name }).first();
  await page.goto("/");
  await btn(/Choose or create a project/).click();
  await btn(/Create a new project/).click();
  await btn(/Create and continue/).click();
  await btn(/Add a plan/).click();
  await btn(/SafeRev JSON/).click();
  const fixture = JSON.parse(
    (
      await readFile(
        resolve(
          dirname(info.file),
          "../../fixtures/layouts/two_exit_office.json",
        ),
        "utf8",
      )
    ).replace(/^\\uFEFF/, ""),
  );
  await page
    .locator('input[type=file][accept*=".json"]')
    .setInputFiles({
      name: "single.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(fixture)),
    });
  await btn(/Save plans and run review/).click();

  await choosePlanTool(page, /^Exit routes/);

  await btn(/^Block an exit/).click();
  await expect(page.locator(".exit-choices button")).toHaveCount(2);
  await expect(page.locator(".check-result")).toContainText("0 floor samples");
  await btn(/^Close WEST/).click();
  await expect(page.locator(".exit-check")).toContainText("WEST closed.");
  await btn(/^Door swings/).click();
  await expect(page.locator(".clash").first()).toContainText("Extinguisher 1");
  await page.getByLabel("Occupancy threshold").fill("25");
  await btn(/^D2/).click();
  await expect(page.locator(".clash").last()).toContainText("30 occupants");
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("office-door.png") });
  await btn(/^Exit signs/).click();
  await expect(page.locator(".exit-check h3")).toContainText(
    "0 samples still blind",
  );
  await page
    .locator(".review-stage")
    .screenshot({ path: info.outputPath("office-signs.png") });
  await btn(/^Door swings/).click();
  await page.getByLabel("Preview swing").selectOption("left");
  await btn(/Save as new revision/).click();
  await expect(
    page.getByText(/Saved and checked a new revision/),
  ).toBeVisible();
  await choosePlanTool(page, /^Exit routes/);
  await btn(/^Door swings/).click();
  await btn(/^D2/).click();
  await expect(page.getByLabel("Preview swing")).toHaveValue("left");
});

test("mobile review explains door settings and keeps them out of the default view", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const button = (name: RegExp) => page.getByRole("button", { name }).first();
  await page.goto("/");
  await button(/Choose or create a project/).click();
  await button(/Create a new project/).click();
  await button(/Create and continue/).click();
  await button(/Add a plan/).click();
  await button(/A \/ B revision/).click();
  await button(/Create sample project/).click();
  const menu = page.getByRole("group", { name: "Plan views" });
  await expect(menu).toBeHidden();
  const stage = page.getByRole("region", { name: "3D plan drawing" });
  const results = page.getByRole("complementary", {
    name: "Review findings and changes",
  });
  const drawingBox = await stage.boundingBox();
  const resultsBox = await results.boundingBox();
  expect(drawingBox).not.toBeNull();
  expect(resultsBox).not.toBeNull();
  expect(drawingBox!.width).toBeGreaterThan(360);
  expect(resultsBox!.y).toBeGreaterThanOrEqual(
    drawingBox!.y + drawingBox!.height,
  );
  await page.locator(".stage-tool-picker > summary").click();
  await expect(menu.getByText("Paths, doors and signs")).toBeVisible();
  await page.locator(".stage-tool-picker > summary").press("Escape");
  await expect(menu).toBeHidden();
  await expect(
    page.getByRole("heading", { name: "Plan inputs and repair settings" }),
  ).toBeVisible();
  const inputs = page.getByRole("region", {
    name: "Plan inputs and repair settings",
  });
  const hinge = inputs.getByLabel(/Fixed end of the door/);
  await expect(hinge).toBeHidden();
  await button(/^Results/).click();
  await expect(results).toBeFocused();
  await button(/Plan inputs/).click();
  await expect(inputs.getByRole("heading")).toBeFocused();
  await inputs.getByText("Plan details", { exact: true }).click();
  await inputs.getByText("Doors and connections", { exact: true }).click();
  await expect(hinge).toBeVisible();
  await expect(hinge.locator("option")).toHaveText([
    "Unknown",
    "End 1 · first point",
    "End 2 · last point",
  ]);
  await expect(
    inputs.getByText(/hinge is the end that stays fixed/),
  ).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(391);
  await choosePlanTool(page, /^Exit routes/);
  await button(/^Door swings/).click();
  await expect(page.getByLabel("Preview hinge")).toBeVisible();
  await expect(page.getByText(/fixed pivot/)).toBeVisible();
  await expect(page.getByLabel("Preview swing")).toHaveAccessibleDescription(
    /space the door sweeps/,
  );
});

test("polling selects the promoted checked move", async ({ page }) => {
  let ranked: unknown;
  await page.route("**/agnes/runs", async (route) => {
    const response = await route.fetch({
      postData: { ...route.request().postDataJSON(), ask_provider: false },
    });
    const initial = await response.json();
    const [first, second, ...rest] = initial.alternatives;
    ranked = {
      ...initial,
      state: "COMPLETE",
      result: second,
      alternatives: [second, first, ...rest],
      stop_reason: "Agnes recommends option 1",
    };
    await route.fulfill({ response, json: { ...initial, state: "RUNNING" } });
  });
  await page.route("**/ranking/*", (route) => route.fulfill({ json: ranked }));
  const button = (name: RegExp) => page.getByRole("button", { name }).first();
  await page.goto("/");
  await button(/Choose or create a project/).click();
  await button(/Create a new project/).click();
  await button(/Create and continue/).click();
  await button(/Add a plan/).click();
  await button(/A \/ B revision/).click();
  await button(/Create sample project/).click();
  await page.getByText(/Placement preferences/).click();
  await page.getByLabel("Allowed room").selectOption("ROOM-02");
  await page.getByLabel("Ask Agnes to choose").check();
  await button(/Ask Agnes about this finding/).click();
  await page.getByText("Agnes recommends option 1").waitFor();
  await expect(button(/Option 1/)).toHaveAttribute("aria-pressed", "true");
  await expect(button(/Option 2/)).toHaveAttribute("aria-pressed", "false");
});
