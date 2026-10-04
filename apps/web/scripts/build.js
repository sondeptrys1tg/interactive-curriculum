// Build giữ chỗ: chép src sang dist. Next.js/Vite sẽ thay bằng lệnh build của chúng.
import { cpSync, rmSync } from "node:fs";

rmSync("dist", { recursive: true, force: true });
cpSync("src", "dist", { recursive: true });
console.log("build ok: dist/");
