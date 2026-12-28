// node test/fix_cases.js [ROOT]
const { strict: assert } = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const make = require("../docs/fix.js");

const seeds = {
  ckb: {
    codes: { "ي": "ی", "ك": "ک", "ى": "ی" },
    code_seqs: [["ه\u200c", "ە"]],
    code_finals: { "ه": { right: "ە", not_after: ["ا", "ە"], not_words: ["گوناه", "الله", "بەه", "بەره"] } },
    code_mids: { "ه": {
      right: "ە",
      contexts: [
        [["^", "ئ"], ["مه"]], [["ک"], ["س"]], [["د"], ["ک"]], [["^", "ه"], ["ر"]],
        [["ه"], ["م"]], [["ل"], ["گ"]], [["گب"], ["ڵ"]], [["گ"], ["و"]], [["شرم"], ["رم"]],
        [["م"], ["ه"]], [["ە"], ["س"]], [["ێ"], ["ە"]],
      ],
      not_words: ["شهر", "مهم"],
    } },
    wrong: { "کوردیی": "کوردی", "بسپاس": "", "مەهو": "مەهۆ", "دەنەون": "دەنوون", "بێهەڵە": "",
      "کەسیی": "کەسی", "ئەگهر": "ئەگەر", "دەنەوەوە": "دەنوەوە", "مندال": "منداڵ" },
    near: [["before", "زمانی", "کور", "کوڕ"], ["after", "ئازاد", "گول", "گوڵ"],
      ["before", "ئەوە", "کور", "کوڕ"], ["before", "کەس", "کور", "کوڕ"]],
    join_next: { "دە": ["چم"] }, join_prev: { "تر": ["گەورە"] },
  },
  kmr: {
    codes: { "ș": "ş" },
    wrong: { jibo: "ji bo", kurdi: "kurdî", kurdii: "kurdî", cawa: "çawa", seco: "",
      azadı: "azadî", "rojbaşx": "rojbaş", bêhele: "behele" },
    near: [["before", "zimanê", "min", "mîn"], ["after", "dibêjim", "se", "sê"],
      ["before", "zimanê", "bêhele", "behele"]],
    join_next: { di: ["kim"] }, join_prev: { tir: ["dirêj"] },
  },
};
const builtIn = {
  ckb: [
    ["{ك}ورد{ي} [بسپاس]", "کوردی بسپاس", 2, 1],
    ["[كوردیی]، [کوردیی]", "کوردی، کوردی", 2, 0],
    ["زمانی [کور]؛ [گول] ئازاد.", "زمانی کوڕ؛ گوڵ ئازاد.", 2, 0],
    ["دە  چم دە\u00a0چم دە\nچم", "دە  چم دە\u00a0چم دە\nچم", 0, 0],
    ["[دە] چم. گەورە [تر]", "دەچم. گەورەتر", 2, 0],
    ["دَە چم\u200cە\nگەورە [تِر]", "دَە چم\u200cە\nگەورەتِر", 1, 0],
    ["[مەھُو]", "مەھُۆ", 1, 0],
    ["گ{ه}\u200cڵ", "گەڵ", 1, 0],
    ["گ{هُ}\u200cڵ", "گەُڵ", 1, 0],
    ["القاضي مدينة", "القاضي مدينة", 0, 0],
    ["كـالله ـالله", "كـالله ـالله", 0, 0],
    ["{ك}ـمال", "کـمال", 1, 0],
    ["[کوردیی] ١[کوردیی]", "کوردی ١کوردی", 2, 0],
    ["ناکوردیی کوردییە کوردیی\u200c \u200cکوردیی", "ناکوردیی کوردییە کوردیی\u200c \u200cکوردیی", 0, 0],
    ["[دَەنَەون]  \t🙂", "دَەنَوون  \t🙂", 1, 0],
    ["ئ{ه}\u200cم{ه}\u200c ئێم{ه} ئ{ه}\u200cو{ه} نی{ه} ئ{ه}\u200cمڕۆک{ه}", "ئەمە ئێمە ئەوە نیە ئەمڕۆکە", 8, 0],
    ["ئێم{ه}، (نی{هُ})", "ئێمە، (نیەُ)", 2, 0],
    ["ئێم{ه}X", "ئێمەX", 1, 0],
    ["ئێمه\u200d ئێمهک شاھ شاه گوناه پەناه بەه بەھ الله", "ئێمه\u200d ئێمهک شاھ شاه گوناه پەناه بەه بەھ الله", 0, 0],
    ["بەەه ب{ه}\u200cه", "بەەه بەه", 1, 0],
    ["بەره نابەر{ه}", "بەره نابەرە", 1, 0],
    ["[ده] چم. گ{ه}\u200cور{ه} [تر].", "دەچم. گەورەتر.", 4, 0],
    ["[دَه\u200c] چم. دە چمێ دەکرێ.", "دَەچم. دە چمێ دەکرێ.", 1, 0],
    ["ک[ه]س [ئه\u200cگهر] [دەنەوەوه]", "کەس ئەگەر دەنوەوە", 3, 0],
    ["ئ[ه]م د[ه]کات ه[ه]ر ل[ه]گ[ه]ڵ ب[ه]ڵام", "ئەم دەکات هەر لەگەڵ بەڵام", 6, 0],
    ["ئ[ه][ه]م", "ئەەم", 2, 0],
    ["ئ[ه]م[ه]{ه} م[ه]هس ئھ[ه]م", "ئەمەە مەهس ئھەم", 5, 0],
    ["بئهم بەھار ناهێڵێت فەرهاد کەھس کەھ بێهەڵە", "بئهم بەھار ناهێڵێت فەرهاد کەھس کەھ بێهەڵە", 0, 0],
    ["شهر مهم", "شهر مهم", 0, 0],
    ["{ك}[هُ]س ک[ه]س{ه} ئ{ه}\u200cمک[ه]س", "کەُس کەسە ئەمکەس", 6, 0],
    ["[کهسیی] ک[ه]س [کور]", "کەسی کەس کوڕ", 3, 0],
    ["گ[ه]ور{ه} [تر]", "گەورەتر", 3, 0],
    ["ک{ه}\u200cس کەھس ک[ه]س", "کەس کەھس کەس", 2, 0],
    ["کهس مدينة", "کهس مدينة", 0, 0],
    ["والا ک[ه]س", "والا کەس", 1, 0],
    ["{ك} [مندال]", "ک منداڵ", 2, 0],
    ["ئ{ه}\u200cو{ه} [کور]", "ئەوە کوڕ", 3, 0],
    ["«خانه من» «خانَه مَنم» «والله»", "«خانه من» «خانَه مَنم» «والله»", 0, 0],
    ["ئێمه و ئه\u200cو؛ مدينة. ئێمه والقاضي", "ئێمه و ئه\u200cو؛ مدينة. ئێمه والقاضي", 0, 0],
    ["الله!!!!!!!!!!!ئێمه الله!!!!!!!!!!!!ئێم{ه}", "الله!!!!!!!!!!!ئێمه الله!!!!!!!!!!!!ئێمە", 1, 0],
    ["بەھ\u200cار بەهار ناهێڵێت", "بەھ\u200cار بەهار ناهێڵێت", 0, 0],
    ["{ه}\u200cهر ه\u200dهر", "ەهر ه\u200dهر", 1, 0],
    ["ئێم{ﻪ} ک[ﻬ]س ﻟ{ﻪ} {ﻛ}وردﻯ", "ئێمە کەس ﻟە کوردﻯ", 4, 0],
  ],
  kmr: [
    ["[jibo] [Jibo] [JIBO]", "ji bo Ji bo JI BO", 3, 0],
    ["[kurdi] [Kurdi] [KURDI] [kurDi]", "kurdî Kurdî KURDÎ kurDî", 4, 0],
    ["KURDİ KURDı AZADI [Azadı]", "KURDİ KURDı AZADI Azadî", 1, 0],
    ["AZADI Azadi azadi [azadı] [KURDI] KURDI\u0307", "AZADI Azadi azadi azadî KURDÎ KURDI\u0307", 2, 0],
    ["ba{ș} BA{Ș} [rojbașx] [Seco]", "baş BAŞ rojbaş Seco", 3, 1],
    ["[kurdi]1 kurdiiiyê kurdi' kurdi’ kurdiʼ kurdi\u200c \u200ckurdi", "kurdî1 kurdiiiyê kurdi' kurdi’ kurdiʼ kurdi\u200c \u200ckurdi", 1, 0],
    ["zimanê [min] [SE] dibêjim", "zimanê mîn SÊ dibêjim", 2, 0],
    ["[Di] kim. Dirêj [tir].", "Dikim. Dirêjtir.", 2, 0],
    ["di  kim\r\ndi\tkim di kimê", "di  kim\r\ndi\tkim di kimê", 0, 0],
    ["[CAWA]  CAWA\u0301 🙂", "ÇAWA  CAWA\u0301 🙂", 1, 0],
    ["ba{ș́} BA{Ș́} ba{s\u0326\u0301}", "baş́ BAŞ́ baş́", 3, 0],
    ["Bêhele zimanê BÊHELE", "Bêhele zimanê BÊHELE", 0, 0],
    ["́kurdi zimanê ́min", "́kurdi zimanê ́min", 0, 0],
  ],
};

function inspect(fix, text) {
  const events = [];
  const result = fix(text, event => events.push(event));
  return { ...result, events };
}

const ignored = /[\p{M}\u200c\u200d]/u;
function alphabetMask(text, start, end, color, mask) {
  for (let i = start; i < end;) {
    const char = String.fromCodePoint(text.codePointAt(i));
    if (!ignored.test(char)) {
      assert.ok(!mask[i], `Repeated mark at ${i}`);
      mask[i] = color;
    }
    i += char.length;
  }
}

function checkMarked(fix, annotated) {
  let text = "", color = "";
  const expected = [];
  for (const char of annotated) {
    if (char === "[" || char === "{") color = char === "[" ? "red" : "blue";
    else if (char === "]" || char === "}") color = "";
    else {
      if (color && !ignored.test(char)) expected[text.length] = color;
      text += char;
    }
  }
  expected.length = text.length;
  const result = inspect(fix, text);
  const actual = Array(text.length);
  const edits = new Map();
  let left = 0;
  for (const event of result.events) {
    const { start, end, markStart, markEnd, replacement, color } = event;
    alphabetMask(text, markStart, markEnd, color, actual);
    if (replacement === null) {
      left++;
    } else {
      assert.notEqual(text.slice(start, end), replacement, "A counted fix must change text");
      if (start < markStart || end > markEnd) {
        // A sequence can consume its trailing join control. A join removes one adjacent space.
        const join = color === "red" && (
          (start === markEnd || end === markStart) && text.slice(start, end) === " " && replacement === "" ||
          start === markStart - 1 && end === markEnd && text[start] === " " ||
          start === markStart && end === markEnd + 1 && text[markEnd] === " ");
        assert.ok(join || color === "blue" && /^[\p{M}\u200c\u200d]+$/u.test(text.slice(markEnd, end)),
          "Edit leaves the marked span");
      }
      edits.set(start, event);
    }
  }
  assert.deepEqual(actual, expected, annotated);
  let rebuilt = "", from = 0;
  for (const { start, end, replacement } of edits.values()) {
    assert.ok(start >= from, "Overlapping edits");
    rebuilt += text.slice(from, start) + replacement;
    from = end;
  }
  assert.equal(result.text, rebuilt + text.slice(from));
  assert.equal(result.fixed, edits.size);
  assert.equal(result.left, left);
  return { text: result.text, fixed: result.fixed, left: result.left };
}

if (require.main === module) {
  const root = process.argv[2] ?? path.join(__dirname, "..");
  let failures = 0;
  for (const [lang, cases] of Object.entries(builtIn)) {
    const seed = make(seeds[lang], lang);
    for (const [marked, text, fixed, left] of cases) {
      assert.deepEqual(checkMarked(seed, marked), { text, fixed, left }, marked);
    }
    console.log(`${lang}: ${cases.length} built-in cases passed`);
    const fixture = path.join(root, "test", `cases_${lang}.json`);
    const ruleFile = path.join(root, "rules", `${lang}.json`);
    if (!fs.existsSync(fixture) || !fs.existsSync(ruleFile)) {
      console.error(`${lang}: missing shared test inputs (need ${fixture} and ${ruleFile})`);
      failures++;
      continue;
    }
    const fix = make(JSON.parse(fs.readFileSync(ruleFile, "utf8")), lang);
    const casesWithRules = JSON.parse(fs.readFileSync(fixture, "utf8"));
    let failed = 0;
    for (const marked of casesWithRules) {
      try {
        checkMarked(fix, marked);
      } catch (err) {
        console.error(`${lang} FAIL ${JSON.stringify(marked)}\n${err.message}`);
        failed++;
      }
    }
    failures += failed;
    console.log(`${lang}: ${casesWithRules.length - failed}/${casesWithRules.length} shared cases passed`);
  }
  process.exitCode = Number(failures > 0);
}

module.exports = { seeds, inspect };
