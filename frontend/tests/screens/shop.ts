import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const MAKE = `
from milao import demo
from milao.config import get_settings
from milao.db import connect
from milao.matching.matcher import Model

settings = get_settings()
engine, sessions = connect(settings)
with sessions.begin() as session:
    demo.reset(session, settings, Model.load())
engine.dispose()
`;

/** Makes the invented shop once. Each worker then starts from its own copy. */
export default function setup(): () => void {
  const folder = mkdtempSync(join(tmpdir(), "milao-shop-"));
  const file = join(folder, "shop.db");
  execFileSync(process.env.MILAO_PYTHON ?? "python", ["-c", MAKE], {
    cwd: folder,
    stdio: "inherit",
    env: {
      ...process.env,
      PYTHONPATH: resolve(import.meta.dirname, "../../../backend"),
      DATABASE_URL: `sqlite:///${file.replaceAll("\\", "/")}`,
      MILAO_DEMO: "1",
    },
  });
  process.env.MILAO_READY_SHOP = file;
  return () => rmSync(folder, { recursive: true, force: true });
}
