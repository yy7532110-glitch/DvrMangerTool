import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const conceptSrc = path.resolve(here, "..", "concepts", "src");
const stylesDir = path.join(conceptSrc, "styles");
const outFile = path.resolve(here, "..", "liquid-glass-demo.html");

const read = (...parts) => fs.readFileSync(path.join(...parts), "utf8");

const baseCss = read(stylesDir, "base.css");
const themeCss = read(stylesDir, "theme-d.css");
const interactionCss = read(here, "interactive.css");
const darkCss = read(here, "interactive-dark.css");
const iconSource = read(conceptSrc, "icons.mjs").replace(/^export\s+/gm, "");
const sceneSource = read(conceptSrc, "scenes.mjs").replace(/^export\s+/gm, "");
const appJs = read(here, "app.js");
const template = read(here, "index.html");

const styles = [
  "/* ===== Shared foundation (from concepts/src/styles/base.css) ===== */",
  baseCss,
  "/* ===== Liquid Glass direction (from concepts/src/styles/theme-d.css) ===== */",
  themeCss,
  "/* ===== Interactive prototype additions ===== */",
  interactionCss,
  "/* ===== Dark Midnight Glass theme (default) ===== */",
  darkCss,
].join("\n");

const artJs = [
  "/* Generated from concepts/src/icons.mjs and scenes.mjs — do not edit by hand. */",
  iconSource,
  sceneSource,
  "window.LGArt = { icon, brandMark, scene, mapSvg };",
].join("\n");

fs.writeFileSync(path.join(here, "styles.css"), styles, "utf8");
fs.writeFileSync(path.join(here, "art.js"), artJs, "utf8");

let bundled = template
  .replace(
    '<link rel="stylesheet" href="./styles.css">',
    `<style>\n${styles}\n</style>`,
  )
  .replace(
    '<script src="./art.js"></script>',
    `<script>\n${artJs}\n</script>`,
  )
  .replace(
    '<script src="./app.js"></script>',
    `<script>\n${appJs}\n</script>`,
  );

fs.writeFileSync(outFile, bundled, "utf8");

console.log(`wrote ${path.relative(process.cwd(), path.join(here, "styles.css"))}`);
console.log(`wrote ${path.relative(process.cwd(), path.join(here, "art.js"))}`);
console.log(`wrote ${path.relative(process.cwd(), outFile)}`);
