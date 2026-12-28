(function (root) {
  "use strict";

  const mark = /\p{M}/u;
  const upper = /\p{Lu}|\p{Lt}/u;
  const lower = /\p{Ll}/u;
  const clusters = /[^\p{M}]\p{M}*|\p{M}+/gu;
  const hehSequence = "ه\u200c";
  // Presentation forms whose Vazirmatn glyphs also occur in the base letter's GSUB forms.
  const presentation = /[ﭑﭗ-ﭙﭧ-ﭩﭫ-ﭭﭻ-ﭽﮉﮋﮍﮏ-ﮑﮓ-ﮕﮟﮥﮧ-ﮩﮫ-ﮭﮯﮱﯔ-ﯖﯘﯚﯜﯟﯣﯨﯩﯽ-ﯿﺂﺄﺆﺈﺊ-ﺌﺎﺐ-ﺒﺔﺖ-ﺘﺚ-ﺜﺞ-ﺠﺢ-ﺤﺦ-ﺨﺪﺬﺮﺰﺲ-ﺴﺶ-ﺸﺺ-ﺼﺾ-ﻀﻂ-ﻄﻆ-ﻈﻊ-ﻌﻎ-ﻐﻒ-ﻔﻖ-ﻘﻚ-ﻜﻞ-ﻠﻢ-ﻤﻦ-ﻨﻪ-ﻬﻮﻰﻲ-ﻴ]/gu;
  const soraniLetters = text => text.replace(presentation, char => char.normalize("NFKC")).normalize("NFC");
  const capitalize = text => text.replace(/[^ı]+/gu, part => part.toUpperCase());
  const article = /(?:^|[^\p{Script=Arabic}]|[اآأإدذرزژڕوؤۆەء])ال(?!ا)/u;
  const pastArticle = new RegExp(article.source + ".{0,15}$", "su");

  // Transfer accents and mixed case to corresponding letters after an edit.
  function alignment(before, after) {
    const distance = Array.from({ length: before.length + 1 }, (_, i) => [i]);
    for (let j = 1; j <= after.length; j++) distance[0][j] = j;
    for (let i = 1; i <= before.length; i++) {
      for (let j = 1; j <= after.length; j++) {
        distance[i][j] = Math.min(distance[i - 1][j] + 1, distance[i][j - 1] + 1,
          distance[i - 1][j - 1] + Number(before[i - 1] !== after[j - 1]));
      }
    }
    const positions = [];
    let i = before.length, j = after.length;
    while (i && j) {
      const cost = Number(before[i - 1] !== after[j - 1]);
      if (distance[i][j] === distance[i - 1][j - 1] + cost) {
        positions[--i] = --j;
      } else if (distance[i][j] === distance[i - 1][j] + 1) {
        i--;
      } else {
        j--;
      }
    }
    return positions;
  }

  function make(rules, lang) {
    if (lang !== "ckb" && lang !== "kmr") throw new RangeError("Expected ckb or kmr");
    const sorani = lang === "ckb";
    const protectedName = sorani ? "بێهەڵە" : "bêhele";
    const words = sorani ? /(?:(?=\p{L})\p{Script=Arabic}|[\p{M}ـ\u200c\u200d])+/gu
      : /(?:(?=\p{L})\p{Script=Latin}|[\p{M}\u200c\u200d'’ʼ])+/gu;
    const fold = char => sorani ? char.replace(/ھ/gu, "ه") : char === "İ" ? char : char.toLowerCase();
    const codes = rules.codes ?? {};
    const code = char => codes[char] ?? codes[fold(char)];
    const canonical = char => code(char) ?? fold(char);
    const finals = new Map(Object.entries(sorani ? rules.code_finals ?? {} : {}).map(([char, spec]) => [
      char, { right: spec.right, before: new Set(spec.not_after), words: new Set(spec.not_words) },
    ]));
    const mids = new Map(Object.entries(sorani ? rules.code_mids ?? {} : {}).map(([char, spec]) => [
      char, { right: spec.right, contexts: spec.contexts, words: new Set([protectedName, ...(spec.not_words ?? [])]) },
    ]));
    const sequences = (rules.code_seqs ?? []).map(([key, value]) => [
      sorani ? [...key] : key.normalize("NFC").match(clusters), value,
    ])
      .sort((a, b) => b[0].length - a[0].length);
    const wrong = new Map(Object.entries(rules.wrong ?? {}));
    const near = new Map((rules.near ?? []).map(([side, neighbor, word, right]) =>
      [side + " " + neighbor + " " + word, right]));
    const joins = entries => new Map(Object.entries(entries ?? {})
      .map(([word, neighbors]) => [word, new Set(neighbors)]));
    const next = joins(rules.join_next), prev = joins(rules.join_prev);
    const hehRight = rules.code_seqs?.find(([key]) => key === hehSequence)?.[1];

    function middleReplacements(letters, text) {
      if (!mids.size || !letters.some(({ base }) => mids.has(base))) return;
      const replacements = new Map();
      const bases = letters.filter(({ base }) => !mark.test(base[0]));
      // Classify every occurrence against this unchanged stream.
      const original = ["^", ...bases.map(({ base }) => canonical(base))];
      const spelling = original.slice(1).join("");
      const matches = (positions, start) => positions.every((allowed, i) =>
        original[start + i] && allowed.includes(original[start + i]));
      for (const [i, unit] of bases.entries()) {
        const spec = mids.get(unit.base);
        if (!spec || unit.base === "ھ" || spec.words.has(spelling) ||
            /^[\u200c\u200d]$/u.test(bases[i - 1]?.base ?? "") ||
            !/\p{L}/u.test(bases[i + 1]?.base ?? "")) continue;
        if (spec.contexts.some(([before, after]) => matches(before, i + 1 - before.length) &&
            matches(after, i + 2)) && !inForeign(text, unit)) {
          replacements.set(unit, spec.right);
        }
      }
      return replacements;
    }

    function token(match, text) {
      const raw = match[0], start = match.index;
      const letters = Array.from(raw.matchAll(clusters), ({ 0: cluster, index }) => {
        const normalized = sorani ? soraniLetters(cluster) : cluster.normalize("NFC");
        const starter = String.fromCodePoint(normalized.codePointAt(0));
        const base = sorani ? starter : normalized;
        const accents = (cluster.startsWith(base) ? cluster : normalized).slice(base.length);
        return { starter, base, accents, start: start + index, end: start + index + cluster.length };
      });
      const middle = middleReplacements(letters, text);
      const lastIndex = letters.length - 1;
      const last = letters[lastIndex], final = finals.get(last?.base);
      let finalRight;
      if (final && last.base !== "ھ") {
        const key = letters.map(unit => canonical(unit.base)).join("");
        const context = hehRight ? key.split(hehSequence).join(hehRight) : key;
        const before = letters[lastIndex - 1]?.base;
        const previous = before === "\u200c" && letters[lastIndex - 2]?.base === "ه" ? hehRight : canonical(before ?? "");
        const persian = key === "خانه" && /^ م\p{M}*ن/u.test(text.slice(last.end));
        if (!final.before.has(previous) && !final.words.has(context) && !final.words.has(key) &&
            !persian && !inForeign(text, last)) {
          finalRight = final.right;
        }
      }
      const units = [];
      for (let i = 0; i < letters.length;) {
        const first = letters[i];
        const sequence = sequences.find(([key]) => {
          if (sorani && key.join("") === hehSequence) {
            return first.base === "ه" && letters[i + 1]?.base === "\u200c" && !inForeign(text, first);
          }
          return key.every((char, k) => fold(letters[i + k]?.base ?? "") === fold(char));
        });
        const size = sequence ? sequence[0].length : 1;
        const mid = middle?.get(first);
        const accentedCode = !sorani && first.starter !== first.base && code(first.starter);
        const replacement = sequence ? sequence[1] : mid
          ?? (first === last ? finalRight : undefined) ?? code(first.base) ?? (accentedCode || undefined);
        const accents = accentedCode ? first.base.slice(first.starter.length) : first.accents;
        const key = accentedCode && !sequence ? replacement + accents : replacement || first.base;
        units.push({
          ...first, end: letters[i + size - 1].end, markEnd: first.end, replacement, color: mid ? "red" : "blue",
          accents: accents + letters.slice(i + 1, i + size).map(letter => letter.accents).join(""),
          key: mark.test(first.base[0]) ? "" : fold(key),
        });
        i += size;
      }
      const key = !sorani && mark.test(raw[0]) ? raw : units.map(unit => unit.key).join("");
      return { raw, start, end: start + raw.length, key, units };
    }

    function correct(word, right) {
      const capitals = !sorani && upper.test(word.raw);
      const allCaps = capitals && !lower.test(word.raw);
      const title = capitals && upper.test(word.units[0]?.base ?? "")
        && !word.units.slice(1).some(unit => upper.test(unit.base));
      if (allCaps) return capitalize(right);
      if (title) return right.replace(/\p{L}/u, capitalize);
      if (!capitals && !word.units.some(unit => unit.accents || !unit.key || unit.base === "ھ")) return right;
      const out = [...right];
      const positions = alignment(word.units.map(unit => unit.key), out);
      for (const [i, unit] of word.units.entries()) {
        if (positions[i] !== undefined) {
          const j = positions[i];
          if (capitals && upper.test(unit.base)) out[j] = capitalize(out[j]);
          if (unit.base === "ھ" && out[j] === "ه") out[j] = "ھ";
        }
      }
      for (const [i, unit] of word.units.entries()) {
        const accents = unit.key ? unit.accents : unit.base + unit.accents;
        if (!accents) continue;
        if (i === 0 && !unit.key) {
          out[0] = accents + out[0];
          continue;
        }
        let j = i;
        while (j >= 0 && positions[j] === undefined) j--;
        out[positions[j] ?? 0] += accents;
      }
      return out.join("");
    }

    // The optional observer gets original UTF-16 edit offsets and the span the font marks.
    return function fix(text, observe) {
      const tokens = Array.from(text.matchAll(words), match => token(match, text));
      const gaps = new Set(), edits = [];
      function edit(start, end, replacement, color, markStart = start, markEnd = end, unit) {
        edits.push({ event: { start, end, replacement, color, markStart, markEnd }, unit });
      }
      for (const [i, word] of tokens.entries()) {
        const protectedWord = word.key === protectedName;
        let joinAt, right = protectedWord ? undefined : wrong.get(word.key), priority = 0;
        const contexts = [["after", tokens[i + 1], next], ["before", tokens[i - 1], prev]];
        for (const [side, neighbor, joins] of protectedWord ? [] : contexts) {
          if (!neighbor) continue;
          const gap = side === "after" ? word.end : neighbor.end;
          const end = side === "after" ? neighbor.start : word.start;
          if (end !== gap + 1 || text[gap] !== " ") continue;
          const join = joins.get(word.key)?.has(neighbor.key);
          const suggestion = near.get(`${side} ${neighbor.key} ${word.key}`);
          // Longer contexts win, then joins, then following context.
          const score = 2 * neighbor.key.length + Number(Boolean(join));
          if (score <= priority || !join && suggestion === undefined) continue;
          priority = score;
          joinAt = join ? gap : undefined;
          right = suggestion;
        }
        if (joinAt !== undefined) {
          const joined = correct(word, word.key);
          const changed = joined !== word.raw;
          // Two rules can target the same single space.
          if (!gaps.has(joinAt)) {
            edit(changed ? Math.min(word.start, joinAt) : joinAt,
              changed ? Math.max(word.end, joinAt + 1) : joinAt + 1,
              changed ? joined : "", "red", word.start, word.end);
            gaps.add(joinAt);
          } else if (changed) {
            edit(word.start, word.end, joined, "red");
          } else {
            edits.push({ event: { start: joinAt, end: joinAt + 1, replacement: "",
              color: "red", markStart: word.start, markEnd: word.end }, shared: true });
          }
        } else if (right !== undefined) {
          edit(word.start, word.end, right === "" ? null : correct(word, right), "red");
        } else {
          for (const unit of word.units) {
            if (unit.replacement === undefined || unit.base === "ھ") continue;
            const right = !sorani && upper.test(unit.base) ? capitalize(unit.replacement) : unit.replacement;
            edit(unit.start, unit.end, right + unit.accents, unit.color, unit.start, unit.markEnd, unit);
          }
        }
      }
      let fixed = 0, left = 0, from = 0, result = "", guarded;
      for (const { event, unit, shared } of edits) {
        const { start, end, replacement, color } = event;
        if (sorani && color === "blue" && inForeign(text, unit)) {
          // The font inserts red lines before testing adjacent article glyphs for blue marks.
          if (guarded === undefined) {
            guarded = "";
            let cursor = 0;
            for (const { event: red } of edits) {
              if (red.color !== "red") continue;
              guarded += text.slice(cursor, red.markStart) + text.slice(red.markStart, red.markEnd).replace(/[ال]/gu, "ب");
              cursor = red.markEnd;
            }
            guarded += text.slice(cursor);
          }
          if (inForeign(guarded, unit)) continue;
        }
        observe?.(event);
        if (shared) continue;
        if (replacement === null) left++;
        else {
          result += text.slice(from, start) + replacement;
          from = end;
          fixed++;
        }
      }
      return { text: result + text.slice(from), fixed, left };
    };
  }

  function inForeign(text, unit) {
    const letters = part => soraniLetters(part).replace(/\p{M}/gu, "");
    const before = letters(text.slice(Math.max(0, unit.start - 96), unit.start));
    const after = letters(text.slice(unit.markEnd ?? unit.end, unit.end + 96));
    return /[ةإ]/u.test(before.slice(-24) + after.slice(0, 24))
      || pastArticle.test(before) || article.test((unit.base + after).slice(0, 18));
  }

  if (typeof module !== "undefined" && module.exports) module.exports = make;
  else root.makeBehele = make;
})(globalThis);
