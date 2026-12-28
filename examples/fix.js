// node examples/fix.js ckb "ئێمه کتێب دەخوێنین."
// node examples/fix.js kmr "Çîrok ji sê beşan pêk te."
const fs = require("node:fs");
const path = require("node:path");
const make = require("../docs/fix.js");

const [lang, text, ...extra] = process.argv.slice(2);
if (!["ckb", "kmr"].includes(lang) || text === undefined || extra.length) {
  console.error('Usage: node examples/fix.js ckb|kmr "text"');
  process.exitCode = 2;
} else {
  const file = path.join(__dirname, "../rules", lang + ".json");
  const rules = JSON.parse(fs.readFileSync(file, "utf8"));
  const result = make(rules, lang)(text);
  process.stdout.write(result.text);
  console.error(`${result.fixed} fixed; ${result.left} marked without a correction`);
}
