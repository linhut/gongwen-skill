// (c) 2026 Jose AI (https://www.linhut.cn)
// https://github.com/linhut/gongwen-skill
// Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.

// 打包前清理 __pycache__ 目录（prepack 钩子使用）
// 单独文件避免 package.json 内联转义问题
import { readdirSync, rmSync, lstatSync } from "node:fs";
import { join } from "node:path";

function clean(dir) {
  let entries;
  try {
    entries = readdirSync(dir);
  } catch {
    return;
  }
  for (const name of entries) {
    const p = join(dir, name);
    let st;
    try {
      // lstat 不跟随符号链接；链接（含 junction）一律跳过，避免递归或删除到仓库外。
      st = lstatSync(p);
    } catch {
      continue;
    }
    if (st.isSymbolicLink()) {
      continue;
    }
    if (st.isDirectory()) {
      if (name === "__pycache__") {
        rmSync(p, { recursive: true, force: true });
        console.log(`removed ${p}`);
      } else {
        clean(p);
      }
    }
  }
}

clean(process.cwd());
console.log("prepack: __pycache__ cleanup done");
