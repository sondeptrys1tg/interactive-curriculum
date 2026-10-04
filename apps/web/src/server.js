import { createApp } from "./app.js";

const port = Number(process.env.PORT ?? 3000);
const aiUrl = process.env.AI_URL ?? "http://localhost:8000";

createApp({ aiUrl, version: process.env.APP_VERSION ?? "dev" }).listen(port, () => {
  console.log(`web listening on :${port}, AI at ${aiUrl}`);
});
