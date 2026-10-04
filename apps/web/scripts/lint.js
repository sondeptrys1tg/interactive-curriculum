// Lint tối thiểu: kiểm tra cú pháp mọi file .js. Khi có app thật, thay bằng ESLint.
import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { execFileSync } from "node:child_process";

const files = [];
const walk = (dir) => readdirSync(dir).forEach((f) => {
  const p = join(dir, f);
  if (statSync(p).isDirectory()) walk(p);
  else if (p.endsWith(".js")) files.push(p);
});
["src", "test", "scripts"].forEach(walk);
files.forEach((f) => execFileSync(process.execPath, ["--check", f], { stdio: "inherit" }));
console.log(`lint ok: ${files.length} files`);
