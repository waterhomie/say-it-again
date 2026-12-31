// Optional local browser regression. Build the Coach frontend first.
// Node 20+, Playwright and the backend's Python dependencies. No provider calls.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { randomUUID } = require("node:crypto");
const { once } = require("node:events");
const { createServer } = require("node:net");
const { resolve } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright");
const { checkRecovery } = require("./check_practice_recovery.cjs");

const root = resolve(__dirname, "..");
const testAdmin = randomUUID();

async function withLocalApp(run) {
  const probe = createServer().listen(0, "127.0.0.1");
  await once(probe, "listening");
  const { port } = probe.address();
  await new Promise(done => probe.close(done));
  const origin = "http://127.0.0.1:" + port;
  const server = spawn(process.env.PYTHON || "python", ["-B", "scripts/run_fake_backend.py"], {
    windowsHide: true, cwd: root, stdio: ["ignore", "ignore", "inherit"],
    env: { ...process.env, FAKE_BACKEND_PORT: String(port), FRONTEND_DIST: resolve(root, "frontend/dist"),
      API_KEY: "", STREAMLIT_API_KEY: "", STT_BASE_URL: "", STT_API_KEY: "", LOCAL_WHISPER_DIR: "",
      ADMIN_TOKEN: testAdmin, APP_GIT_SHA: "0123456789abcdef", APP_VERSION: "v5-local-0123456789abcdef",
      TTS_PROVIDER: "openai_compatible", APP_ENV: "local-fake", RATE_LIMIT_PER_MINUTE: "0" },
  });
  try {
    await once(server, "spawn");
    for (let n = 0; n < 100 && server.exitCode === null; n++) {
      const health = await fetch(origin + "/api/health", { signal: AbortSignal.timeout(1000) }).catch(() => null);
      if (health?.ok) return await run(origin);
      await delay(100);
    }
    throw Error("The temporary fake backend failed to start.");
  } finally {
    if (server.pid && server.exitCode === null) {
      const exit = once(server, "exit");
      server.kill();
      await exit;
    }
  }
}

function gate() {
  let open;
  const wait = new Promise(resolve => { open = resolve; });
  return { wait, open };
}

// Split the real local response after the first line. Hold the final review
// until the reader is partway down a long answer. No provider or wall timer.
async function checkReading(page) {
  const id = name => page.getByTestId(name);
  await id("part-part2").click();
  await id("start-button").click();
  await id("call-button").click();
  await page.getByRole("button", { name: "Type your answer", exact: true }).click();
  await id("type-input").fill("I very like cooking on Sundays. " +
    "My friends and I walk to the market together. We make lunch and sit in the garden for hours. ".repeat(15));
  await page.evaluate(() => {
    const original = window.fetch;
    window.fetch = async (url, options) => {
      const response = await original(url, options);
      if (!String(url).endsWith("/api/answer")) return response;
      window.fetch = original;
      const data = await response.text();
      const n = data.indexOf("\n") + 1;
      const encoder = new TextEncoder();
      return new Response(new ReadableStream({ start(controller) {
        controller.enqueue(encoder.encode(data.slice(0, n)));
        window.finishReview = () => {
          controller.enqueue(encoder.encode(data.slice(n)));
          controller.close();
        };
      } }), { headers: response.headers, status: response.status });
    };
  });
  const recorded = page.waitForResponse(response =>
    response.url().endsWith("/api/telemetry") && response.request().postDataJSON()?.event === "answer");
  await id("type-send").click();
  await id("quick-check").waitFor();
  const copy = page.locator(".review .answer-copy");
  await copy.evaluate(el => {
    window.scrollTo(0, el.getBoundingClientRect().top + 120);
    const range = document.createRange();
    range.setStart(el.firstChild, 2);
    range.setEnd(el.firstChild, 11);
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
  });
  const position = () => copy.evaluate(el => el.getBoundingClientRect().top);
  await page.waitForFunction(() => window.scrollY > 0 && String(window.getSelection()) === "very like");
  const y = await position();
  await page.evaluate(() => window.finishReview());
  await id("next-button").waitFor();
  const receipt = await recorded;
  const { details } = receipt.request().postDataJSON();
  assert.equal(details.outcome, "success");
  assert.equal(details.phase, "part2_long");
  assert.ok(details.first_feedback_ms >= 0 && details.first_feedback_ms < details.complete_feedback_ms);
  assert.ok(["available", "absent"].includes(details.natural_display));
  assert.doesNotMatch(receipt.request().postData(), /cooking|garden|submissionId|[a-f0-9]{64}/);
  const summary = await fetch(new URL("/api/telemetry/summary", page.url()), {
    headers: { "X-Admin-Token": testAdmin }, redirect: "error",
  });
  assert.ok(summary.ok);
  const report = await summary.json();
  assert.ok(report.by_event.answer.timings.first_feedback_ms.count > 0);
  assert.ok(report.recent.some(row => row.event === "answer"
    && row.details.complete_feedback_ms === details.complete_feedback_ms));
  assert.equal(await copy.getAttribute("data-view"), "Original");
  assert.equal(await page.evaluate(() => String(window.getSelection())), "very like");
  assert.ok(Math.abs(await position() - y) < 2, "Finishing the review moved the paragraph");
  await id("review-end").click();
  await id("end-without-recap").click();
}

async function check(browser, origin, width, height, reduce) {
  const mobile = width <= 760;
  const page = await browser.newPage({ viewport: { width, height }, isMobile: mobile, hasTouch: mobile,
    reducedMotion: reduce ? "reduce" : "no-preference", serviceWorkers: "block" });
  page.setDefaultTimeout(7000);
  const id = name => page.getByTestId(name);
  const button = name => page.getByRole("button", { name, exact: true });
  const find = selector => page.locator(selector);
  const errors = [];
  const calls = [];
  const image = gate(), pending = gate();
  page.on("pageerror", error => errors.push(error.message));
  page.on("response", r => { if (r.url().endsWith("/api/tts") && !r.ok()) errors.push("Audio " + r.status()); });
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (url.pathname.startsWith("/api/")) calls.push(url.pathname);
    return route.continue();
  });
  try {
    await page.goto(origin);
    await id("topic-select").waitFor();
    await id("open-settings").click();
    await id("open-system-check").click();
    await id("system-check").getByText("0123456 · 01234567", { exact: true }).waitFor();
    assert.ok(await id("system-check").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    await page.keyboard.press("Escape");
    await page.evaluate(() => document.fonts.ready);
    await page.waitForFunction(() => document.querySelector(".scene img")?.naturalWidth);
    const startY = () => id("start-button").evaluate(el => el.getBoundingClientRect().top);
    const before = await startY();
    await page.route(/\/longturn-[^/]+\.webp$/, async route => { await image.wait; await route.continue(); });
    await id("part-part2").click();
    await find(".scene .art-pending").waitFor({ state: "attached" });
    assert.ok(await find(".scene img").first().evaluate(el => el.naturalWidth > 0 && getComputedStyle(el).opacity === "1"));
    assert.ok(Math.abs(await startY() - before) < 1);
    image.open();
    await page.waitForFunction(() => document.querySelector(".scene img[data-current]")?.naturalWidth);
    await id("mode-mock").focus();
    await page.keyboard.press("Enter");
    await id("mode-coach").focus();
    await page.keyboard.press("Enter");
    await id("coach-home").waitFor();
    assert.ok(await id("mode-coach").evaluate(el => el === document.activeElement));
    await id("open-settings").click();
    await find("dialog[open]").evaluate(el => { window.settingsPanel = el; });
    await button("Manage history").click();
    assert.ok(await find("dialog[open]").evaluate(el => el === window.settingsPanel && el.contains(document.activeElement)));
    await page.keyboard.press("Escape");
    await find("dialog[open]").waitFor({ state: "detached" });

    // Reply failure must not interrupt reading or destroy the next draft.
    await id("coach-start").click();
    const input = find("#coach-draft");
    const replies = find(".turn.theirs");
    await replies.first().waitFor();
    for (let n = 1; n <= 6; n++) {
      await input.fill("It was raining, so we decided to have a picnic indoors. My friends brought lunch. " + n);
      await id("coach-send").click();
      await replies.nth(n).waitFor();
    }
    await page.route("**/api/coach/turn", async route => {
      await pending.wait;
      await route.fulfill({ status: 503, json: { detail: "Test interruption" } });
    }, { times: 1 });
    await input.fill("I had a lovely time.");
    await id("coach-send").click();
    await find(".loadingmsg").waitFor();
    await input.fill("Keep this draft.");
    const log = find(".textflow");
    // Reverse the scroll in the same frame, just before following would
    // finish. Scrollbar/assistive navigation need not dispatch a wheel event.
    await page.waitForFunction(() => {
      const el = document.querySelector(".textflow");
      if (el.scrollHeight - el.clientHeight - el.scrollTop > 36) return false;
      el.scrollTop = 60;
      return true;
    });
    await find(".jump").waitFor();
    const reading = await log.evaluate(el => el.scrollTop);
    assert.ok(Math.abs(reading - 60) < 2);
    pending.open();
    await button("Reply interrupted").waitFor();
    assert.ok(Math.abs(await log.evaluate(el => el.scrollTop) - reading) < 2, "A failed reply moved the conversation");
    await button("Reply interrupted").click();
    await button("Try again").click();
    await replies.nth(7).waitFor();
    assert.equal(await find(".turn.mine").count(), 7);
    assert.equal(await input.inputValue(), "Keep this draft.");
    await input.evaluate(el => { el.focus(); el.setSelectionRange(2, 7); });
    await id("coach-ask").click();
    await find("dialog textarea").waitFor();
    await page.keyboard.press("Escape");
    await find("dialog[open]").waitFor({ state: "detached" });
    assert.deepEqual(await input.evaluate(el => [el.selectionStart, el.selectionEnd, el === document.activeElement]), [2, 7, true]);
    await find(".coach-screen .end:visible").click();
    await id("coach-finish").click();
    await id("coach-note").waitFor();
    await id("coach-done").click();

    // Exercise real Practice routes with synthetic providers.
    await id("mode-practice").click();
    await id("topic-select").waitFor();
    await checkReading(page);
    await id("part-part1").click();
    await id("start-button").click();
    await id("call-button").click();
    const editor = id("type-input");
    await button("Type your answer").click();
    const original = "My sister take me climbing last spring. After that I made the decision to join her club.";
    const corrected = original.replace("take me", "took me");
    const natural = corrected.replace("that I made the decision", "that, I decided");
    await editor.fill(original);
    await id("type-send").click();
    await id("review-screen").waitFor();
    const transcript = id("transcript-sheet");
    const versions = transcript.getByRole("group", { name: "Answer view" });
    await versions.getByRole("button", { name: "Corrected" }).waitFor();
    assert.deepEqual(await versions.getByRole("button").allTextContents(),
      ["Original", "Changes", "Corrected", "Natural"]);
    assert.equal(await transcript.locator(".answer-copy").getAttribute("data-view"), "Changes");
    for (const w of mobile ? [320, width] : [width]) {
      await page.setViewportSize({ width: w, height });
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await versions.getByRole("button").evaluateAll(nodes =>
        nodes.every(el => el.clientWidth >= el.scrollWidth && el.clientHeight >= 44)),
      "Answer tabs must fit and remain tappable at " + w);
    }
    for (const [name, text] of [["Original", original], ["Corrected", corrected], ["Natural", natural]]) {
      await versions.getByRole("button", { name }).click();
      assert.equal(await transcript.locator(".answer-copy").textContent(), text);
      // One sample per session, alongside the prompt and the next question.
      // Exercise both controls without raising the normal three-clip limit.
      if (name === (mobile ? "Natural" : "Corrected")) {
        const listen = button("Listen to the " + name.toLowerCase() + " version");
        const response = page.waitForResponse(r => r.url().endsWith("/api/tts") && r.request().postDataJSON().text === text);
        await listen.click();
        assert.ok((await response).ok());
      }
    }
    await id("next-button").click();
    await button("Type your answer").click();
    await editor.fill("A different answer for the next question.");
    await editor.evaluate(el => { el.focus(); el.setSelectionRange(4, 9); });
    const count = calls.length;
    if (mobile) {
      await id("type-sheet").evaluate(el => {
        for (const [name, x] of [["touchstart", 80], ["touchmove", 130], ["touchend", 170]]) {
          const touch = new Touch({ identifier: 1, target: el, clientX: x, clientY: 210 });
          el.dispatchEvent(new TouchEvent(name, { bubbles: true, changedTouches: [touch],
            touches: name === "touchend" ? [] : [touch] }));
        }
      });
    } else {
      await find(".desk").evaluate(el => el.dispatchEvent(new WheelEvent("wheel", { deltaX: 85, bubbles: true })));
    }
    await id("history-review").waitFor();
    await versions.getByRole("button", { name: "Corrected" }).click();
    assert.equal(await transcript.locator(".answer-copy").textContent(), corrected);
    await versions.getByRole("button", { name: "Natural" }).click();
    assert.equal(await transcript.locator(".answer-copy").textContent(), natural);
    assert.equal(await transcript.getByRole("button", { name: /^Listen/ }).count(), 0);
    await id("close-review").click();
    await id("history-review").waitFor({ state: "detached" });
    assert.deepEqual(await editor.evaluate(el => [el.value, el.selectionStart, el.selectionEnd, el === document.activeElement]),
      ["A different answer for the next question.", 4, 9, true]);
    assert.deepEqual(calls.slice(count).filter(path => !["/api/tts", "/api/telemetry"].includes(path)), []);
    assert.deepEqual(errors, []);
    if (reduce) assert.equal(await page.evaluate(() => document.getAnimations().length), 0);
    console.log("Passed", width + "x" + height, reduce ? "reduced motion" : "standard motion");
  } finally {
    image.open();
    pending.open();
    await page.close();
  }
}

withLocalApp(async origin => {
  const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || "chrome", headless: true });
  try {
    await check(browser, origin, 1440, 900, false);
    await check(browser, origin, 393, 852, false);
    await check(browser, origin, 375, 667, true);
    for (const processed of [false, true]) {
      await checkRecovery(browser, origin, 1440, 900, processed);
      await checkRecovery(browser, origin, 393, 852, processed);
    }
  } finally {
    await browser.close();
  }
}).catch(error => { console.error(error); process.exitCode = 1; });
