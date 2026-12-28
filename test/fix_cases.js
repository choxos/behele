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
      stems: [
        ["میهمان", [2], false], ["بەمیهمان", [4], false], ["بە‌میهمان", [5], false],
        ["مەهدی", [2], false], ["شاه", [2], true], ["بەهرە", [2], true],
      ],
      endings: ["", "ە", "ەکان", "ەکەت", "کان"],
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
      ["before", "roj", "sivarx", "sivarê", "lowercase"],
      ["after", "roj", "mezinx", "mezinê", "lowercase"],
      ["after", "roj", "xalx", "xalê", "lowercase"], ["after", "roj", "xalx", "xalû"],
      ["before", "roj", "fîx", "fêx", "lowercase"],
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
    ["[کوردیی] ١کوردیی", "کوردی ١کوردیی", 1, 0],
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
    ["ئ[ه]م[ه]{ه} م[ه]هس ئھ[ه]م", "ئەمەە مههس ئھەم", 4, 1],
    ["بئهم بەھار ناهێڵێت فەرهاد کەھس کەھ بێهەڵە", "بئهم بەھار ناهێڵێت فەرهاد کەھس کەھ بێهەڵە", 0, 0],
    ["شهر مهم", "شهر مهم", 0, 0],
    ["میهمانێک میهمان[ه]کان م[ه]هدی[ه]کەت ب[ه]میهمان[ه]کان",
      "میهمانێک میهمانەکان مەهدیەکەت بەمیهمانەکان", 5, 0],
    ["بە‌میهمان[ه]کان شاه شاه[ه]کان شاهزادە", "بە‌میهمانەکان شاه شاهەکان شاهزادە", 2, 0],
    ["ب{ه}‌میهمان ب[ه]هرەکان", "بەمیهمان بەهرەکان", 2, 0],
    ["شاه‌زادە پەناگاه‌ بلاه‌ بەه‌ ب{ه}‌هار ئ{ه}‌م", "شاه‌زادە پەناگاه‌ بلاه‌ بەه‌ بەهار ئەم", 2, 0],
    ["العربية.\nه[ه]ر", "العربية.\nهەر", 1, 0],
    ["خانه من\nئێم{ه}", "خانه من\nئێمە", 1, 0],
    ["ورالیاـــ!!!!!!!!!! ه[ه]ر", "ورالیاـــ!!!!!!!!!! هەر", 1, 0],
    ["ئێم{ه}\nالعربية.", "ئێمە\nالعربية.", 1, 0],
    ["کـ[ه]س ک[ه]ـس", "کـەس کەـس", 2, 0],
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
    ["kurdi1 kurdiiiyê ' [kurdi]' ‘[kurdi]’ kurdiʼyê kurdi\u200c \u200ckurdi", "kurdi1 kurdiiiyê ' kurdî' ‘kurdî’ kurdiʼyê kurdi\u200c \u200ckurdi", 2, 0],
    ["zimanê [min] [SE] dibêjim", "zimanê mîn SÊ dibêjim", 2, 0],
    ["roj [sivarx], ROJ [sivarx], roj Sivarx, roj SIVARX, ROJ sivArx",
      "roj sivarê, ROJ sivarê, roj Sivarx, roj SIVARX, ROJ sivArx", 2, 0],
    ["[mezinx] RoJ, mezinX ROJ, [xalx] ROJ, [XALX] roj", "mezinê RoJ, mezinX ROJ, xalê ROJ, XALÛ roj", 3, 0],
    ["ROJ [fîx] ROJ [fi\u0302x] ROJ FI\u0302x ROJ Fîx", "ROJ fêx ROJ fêx ROJ FI\u0302x ROJ Fîx", 2, 0],
    ["@baș baș@ 9baș baș٢ www.baș WWW.baș baș9 baș@example.org ba{ș}",
      "@baș baș@ 9baș baș٢ www.baș WWW.baș baș9 baș@example.org baş", 1, 0],
    ["[Di] kim. Dirêj [tir].", "Dikim. Dirêjtir.", 2, 0],
    ["di  kim\r\ndi\tkim di kimê", "di  kim\r\ndi\tkim di kimê", 0, 0],
    ["[CAWA]  CAWA\u0301 🙂", "ÇAWA  CAWA\u0301 🙂", 1, 0],
    ["ba{ș́} BA{Ș́} ba{s\u0326\u0301}", "baş́ BAŞ́ baş́", 3, 0],
    ["Cawa@example.org https://example.org/cawa cawa.txt cawa9 @cawa #cawa dir/cawa cawa_file .cawa cawa::jibo",
      "Cawa@example.org https://example.org/cawa cawa.txt cawa9 @cawa #cawa dir/cawa cawa_file .cawa cawa::jibo", 0, 0],
    ["`cawa = jibo`\n```\ncawa kurdi\n```\n[cawa] cawa’yê",
      "`cawa = jibo`\n```\ncawa kurdi\n```\nçawa cawa’yê", 1, 0],
    ["Di kim9. Di @kim. A <cawa title=jibo>.", "Di kim9. Di @kim. A <cawa title=jibo>.", 0, 0],
    ["Bêhele zimanê BÊHELE", "Bêhele zimanê BÊHELE", 0, 0],
    ["́kurdi zimanê ́min", "́kurdi zimanê ́min", 0, 0],
  ],
};

function inspect(fix, text) {
  const events = [];
  const result = fix(text, event => events.push(event));
  return { ...result, events, protected: fix.protectedSpans(text) };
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
    const { start, end, markStart, markEnd, replacement, color, kind } = event;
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
        const code = kind === "code" && /^[\p{M}\u200c\u200d]+$/u.test(
          text.slice(start, markStart) + text.slice(markEnd, end));
        assert.ok(join || code || color === "blue" && /^[\p{M}\u200c\u200d]+$/u.test(text.slice(markEnd, end)),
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
  const api = make;
  const selective = "🙂 cawa jibo seco";
  const edits = api.changes(selective, seeds.kmr, "kmr");
  assert.deepEqual(edits.map(({ start, end, original, replacement, kind }) =>
    [start, end, original, replacement, kind]), [
    [3, 7, "cawa", "çawa", "word"], [8, 12, "jibo", "ji bo", "split"],
    [13, 17, "seco", null, "word"],
  ]);
  assert.equal(api.fix(selective, seeds.kmr, "kmr", change => change.kind === "split"), "🙂 cawa ji bo seco");
  const chain = { wrong: { "first": "second", "second": "third", "cawa": "çawa" } };
  assert.equal(api.fix("first cawa", chain, "kmr"), "first çawa");
  assert.equal(api.changes("first", chain, "kmr")[0].replacement, null);
  const sorani = { ...seeds.ckb, initial_reh: true, remove_zwnj: true,
    wrong: { ...seeds.ckb.wrong, "ڕؤژ": "ڕۆژ", "ڕۆژەڵاتی": "ڕۆژهەڵاتی" } };
  for (const [input, expected] of [
    ["رؤژ روسیا ر بەراستی وراستی", "ڕۆژ ڕوسیا ر بەراستی وراستی"],
    ["شاه‌زادە بێ‌لایەن دە‌چم زۆری‌ ١٥٠‌ەم", "شاهزادە بێلایەن دەچم زۆری ١٥٠ەم"],
    ["ئه‌م ‌رۆژ رۆژه‌ڵاتی", "ئەم ڕۆژ ڕۆژهەڵاتی"],
    ["من در تهران زندگی می‌کنم.", "من در تهران زندگی می‌کنم."],
    ["🙂‌🙂 https://example.org/رۆما @رۆژ رۆما‍", "🙂‌🙂 https://example.org/رۆما @رۆژ ڕۆما‍"],
  ]) {
    assert.equal(api.fix(input, sorani, "ckb"), expected);
    assert.equal(api.fix(expected, sorani, "ckb"), expected);
  }
  const [joiner] = api.changes("شاه‌زادە", sorani, "ckb");
  assert.deepEqual([joiner.original, joiner.replacement, joiner.kind], ["ه‌", "ه", "code"]);
	const [combined] = api.changes("رۆژه‌ڵاتی", sorani, "ckb");
	assert.deepEqual([combined.original, combined.replacement, combined.kind], ["رۆژه‌ڵاتی", "ڕۆژهەڵاتی", "code"]);
  const regional = { ...sorani, regional: { foreign: ["می", "میشه"],
    join: { "یە کە": "یەکە", "ده رمان": "دەرمان", "هه میشه": "هەمیشە" } } };
  for (const [input, expected] of [
    ["میه‌مانێک میه‌مانەکان می‌همان", "میهمانێک میهمانەکان میهمان"],
    ["‌", ""],
    ["العربية. ههر", "العربية. هەر"],
    ["ئەم رۆژە. العربية.", "ئەم ڕۆژە. العربية."],
    ["خانه ما. دل من.", "خانه ما. دل من."],
    ["«نمونە»یە کە", "«نمونە»یە کە"],
    ["(نمونە)یە کە", "(نمونە)یە کە"],
    ["ده رمان. هه میشه.", "دەرمان. هەمیشە."],
  ]) {
    assert.equal(api.fix(input, regional, "ckb"), expected);
    assert.equal(api.fix(expected, regional, "ckb"), expected);
  }
  assert.equal(api.fix("Di Kim. Di kim. di kim", seeds.kmr, "kmr"), "Di Kim. Dikim. dikim");
  const dates = { near: [["after", "0", "سالی", "ساڵی"]] };
  assert.equal(api.fix("سالی ١٩٩٩ سالی 2024 سالی (۱۴۰۳) سالی هایفرۆن", dates, "ckb"),
    "ساڵی ١٩٩٩ ساڵی 2024 ساڵی (۱۴۰۳) سالی هایفرۆن");
  const names = { wrong: { guzan: "gûzan", iranê: "îranê" }, wrong_lowercase: ["guzan"] };
  assert.equal(api.fix("guzan Guzan GUZAN Iranê", names, "kmr"), "gûzan Guzan GUZAN Îranê");
  const neighbors = { near: [
    ["before", "گوڵ", "بەس", "بەش"], ["after", "کوڕ", "بەس", "بەل"],
    ["before", "دەنگ", "بەس", "بەش"],
  ], near_prefer_left: { "بەس": ["دەنگ"] } };
  assert.deepEqual(api.changes("گوڵ بەس کوڕ", neighbors, "ckb"), [
    { start: 4, end: 7, original: "بەس", replacement: null, kind: "neighbor" },
  ]);
  assert.equal(api.fix("دەنگ بەس کوڕ", neighbors, "ckb"), "دەنگ بەش کوڕ");
  const root = process.argv[2] ?? path.join(__dirname, "..");
  let failures = 0;
  for (const [lang, cases] of Object.entries(builtIn)) {
    const seed = make(seeds[lang], lang);
    for (const [marked, text, fixed, left] of cases) {
      assert.deepEqual(checkMarked(seed, marked), { text, fixed, left }, marked);
      assert.equal(seed(text).text, text, marked);
    }
    console.log(`${lang}: ${cases.length} built-in cases passed`);
    const fixture = path.join(root, "test", `cases_${lang}.json`);
    const ruleFile = path.join(root, "rules", `${lang}.json`);
    if (!fs.existsSync(fixture) || !fs.existsSync(ruleFile)) {
      console.error(`${lang}: missing shared test inputs (need ${fixture} and ${ruleFile})`);
      failures++;
      continue;
    }
    const rules = JSON.parse(fs.readFileSync(ruleFile, "utf8"));
    const fix = make(rules, lang);
    if (lang === "ckb" && rules.regional) {
      const exact = [
        ["انوسم", "ئەنووسم"],
        ["انوسێ", "ئەنووسێ"],
        ["اچم، ازانم، اکەین", "ئەچم، ئەزانم، ئەکەین"],
        ["ایمە، ایستا ئەنووسم، أگەر", "ئێمە، ئێستا ئەنووسم، ئەگەر"],
        ["ئێمە ئەوە بکم.", "ئێمە ئەوە بکەم."],
        ["ئه و، له گه ل گه وره هونه ر", "ئەو، لەگەڵ گەورە هونەر"],
        ["حه سه ن، ده ست خوش", "حەسەن، دەست خۆش"],
        ["هه ر بژی. دنگت خوش.", "هەر بژی. دەنگت خۆش."],
        ["بئ، بؤ، بةراستي، دةست", "بێ، بۆ، بەڕاستی، دەست"],
        ["ئە نووسم، نا زانم، ب نووسم", "ئەنووسم، نازانم، بنووسم"],
        ["آژوونە", "ئاژوونە"],
        ["اڵۆڕە", "اڵۆڕە"],
      ];
      if (rules.regional.terminal_be) exact.push(
        ["تۆ بو من گوتت.", "تۆ بۆ من گوتت."],
        ["ئەو لە ماڵەوە بو، دوای ئەوە هاتە دەرەوە.", "ئەو لە ماڵەوە بوو، دوای ئەوە هاتە دەرەوە."],
        ["بونی و نەبونەوە", "بوونی و نەبوونەوە"],
        ["ئەم هەلە لەدەست مەدە.", "ئەم هەلە لەدەست مەدە."],
        ["ئەنوسم ئەلێم ئەروم", "ئەنووسم ئەڵێم ئەڕۆم"],
        ["هةية بةرهةم", "هەیە بەرهەم"],
        ["بةکارهینانی", "بەکارهێنانی"],
        ["وه ک، نه ک، که م", "وەک، نەک، کەم"],
      );
      for (const [input, right] of exact) {
        assert.equal(fix(input).text, right, input);
        assert.equal(fix(right).text, right, right);
      }
      assert.equal(fix.plan("اڵۆڕە")[0].replacement, null);
      if (rules.regional.terminal_be) {
        for (const left of ["ئەوە", "چی", "کوێ", "کێ"]) {
          const cases = [
            ...["من", "تۆ", "ئێمە", "ئێوە", "ئەوان", "خۆم", "خۆت", "خۆی", "خۆمان", "خۆتان", "خۆیان"]
              .map(word => [` ${word}`, "بۆ"]),
            ...["کە", "لە", "و", "بە", "کاتێک", "تا", "دوای"].map(word => [` ${word}`, "بوو"]),
            ["", "بوو"], [".", "بوو"], [" ، من", "بوو"], ["؟", "بوو"],
            [" ئەو", left === "کێ" ? "بوو" : null],
            [" هات", left === "کێ" ? "بوو" : null],
          ];
          for (const [suffix, replacement] of cases) {
            const input = `${left} بو${suffix}`;
            const result = `${left} ${replacement ?? "بو"}${suffix}`;
            const event = fix.plan(input).find(row => row.markStart === left.length + 1);
            assert.equal(event?.color, "red", input);
            assert.equal(event?.replacement, replacement, input);
            assert.equal(fix(input).text, result, input);
            assert.equal(fix(result).text, result, input);
          }
        }
      }
    }
    const casesWithRules = JSON.parse(fs.readFileSync(fixture, "utf8"));
    let failed = 0;
    for (const marked of casesWithRules) {
      try {
        const result = checkMarked(fix, marked);
        assert.equal(fix(result.text).text, result.text);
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
