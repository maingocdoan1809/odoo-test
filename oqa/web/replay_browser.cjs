// A replay owns its browser. A closed page never goes through the CLI's implicit tab creation.
const { readFileSync } = require("node:fs");
const { createInterface } = require("node:readline");
const { setTimeout: wait } = require("node:timers/promises");
const { performance } = require("node:perf_hooks");
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;

function drawCaption(text) {
  function draw() {
    let caption;
    try {
      if (text) sessionStorage.setItem("__oqa_replay_caption", text);
      caption = sessionStorage.getItem("__oqa_replay_caption");
    } catch (_) { return; }
    if (!caption) return;
    let host = document.getElementById("__oqa_replay_caption");
    if (!host) {
      host = document.createElement("div");
      host.id = "__oqa_replay_caption";
      host.style.cssText = "position:fixed;bottom:12px;left:50%;transform:translateX(-50%);max-width:calc(100vw - 32px);z-index:2147483647;pointer-events:none";
      const line = document.createElement("div");
      line.setAttribute("role", "status");
      line.style.cssText = "padding:8px 14px;background:#172032;color:#fff;border-radius:6px;font:600 15px/1.4 system-ui,sans-serif;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
      host.attachShadow({ mode: "open" }).appendChild(line);
      document.body.appendChild(host);
    }
    host.shadowRoot.firstElementChild.textContent = caption;
  }
  if (document.body) draw();
  else addEventListener("DOMContentLoaded", draw, { once: true });
}

function drawFrame(box) {
  let host = document.getElementById("__oqa_replay_frame");
  if (!box) {
    if (host) host.hidden = true;
    return;
  }
  const left = Math.max(0, box.x - 3);
  const top = Math.max(0, box.y - 3);
  const right = Math.min(innerWidth, box.x + box.width + 3);
  const bottom = Math.min(innerHeight, box.y + box.height + 3);
  if (right <= left || bottom <= top) {
    if (host) host.hidden = true;
    return;
  }
  if (!host) {
    host = document.createElement("div");
    host.id = "__oqa_replay_frame";
    host.setAttribute("aria-hidden", "true");
    document.body.appendChild(host);
  }
  host.style.cssText = `position:fixed;left:${left}px;top:${top}px;width:${right - left}px;height:${bottom - top}px;box-sizing:border-box;border:3px solid #dc2626;border-radius:4px;pointer-events:none;z-index:2147483646`;
  host.hidden = false;
}

async function replay(config, browser, authStates, launchMs) {
  const started = performance.now();
  const stop = new AbortController();
  const result = { status: "FAIL", timing: { steps: [], calls: 0, call_s: 0, pause_s: 0, setup_s: launchMs / 1000 } };
  const pages = [];
  const contexts = [];
  const traced = new Set();
  const rolePages = new Map();
  const overlays = !config.headless || config.videoDir;
  let closing = false;
  let active, profile, step, phase = "setup";
  const disconnected = () => { if (!closing) stop.abort(); };
  browser.on("disconnected", disconnected);
  const check = () => { if (stop.signal.aborted || active?.isClosed()) throw new Error("The replay window was closed."); };

  async function matchesAccount(page, account) {
    try {
      const response = await page.request.post("/web/session/get_session_info", {
        data: { jsonrpc: "2.0", method: "call", params: {} }, timeout: 8000
      });
      const { result } = await response.json();
      return Boolean(result?.uid && result.username === account.login && (!config.db || result.db === config.db));
    } catch (_) {
      return false;
    }
  }

  async function open(name) {
    check();
    if (rolePages.has(name)) {
      active = rolePages.get(name);
      profile = name;
      if (overlays) await active.bringToFront();
      return;
    }
    const account = config.accounts[name];
    const key = JSON.stringify([config.workspace, config.env, config.url, config.db, name, account.login]);
    const state = authStates.get(key) || account.state;
    if (!state && !account.password) throw new Error("No signed-in state for profile " + name + ".");
    const context = await browser.newContext({
      viewport: config.viewport, baseURL: config.url,          // the same screen size as the evidence pictures (oqa/browser.py VIEWPORT)
      ignoreHTTPSErrors: true, storageState: state || undefined,
      ...(config.videoDir ? { recordVideo: { dir: config.videoDir, size: { width: 1280, height: 720 } } } : {})
    });
    contexts.push(context);
    check();
    if (overlays) await context.addInitScript(drawCaption);
    check();
    const page = await context.newPage();
    pages.push(page);
    page.on("close", () => { if (!closing && active === page) stop.abort(); });
    page.on("dialog", dialog => {
      if (page.listenerCount("dialog") > 1) return;
      const answer = dialog.type() === "beforeunload" ? dialog.accept() : dialog.dismiss();
      void answer.catch(() => {});
    });
    check();
    active = page;
    profile = name;
    check();
    if (state) {
      await page.goto(config.url, { waitUntil: "domcontentloaded" });
      await page.locator(".o_web_client, input[name=login], input[name=totp_token], .o_database_list").first().waitFor({ timeout: 30000 });
    }
    if (!state || !await matchesAccount(page, account)) {
      if (!account.password) throw new Error("Saved sign-in is unavailable for account or database of profile " + name + ".");
      if (state) await context.clearCookies();
      const url = new URL("/web/login", config.url);
      if (config.db) url.searchParams.set("db", config.db);
      await page.goto(url.href, { waitUntil: "domcontentloaded" });
      if (new URL(page.url()).origin !== url.origin) throw new Error("The login page redirected to a different origin for " + name + ".");
      await page.locator("input[name=login]").fill(account.login);
      await page.locator("input[name=password]").fill(account.password);
      await page.locator("form:has(input[name=login]) button[type=submit]").click();
      await page.locator(".o_web_client, .alert-danger, input[name=totp_token]").first().waitFor({ timeout: 30000 });
      if (await page.locator(".alert-danger:visible, input[name=totp_token]:visible").count()) {
        throw new Error("Odoo refused the stored credentials or requires a two-factor code for " + name + ".");
      }
      await page.locator(".o_web_client").waitFor();
      if (!await matchesAccount(page, account)) throw new Error("Odoo signed into the wrong account or database for " + name + ".");
      authStates.set(key, await context.storageState());
    }
    page.setDefaultTimeout(config.timeout || 8000);
    if (config.traceDir) {
      await context.tracing.start({ screenshots: true, snapshots: true, sources: false }).then(() => traced.add(context)).catch(() => {});
    }
    rolePages.set(name, page);
  }

  async function actions(lines, kind) {
    const start = performance.now();
    try {
      for (const line of lines) {
        check();
        await new AsyncFunction("page", line)(active);
      }
    } finally {
      step[kind] += (performance.now() - start) / 1000;
      step.calls++;
    }
  }

  async function frame(target) {
    let box = null;
    if (target) {
      try {
        if (await target.count() === 1 && await target.isVisible()) box = await target.boundingBox({ timeout: 120 });
      } catch (_) {} // Evidence targets can be absent while a view changes.
    }
    check();
    await active.evaluate(drawFrame, box).catch(() => {}); // A navigation can replace the document between the lookup and drawing.
    check();
  }

  async function pause(ms, target) {
    check();
    if (!ms) return;
    const start = performance.now();
    try {
      if (!target) {
        await wait(ms, undefined, {signal: stop.signal});
        return;
      }
      let remaining = ms;
      while (remaining > 0) {
        await frame(target);
        remaining = ms - (performance.now() - start);
        if (remaining > 0) await wait(Math.min(remaining, 200), undefined, {signal: stop.signal});
        remaining = ms - (performance.now() - start);
      }
    } finally {
      step.pause_s += (performance.now() - start) / 1000;
    }
  }

  try {
    for (const block of config.blocks) {
      result.failed_step = block.n;
      step = { n: block.n, actions_s: 0, check_s: 0, pause_s: 0, calls: 0 };
      result.timing.steps.push(step);
      const name = block.profile || profile || config.initial;
      if (name !== profile) {
        phase = "setup";
        const setupStart = performance.now();
        try { await open(name); } finally { result.timing.setup_s += (performance.now() - setupStart) / 1000; }
      }
      check();
      phase = "action";
      if (overlays) {
        await frame(null);
        await active.evaluate(drawCaption, block.label);
      }
      let target;
      if (overlays && block.frame_locator) {
        try { target = await new AsyncFunction("page", "return " + block.frame_locator)(active); } catch (_) {}
      }
      const before = overlays && block.before && block.code.length;
      const leading = before ? block.code.slice(0, -1) : block.code;
      if (config.action_delay_ms) {
        for (const action of leading) {
          await actions([action], "actions_s");
          await pause(config.action_delay_ms, target);
        }
      } else {
        await actions(leading, "actions_s");
      }
      if (before) {
        await frame(target);
        await actions(block.code.slice(-1), "actions_s");
        await frame(null);
        await pause(config.action_delay_ms);
      }
      phase = "assertion";
      await actions(block.check, "check_s");
      if (overlays && !before) await frame(target);
      await pause(config.step_delay_ms, before ? null : target);
    }
    check();
    result.status = "PASS";
    delete result.failed_step;
  } catch (error) {
    if (stop.signal.aborted || active?.isClosed()) {
      result.status = "CANCELLED";
      result.reason = "Đã hủy vì cửa sổ Replay được đóng.";
    } else {
      result.reason = String(error.message || error).slice(0, 600);
      const precondition = phase === "setup" || result.reason.includes("OQA_PRECONDITION:");
      if (precondition) result.status = "BLOCKED";
      result.category = precondition ? "precondition" : phase === "action" ? "automation" : "assertion";
    }
  } finally {
    closing = true;
    browser.off("disconnected", disconnected);
    result.traces = [];
    const evidenceStarted = performance.now();
    for (const [index, context] of contexts.entries()) {
      if (traced.has(context)) {
        const path = require("node:path").join(config.traceDir, "trace-" + (index + 1) + ".zip");
        const failure = ["FAIL", "BLOCKED"].includes(result.status);
        try {
          await context.tracing.stop(failure ? {path} : {});
          if (failure) result.traces.push(path);
        } catch (_) {} // A closed window or failed trace must not replace the case result.
      }
      await context.close().catch(() => {});
    }
    result.timing.evidence_s = (performance.now() - evidenceStarted) / 1000;
  }
  result.videos = (await Promise.all(pages.map(page => page.video()?.path().catch(() => null)))).filter(Boolean);
  result.timing.actions_s = 0;
  result.timing.check_s = 0;
  for (const step of result.timing.steps) {
    result.timing.calls += step.calls;
    result.timing.call_s += step.actions_s + step.check_s;
    result.timing.pause_s += step.pause_s;
    result.timing.actions_s += step.actions_s;
    result.timing.check_s += step.check_s;
  }
  result.timing.total_s = (performance.now() - started + launchMs) / 1000;
  for (const values of [result.timing, ...result.timing.steps]) {
    for (const key of Object.keys(values)) {
      if (key.endsWith("_s")) values[key] = Math.round(values[key] * 100) / 100;
    }
  }
  return result;
}

async function run(config, current, authStates) {
  const started = performance.now();
  try {
    let launchMs = 0;
    if (!current.browser?.isConnected()) {
      const { chromium } = require(config.module);
      current.browser = await chromium.launch({
        headless: !!config.headless, ...(config.channel ? { channel: config.channel } : {})
      });
      launchMs = performance.now() - started;
    }
    return await replay(config, current.browser, authStates, launchMs);
  } catch (error) {
    return { status: "BLOCKED", category: "automation", reason: String(error.message || error).slice(0, 600), timing: {} };
  }
}

async function main() {
  const current = {};
  const authStates = new Map();
  try {
    if (process.argv.includes("--batch")) {
      const input = createInterface({input: process.stdin, crlfDelay: Infinity});
      for await (const line of input) {
        if (line) process.stdout.write(JSON.stringify(await run(JSON.parse(line), current, authStates)) + "\n");
      }
    } else {
      process.stdout.write(JSON.stringify(await run(JSON.parse(readFileSync(0, "utf8")), current, authStates)));
    }
  } finally {
    await current.browser?.close().catch(() => {});
  }
}

main().catch(error => { process.stderr.write(String(error)); process.exitCode = 1; });
