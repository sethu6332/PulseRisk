import { readdirSync } from "node:fs";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";

const testFiles = readdirSync("tests")
  .filter((name) => name.endsWith(".test.js"))
  .map((name) => resolve("tests", name));

if (testFiles.length === 0) {
  throw new Error("No frontend test files were discovered.");
}

const result = spawnSync(process.execPath, ["--test", ...testFiles], {
  stdio: "inherit",
});
process.exitCode = result.status ?? 1;
