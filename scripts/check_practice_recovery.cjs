// Uses the temporary offline server started by check_ui_motion.cjs.
const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");

async function checkRecovery(browser, origin, width, height, processed) {
  const context = await browser.newContext({
    viewport: { width, height }, serviceWorkers: "block", reducedMotion: "reduce",
  });
  const errors = [];
  const id = (page, name) => page.getByTestId(name);
  async function home() {
    const page = await context.newPage();
    page.on("pageerror", err => errors.push(err.message));
    page.setDefaultTimeout(8500);
    await page.goto(origin);
    await id(page, "topic-select").waitFor();
    return page;
  }
  async function type(page, text) {
    await id(page, "start-button").click();
    await id(page, "call-button").click();
    await page.getByRole("button", { name: "Type your answer", exact: true }).click();
    await id(page, "type-input").fill(text);
  }
  async function resume(page, mode = "practice") {
    await page.reload();
    await id(page, "mode-" + mode).click();
    await id(page, "resume-session").click();
  }
  async function interrupt(page, mode, text) {
    const path = "**/api/answer";
    // For a lost response, let the server advance the session first.
    // For a lost request, keep it out of the backend entirely.
    const finalPacket = body => {
      const last = JSON.parse(body.trim().split("\n").at(-1));
      return last.answer?.session ? last.answer : last;
    };
    const attempts = [], receipts = [];
    page.on("request", request => {
      if (request.url().endsWith("/api/answer")) {
        attempts.push(request.postDataJSON().answer);
        receipts.push(request.headers()["x-submission-id"]);
      }
    });
    let release;
    const held = new Promise(resolve => { release = resolve; });
    let finish, fail;
    const completed = new Promise((resolve, reject) => { finish = resolve; fail = reject; });
    await page.route(path, async route => {
      if (processed) {
        try {
          const result = await route.fetch({ timeout: 6500 });
          assert.ok(result.ok());
          finish(finalPacket(await result.text()));
        } catch (error) { fail(error); }
      }
      await held;
      await route.abort().catch(() => {}); // The reload can already have cancelled it.
    });
    let original;
    try {
      const sent = page.waitForRequest(path);
      await id(page, "type-send").click();
      await sent;
      if (processed) {
        original = await completed;
        assert.equal(original.replayed, false);
      }
      await resume(page, mode);
      await id(page, "error-submission_interrupted").waitFor();
      assert.deepEqual(attempts, [text], "refresh never resubmits a pending answer");
      if (mode === "practice") assert.equal(await id(page, "transcript-preview").innerText(), text);
      else assert.equal(await id(page, "transcript-preview").count(), 0);
    } finally {
      release();
      await page.unroute(path);
    }
    const retry = page.waitForResponse(path);
    await page.getByRole("button", { name: "Send again" }).click();
    const final = finalPacket(await (await retry).text());
    assert.equal(final.replayed, processed);
    if (processed) {
      assert.equal(final.model_calls, 0);
      assert.ok(JSON.stringify(final.session) === JSON.stringify(original.session), "retry returns the same turn");
    }
    assert.deepEqual(attempts, [text, text]);
    assert.ok(/^[0-9a-f]{64}$/.test(receipts[0]) && receipts[0] === receipts[1],
      "the same pending submission survives a reload");
    await page.waitForFunction(key => !JSON.stringify([sessionStorage, localStorage]).includes(key), receipts[0]);
  }
  try {
    // Both tabs have already opened the home screen when the first answer arrives.
    const a = await home(), b = await home();
    await type(a, "I like taking the train on Sundays.");
    await id(a, "type-send").click();
    await id(a, "review-screen").waitFor();
    await id(b, "mode-mock").click();
    await type(b, "A draft for a different question.");
    await resume(a);
    await id(a, "review-screen").waitFor();
    await resume(b, "mock");
    assert.equal(await id(b, "type-input").inputValue(), "A draft for a different question.");

    await id(a, "next-button").click();
    await a.getByRole("button", { name: "Type your answer", exact: true }).click();
    await a.evaluate(() => {
      const original = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) {
        if (this === localStorage && key.startsWith("examiner-victoria-v4-state")) {
          throw new DOMException("Storage full", "QuotaExceededError");
        }
        return original.call(this, key, value);
      };
      window.restoreSaving = () => { Storage.prototype.setItem = original; };
    });
    const draft = "I normally listen to music on the way there.";
    await id(a, "type-input").fill(draft);
    await id(a, "save-notice").waitFor();
    assert.equal(await id(a, "save-notice").getAttribute("data-issue"), "save");
    const download = a.waitForEvent("download");
    await id(a, "save-copy").click();
    const copy = await download;
    assert.ok((await readFile(await copy.path(), "utf8")).includes(draft));
    await copy.delete();
    await id(a, "type-send").click();
    await id(a, "review-screen").waitFor();
    await id(a, "save-notice").waitFor();
    await a.evaluate(() => window.restoreSaving());
    await id(a, "retry-save").click();
    await id(a, "save-notice").waitFor({ state: "detached" });
    await resume(a);
    await id(a, "review-screen").waitFor();
    const original = a.getByRole("button", { name: "Original", exact: true });
    if (await original.isVisible()) await original.click();
    assert.ok((await id(a, "review-screen").innerText()).includes(draft));
    await resume(b, "mock");
    assert.equal(await id(b, "type-input").inputValue(), "A draft for a different question.");
    await id(a, "next-button").click();
    await a.getByRole("button", { name: "Type your answer", exact: true }).click();
    const last = "I leave home before seven most mornings.";
    await id(a, "type-input").fill(last);
    await interrupt(a, "practice", last);
    await id(a, "review-screen").waitFor();
    await interrupt(b, "mock", "A draft for a different question.");
    assert.deepEqual(errors, []);
    console.log("Passed", width + "x" + height, "independent tabs, save warning, export and retry",
      processed ? "after processing" : "before processing");
  } finally {
    await context.close();
  }
}
module.exports = { checkRecovery };
