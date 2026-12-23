import { chromium } from "playwright-core";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, writeFile, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";

const dir = await mkdtemp(join(tmpdir(), "reconcile-check-"));
const server = spawn(
  ".venv/bin/python",
  [
    "-m",
    "uvicorn",
    "backend.server:app",
    "--host",
    "127.0.0.1",
    "--port",
    "0",
    "--no-access-log",
  ],
  {
    cwd: "..",
    env: {
      ...process.env,
      REVIEW_DIR: dir,
      REVIEW_DSN: "",
      REVIEW_NEO4J_URI: "",
      REVIEW_ADMIN_TOKEN: "",
      REVIEW_RESEARCH_TOKEN: "",
      REVIEW_INGEST_TOKEN: "",
    },
    stdio: ["ignore", "ignore", "pipe"],
  },
);
let browser;
try {
  const url = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error("Startup timeout")), 20000);
    server.stderr.on("data", (data) => {
      const match = data.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      if (match) {
        clearTimeout(timer);
        resolve(match[0]);
      } else process.stderr.write(data);
    });
    server.on("exit", () => {
      clearTimeout(timer);
      reject(Error("API stopped"));
    });
  });
  browser = await chromium.launch({
    executablePath:
      process.env.CHROME_PATH ||
      (process.platform === "darwin"
        ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        : "/usr/bin/google-chrome"),
    headless: true,
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  const errors = [];
  page.on("pageerror", (e) => {
    console.error(e);
    errors.push(e.message);
  });
  page.setDefaultTimeout(6500);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const click = async (name) => button(name).click();
  const text = async (name) =>
    page.getByText(name, { exact: true }).first().waitFor();
  async function select(id) {
    await click("Find a case");
    await page.getByLabel("Search cases").fill(id);
    await page.locator(".queue button").first().click();
    await page.locator(".meta").getByText(id).waitFor();
  }
  async function save(action) {
    await click("Review case");
    await page.getByLabel("Decision").selectOption(action);
    await page.getByLabel("Rationale").fill("Checked primary documents");
    await click("Save review");
    await page.getByText(/Review saved/).waitFor();
  }
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(url);
  await text("₹35,000");
  const expectMode = async (name) => {
    await page.locator(`.app[data-theme="${name.toLowerCase()}"]`).waitFor();
    assert.equal(
      await button(name + " mode").getAttribute("aria-pressed"),
      "true",
    );
  };
  await expectMode("Dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expectMode("Light");
  await click("Dark mode");
  await page.reload();
  await text("₹35,000");
  await expectMode("Dark");
  await click("Ledger view");
  await text("Payment ledger INR");
  await text("₹10,000");
  await click("Flow view");
  await page.locator(".diagram svg").waitFor();
  const checkLayout = async () => {
    await page.locator(".ribbon").waitFor();
    await page.evaluate(() => document.fonts.ready);
    await text("₹35,000");
    if (page.viewportSize().width <= 740) {
      const art = await page.locator(".artwork").boundingBox();
      const facts = await page.locator(".caseFacts").boundingBox();
      assert.ok(art.y + art.height <= facts.y, "Ribbon overlaps case metadata");
    }
    assert.equal(
      await page.evaluate(() => document.documentElement.scrollWidth),
      page.viewportSize().width,
    );
  };
  await checkLayout();
  await click("Find a case");
  await page.getByLabel("Filter cases").selectOption("Assigned to me");
  await text("No matching cases. Try a different case ID or title.");
  await click("Close");
  assert.ok(await button("Previous case").isDisabled());
  await click("Next case");
  await page.locator(".meta").getByText("RA-4102").waitFor();
  await click("Previous case");
  await page.locator(".meta").getByText("RA-4101").waitFor();
  await page.keyboard.press("Control+k");
  await page.getByLabel("Search cases").fill("RA-4101");
  await page.getByLabel("Search cases").press("Enter");
  await text("₹35,000");
  if (process.env.CHECK_ALL_CASES === "1") {
    const empty = [];
    for (let n = 1; n <= 45; n++) {
      const id = "RA-" + (4100 + n);

      if (n !== 1) await select(id);
      await button("Review case").waitFor();
      for (const chip of await page.locator(".chips button").all()) {
        await chip.click();
        const dialog = page.getByRole("dialog");
        if (!(await dialog.locator("tbody tr").count()))
          empty.push([id, await chip.textContent()]);
        await click("Close");
      }
      for (const tab of [
        "Timeline",
        "Evidence graph",
        "Agent trace",
        "History",
        "Overview",
      ])
        await click(tab);
    }
    console.log("45 reviewer cases checked. Unresolved source links", empty);
    assert.deepEqual(empty, []);
    await select("RA-4101");
  }
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: join(dir, "desktop.png"), fullPage: true });
  console.log("Screenshots", dir);
  const summaryDownload = page.waitForEvent("download");
  await click("Export sanitized summary");
  const summary = JSON.parse(
    await readFile(await (await summaryDownload).path(), "utf8"),
  );
  assert.equal(
    summary.amounts.find((a) => a.kind === "unrefunded").minor,
    3500000,
  );
  assert.ok(!("run" in summary || "trace" in summary || "history" in summary));
  await click("Replay");
  await page.getByText(/Replay complete/).waitFor();
  await click("History");
  await text("Compatible");
  await click("Overview");
  await click("Carrier · S1");
  await text("Evidence sources");
  await page.keyboard.press("Escape");
  await click("Timeline");
  await page.getByLabel("Sort by").selectOption("recorded");
  await click("Evidence graph");
  await page.locator("canvas").first().waitFor();
  await text("Possible");
  await click("Light mode");
  await expectMode("Light");
  await page.locator("canvas").first().waitFor();
  await click("Agent trace");
  await text("Verified");
  await click("Overview");
  await click("Find a case");
  await page.getByLabel("Search cases").fill("unknown-case");
  await text("No matching cases. Try a different case ID or title.");
  await click("Close");
  await click("Review case");
  const missing = page.getByLabel("Missing items, separated by commas");
  assert.ok(
    await missing.evaluate(
      (field) =>
        field.scrollWidth <= field.clientWidth &&
        field.scrollHeight <= field.clientHeight,
    ),
  );
  await page.getByLabel("Rationale").fill("Check the delivery");
  await page.getByLabel("Missing items, separated by commas").fill(" , ");
  assert.ok(await button("Save review").isDisabled());
  await click("Close");
  await save("request_evidence");
  await click("History");
  await text("Checked primary documents");
  await select("RA-4103");
  await text("Delivery unconfirmed");
  await click("Late evidence");
  await click("Advance snapshot");
  await click("Investigate");
  await text("Ready for review");
  await click("History");
  await text("Superseded");
  assert.equal(await button("Late evidence").count(), 0);
  await select("RA-4104");
  await text("Authorized destination");
  await save("override");
  await text("Overridden");
  await select("RA-4111");
  await text("Conflicting provenance");
  await click("Merchant · A");
  await text("Document v1");
  assert.equal(await page.getByRole("dialog").locator("tbody tr").count(), 2);
  await click("Close");
  await text("Possible invoice reuse");
  await select("RA-4122");
  await page
    .getByText(/Signed receipt/i)
    .first()
    .waitFor();
  await select("RA-4141");
  await click("Evidence graph");
  await page.locator("canvas").first().waitFor();
  await text("Replaces");
  await select("RA-4120");
  await text("Report withheld");
  await text("Conflicting status reports");
  await select("RA-4145");
  await save("second_review");
  await text("Assigned to Noah Chen");
  await click("Switch reviewer, Maya Shah");
  await click("Noah Chen");
  await button("Review case").waitFor();
  await save("accept");
  await text("Accepted");
  await click("Reopen case");
  await page.getByLabel("Rationale").fill("Review new documents");
  await click("Save review");
  await button("Review case").waitFor();
  await click("Review case");
  await page.getByLabel("Rationale").fill("Based on prior version");
  const token = (await (await fetch(url + "/api/demo/maya")).json()).token;
  const headers = {
    Authorization: "Bearer " + token,
    "Content-Type": "application/json",
  };
  const base = url + "/api/cases/RA-4145";
  const detail = await (await fetch(base, { headers })).json();
  assert.ok(
    (
      await fetch(base + "/evidence", {
        method: "POST",
        headers,
        body: JSON.stringify({
          key: "late",
          revision: detail.revision,
          reason: "Correction received",
          kind: "advance",
        }),
      })
    ).ok,
  );
  await click("Save review");
  await page.getByRole("alert").waitFor();
  assert.equal(await page.locator(".amounts").count(), 0);
  await click("Refresh case");
  await click("Investigate");
  await text("Ready for review");
  await click("Benchmarks");
  await text("Retrieval quality");
  await page.setViewportSize({ width: 390, height: 844 });
  await select("RA-4101");
  await text("₹35,000");
  assert.equal(
    await page.evaluate(() => document.documentElement.scrollWidth),
    390,
  );
  await click("Dark mode");
  await expectMode("Dark");
  await checkLayout();
  await page.screenshot({ path: join(dir, "mobile.png"), fullPage: true });
  await click("Navigation");
  await page.keyboard.press("Escape");
  // Use only an isolated temporary browser context. The downloaded test sheet
  // never becomes a human label or an adjudication input.
  await page.goto(new URL("../review/phase7/index.html", import.meta.url).href);
  await page.getByLabel("Reviewer alias").fill("browser-test");
  await click("Start or resume");
  await text("Case 1 of 100");
  await page.getByLabel("Queue priority").selectOption("indeterminate");
  await page.getByLabel("Rationale").fill("Test only");
  await click("Save and continue");
  await text("Select a required source and enter a reason.");
  await page.getByLabel("required_refs O", { exact: true }).check();
  await click("Save and continue");
  await text("1 of 100 saved");
  await page.reload();
  await page.getByLabel("Reviewer alias").fill("browser-test");
  await click("Start or resume");
  await text("Case 2 of 100");
  const downloading = page.waitForEvent("download");
  await click("Export CSV");
  const csv = await readFile(await (await downloading).path(), "utf8");
  assert.equal(csv.split("\n").length, 101);
  assert.match(csv, /browser-test.*indeterminate.*Test only/);
  assert.deepEqual(errors, []);
  await mkdir("../reports", { recursive: true });
  await writeFile(
    "../reports/browser.json",
    JSON.stringify({
      passed: true,
      offlineReviewForm: true,
      allCaseWalkthrough: process.env.CHECK_ALL_CASES === "1",
      chrome: browser.version(),
      cases: [
        "MIX-01",
        "MIX-03",
        "MIX-04",
        "MIX-11",
        "MIX-22",
        "MIX-41",
        "MIX-20",
        "MIX-45",
      ],
      viewports: [1440, 390],
      timestamp: new Date(),
    }),
  );
  console.log(
    "Review workflow, keyboard, stale write, graph and narrow viewport checks passed",
  );
} finally {
  await browser?.close();
  server.kill("SIGTERM");
}
