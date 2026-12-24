// Screenshots of the Help page (owner, reply 532; reviewer, 533), taken from the demo install that seed.py fills.
// Run it in a throwaway container, as README.md here shows: it needs playwright-core, sharp and a Chromium, none of
// which are the app's dependencies. Writes src/help/img/<name>.webp and prints each file's size and dimensions;
// copy the dimensions into src/help/images.ts.
import { mkdirSync, statSync } from "node:fs";
import { chromium } from "playwright-core";
import sharp from "sharp";

const BASE = process.env.HELP_BASE ?? "http://host.docker.internal:8091";
const PASSWORD = process.env.HELP_PASSWORD;
const OUT = process.env.HELP_OUT ?? "/app/src/help/img";
const CHROME = process.env.CHROME ?? "/usr/bin/chromium-browser";
if (!PASSWORD) throw new Error("Set HELP_PASSWORD");

const PC = { width: 1200, height: 760 };
const PHONE = { width: 390, height: 780 };

// name, who signs in, window, address (or a function that finds it), what to do before the picture
const SHOTS = [
  ["menu", "spongebob", PHONE, "/", async (p) => {
    await p.getByRole("button", { name: "Open menu" }).click();
    await p.locator("nav").last().evaluate((n) => (n.scrollTop = n.scrollHeight)); // down to Work hours and Help
  }],
  ["dashboard", "squidward", PC, "/"],
  ["stock", "squidward", PC, "/stock/1"],
  ["pos", "spongebob", PC, "/sales"],
  ["count", "spongebob", PHONE, async () => `/inventory/${(await apiGet("spongebob", "/inventories")).find((i) => i.status === "in_progress").id}`],
  ["reports", "squidward", PC, "/write-offs"],
  ["shopping", "spongebob", PHONE, "/shopping"],
  ["delivery", "spongebob", PC, "/deliveries", async (p) => p.getByRole("button", { name: "New delivery" }).click()],
  ["reverse", "squidward", PC, "/deliveries", async (p) => p.getByText("Demo Supplier").first().click()],
  ["myHours", "spongebob", PHONE, "/hours"],
  ["team", "squidward", PC, "/hours?tab=team"],
  ["users", "admin", PC, "/users"],
  ["settings", "admin", PC, "/settings"],
];

async function apiGet(who, path) {
  const login = await fetch(`${BASE}/api/v1/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: who, password: PASSWORD }) });
  const { access_token } = await login.json();
  return (await fetch(`${BASE}/api/v1${path}`, { headers: { Authorization: `Bearer ${access_token}` } })).json();
}

mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox"] });
try {
  const only = process.env.HELP_ONLY?.split(","); // e.g. HELP_ONLY=menu,team retakes just these
  for (const [name, who, viewport, path, before] of SHOTS.filter(([n]) => !only || only.includes(n))) {
    const ctx = await browser.newContext({ viewport, deviceScaleFactor: 1, locale: "en-US", timezoneId: "Asia/Seoul" });
    const page = await ctx.newPage();
    await page.goto(BASE + "/login");
    await page.getByLabel("Username").fill(who);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.waitForURL((u) => !u.pathname.startsWith("/login"));
    await page.goto(BASE + (typeof path === "function" ? await path() : path));
    await page.waitForLoadState("networkidle");
    if (before) {
      await before(page);
      await page.waitForLoadState("networkidle");
    }
    await page.waitForTimeout(400); // let the last frame settle
    const png = await page.screenshot();
    const file = `${OUT}/${name}.webp`;
    const info = await sharp(png).webp({ quality: 78 }).toFile(file);
    const kb = Math.round(statSync(file).size / 1024);
    console.log(`${name}: ${info.width}x${info.height}, ${kb} KB`);
    if (kb > 100) throw new Error(`${name}.webp is ${kb} KB: keep each picture at most 100 KB (lower the quality or the window)`);
    await ctx.close();
  }
} finally {
  await browser.close();
}
