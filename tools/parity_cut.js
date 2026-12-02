#!/usr/bin/env node
/* 前后端切点一致性 —— 前端侧。
 *
 * 做法：从 index.html 里**抽取** insertCut 及其依赖，用 node 直接算，
 * 不往生产代码里塞测试钩子（钩子一旦漏删就是线上事故）。
 *
 * 用法: node tools/parity_cut.js <payload.json>
 *   payload.json: {"texts": ["...", ...]}
 * 输出: {"rows": [[text, atWord, cut], ...]}
 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');

// 从 HTML 里取出所有 <script> 正文
const scripts = [];
const re = /<script[^>]*>([\s\S]*?)<\/script>/g;
let m;
while ((m = re.exec(html)) !== null) scripts.push(m[1]);
const js = scripts.join('\n');

/* 抽取一段声明：从 `startMarker` 开始，到语句结束。
 *
 * 坑（2026-11-22）：原来直接 `indexOf(';')` 找结尾，
 * 但字符串字面量**内部**也有 ASCII 分号 ——
 *   var FARS_GROUP_END_STRONG = '。！？；…\n\r.!?;';
 *                             ↑ 这个 ';' 在引号里，不是语句结束
 * → 截出来的片段引号不闭合 → new Function 报 SyntaxError。
 *
 * 坑 2：改成跟踪引号状态后还是错。因为 FARS_WORD_RE 是**正则字面量**：
 *   /[...](?:[.'\u2019\-][A-Za-z0-9]+)*|\S/g;
 *               ↑ 这里的 ' 让扫描器误判为字符串开头，一路吞到 47 行
 *
 * 最终方案：**var 声明一律按行截取**（四张表都是单行声明），
 * 不做引号/正则的词法分析 —— 简单且不会错。 */
function extract(startMarker, kind) {
  const i = js.indexOf(startMarker);
  if (i < 0) throw new Error('找不到: ' + startMarker);
  if (kind === 'var') {
    const nl = js.indexOf('\n', i);
    const end = nl < 0 ? js.length : nl;
    return js.slice(i, end).trim();
  }
  // function：配对大括号
  const b = js.indexOf('{', i);
  if (b < 0) throw new Error('找不到函数体: ' + startMarker);
  let depth = 0;
  for (let k = b; k < js.length; k++) {
    const ch = js[k];
    if (ch === '{') depth++;
    else if (ch === '}') {
      depth--;
      if (depth === 0) return js.slice(i, k + 1);
    }
  }
  throw new Error('大括号不配对: ' + startMarker);
}

const parts = [
  extract('var FARS_WORD_RE', 'var'),
  extract('var FARS_GROUP_END_STRONG', 'var'),
  extract('var FARS_GROUP_END_WEAK', 'var'),
  extract('var FARS_GROUP_OPEN', 'var'),
  extract('var FARS_CONTINUATION', 'var'),
  extract('function isCJKChar', 'fn'),
  extract('function wordTokens', 'fn'),
  extract('function insertCut', 'fn'),
].join('\n\n');

// eslint-disable-next-line no-eval
const factory = new Function(parts + '\nreturn {wordTokens: wordTokens, insertCut: insertCut};');
const api = factory();

const payload = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const rows = [];
for (const text of payload.texts) {
  const toks = api.wordTokens(text);
  for (let w = 0; w <= toks.length; w++) {
    rows.push([text, w, api.insertCut(text, w)]);
  }
}
process.stdout.write(JSON.stringify({ rows: rows }));
