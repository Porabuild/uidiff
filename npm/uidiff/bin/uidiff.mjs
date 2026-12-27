#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const PLATFORM_MAP = {
  "darwin-arm64": { pkg: "@porabuild/uidiff-darwin-arm64", bin: "bin/uidiff" },
  "linux-x64": { pkg: "@porabuild/uidiff-linux-x64", bin: "bin/uidiff" },
  "linux-arm64": { pkg: "@porabuild/uidiff-linux-arm64", bin: "bin/uidiff" },
  "win32-x64": { pkg: "@porabuild/uidiff-win32-x64", bin: "bin/uidiff.exe" },
};

function resolveBinary() {
  if (process.env.UIDIFF_BIN && existsSync(process.env.UIDIFF_BIN)) {
    return process.env.UIDIFF_BIN;
  }
  const key = `${process.platform}-${process.arch}`;
  const entry = PLATFORM_MAP[key];
  if (!entry) {
    process.stderr.write(
      `uidiff: unsupported platform ${key} (supported: ${Object.keys(PLATFORM_MAP).join(", ")})\n`,
    );
    process.exit(1);
  }
  const req = createRequire(import.meta.url);
  try {
    return req.resolve(`${entry.pkg}/${entry.bin}`);
  } catch {
    // Development monorepo fallback: resolve sibling npm/platforms/<key>/<bin>
    const here = dirname(fileURLToPath(import.meta.url));
    const localBin = join(here, "..", "..", "platforms", key, entry.bin);
    if (existsSync(localBin)) {
      return localBin;
    }
    process.stderr.write(
      `uidiff: missing native binary package ${entry.pkg}. Reinstall without --omit=optional or set UIDIFF_BIN.\n`,
    );
    process.exit(1);
  }
}

const bin = resolveBinary();
const result = spawnSync(bin, process.argv.slice(2), { stdio: "inherit" });
if (result.error) {
  process.stderr.write(`uidiff: failed to launch ${bin}: ${result.error.message}\n`);
  process.exit(1);
}
process.exit(result.status ?? 1);
