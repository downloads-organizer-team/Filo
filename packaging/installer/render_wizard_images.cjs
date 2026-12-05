// Renders the Inno Setup wizard images from the Filo brand SVGs.
//
//   electron.exe --force-device-scale-factor=1 packaging/installer/render_wizard_images.cjs
//
// Output (committed next to this script, consumed by packaging/windows.iss):
//   wizard-image-<scale>.png  finish-page banner, 164x314 at 100%
//   wizard-small-<scale>.png  top-right header logo, 55x55 at 100%
"use strict";
const { app, BrowserWindow } = require("electron");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { pathToFileURL } = require("url");

const ROOT = path.resolve(__dirname, "..", "..");
const ASSETS = path.join(ROOT, "desktop", "assets");
const OUT = __dirname;
const SCALES = [100, 125, 150, 200, 250];

const asset = (name) => pathToFileURL(path.join(ASSETS, name)).href;
const wordmark = fs.readFileSync(path.join(ASSETS, "filo-dark.svg"), "utf8")
  .match(/<g transform="translate\(348\.00, 68\.00\)">([\s\S]*?)<\/g>\s*<\/svg>/)[1];

const page = (width, height, scale, body, background = "transparent") => `<!doctype html>
<html><head><meta charset="utf-8"><style>
@font-face{font-family:Pretendard;src:url("${asset("PretendardVariable.woff2")}") format("woff2");font-weight:100 900}
html,body{margin:0;width:${width * scale}px;height:${height * scale}px;overflow:hidden;background:${background}}
#root{position:relative;width:${width}px;height:${height}px;zoom:${scale};font-family:Pretendard,sans-serif}
</style></head><body><div id="root">${body}</div></body></html>`;

const banner = `
<div style="position:absolute;inset:0;background:linear-gradient(165deg,#7D6AF0 0%,#6653D4 38%,#3F318F 74%,#241D52 100%)"></div>
<div style="position:absolute;left:-40px;top:22px;width:244px;height:200px;background:radial-gradient(closest-side,rgba(255,255,255,.28),rgba(255,255,255,0))"></div>
<div style="position:absolute;left:38px;top:62px;width:88px;height:88px;border-radius:22px;background:#FFFFFF;box-shadow:0 10px 24px rgba(20,14,51,.38),0 0 0 1px rgba(255,255,255,.4)"></div>
<img src="${asset("logo-light.svg")}" style="position:absolute;left:43px;top:67px;width:78px;height:78px">
<svg style="position:absolute;left:50px;top:170px" width="64" height="32" viewBox="-2 -6 271 135">${wordmark}</svg>
<div style="position:absolute;left:0;right:0;top:214px;text-align:center;color:rgba(245,244,252,.84);font-size:11px;font-weight:500;line-height:17px;letter-spacing:-.1px">
  찾기부터 정리까지,<br>Filo로 끝내세요.
</div>`;

const small = `<img src="${asset("logo-light.svg")}" style="position:absolute;left:2px;top:2px;width:51px;height:51px">`;

async function render(html, width, height, file) {
  const win = new BrowserWindow({
    width, height, show: false, frame: false, transparent: true, useContentSize: true,
    backgroundColor: "#00000000", webPreferences: { offscreen: true },
  });
  const source = path.join(os.tmpdir(), `filo-wizard-${process.pid}-${file}.html`);
  fs.writeFileSync(source, html, "utf8");
  let latest = null;
  win.webContents.on("paint", (_e, _d, img) => { latest = img; });
  win.webContents.setFrameRate(30);
  await win.loadFile(source);
  await win.webContents.executeJavaScript(
    "Promise.all([document.fonts.ready,...[...document.images].map(i=>i.decode())]).then(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))"
  );
  latest = null;
  win.webContents.invalidate();
  for (let i = 0; i < 100 && !latest; i += 1) await new Promise((r) => setTimeout(r, 50));
  if (!latest) throw new Error(`No frame painted for ${file}`);
  await new Promise((r) => setTimeout(r, 200));
  const image = latest;
  const size = image.getSize();
  const output = size.width === width && size.height === height ? image : image.resize({ width, height, quality: "best" });
  fs.writeFileSync(path.join(OUT, file), output.toPNG());
  windows.push(win);
  fs.rmSync(source, { force: true });
  console.log(`${file} ${width}x${height}`);
}

app.disableHardwareAcceleration();
// Destroying an offscreen window before the next load makes Electron abort the next navigation, so keep them until quit.
const windows = [];
app.whenReady().then(async () => {
  for (const percent of SCALES) {
    const s = percent / 100;
    const bw = Math.round(164 * s), bh = Math.round(314 * s);
    await render(page(164, 314, s, banner, "#241D52"), bw, bh, `wizard-image-${percent}.png`);
    const sw = Math.round(55 * s);
    await render(page(55, 55, s, small), sw, sw, `wizard-small-${percent}.png`);
  }
  app.quit();
}).catch((error) => { console.error(error); app.exit(1); });
