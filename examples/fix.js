/*
Copyright (c) 2026 Ahmad Sofi-Mahmudi (Bêhele)
Copyright (c) 2026 Mehdi Allahyari (Ghalatyab)
MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/
(function (root) {
"use strict";

const mark = /\p{M}/u;
const upper = /\p{Lu}|\p{Lt}/u;
const lower = /\p{Ll}/u;
const clusters = /[^\p{M}]\p{M}*|\p{M}+/gu;
const hehSequence = "ه\u200c";
const presentation = /[ﭑﭗ-ﭙﭧ-ﭩﭫ-ﭭﭻ-ﭽﮉﮋﮍﮏ-ﮑﮓ-ﮕﮟﮥﮧ-ﮩﮫ-ﮭﮯﮱﯔ-ﯖﯘﯚﯜﯟﯣﯨﯩﯽ-ﯿﺂﺄﺆﺈﺊ-ﺌﺎﺐ-ﺒﺔﺖ-ﺘﺚ-ﺜﺞ-ﺠﺢ-ﺤﺦ-ﺨﺪﺬﺮﺰﺲ-ﺴﺶ-ﺸﺺ-ﺼﺾ-ﻀﻂ-ﻄﻆ-ﻈﻊ-ﻌﻎ-ﻐﻒ-ﻔﻖ-ﻘﻚ-ﻜﻞ-ﻠﻢ-ﻤﻦ-ﻨﻪ-ﻬﻮﻰﻲ-ﻴ]/gu;
const soraniLetters = text => text.replace(presentation, char => char.normalize("NFKC")).normalize("NFC");
const lamAlef = /[ﻵ-ﻼ]/u;
const spelling = base => lamAlef.test(base) ? base.normalize("NFKC") : base;
const capitalize = text => text.replace(/[^ı]+/gu, part => part.toUpperCase());
const article = /(?:^|[^\p{Script=Arabic}]|[اآأإدذرزژڕوؤۆەء])ال(?!ا)/u;
const pastArticle = new RegExp(article.source + ".{0,15}$", "u");
const paragraph = /[^\r\n\u2028\u2029]+/gu;
const sentence = /[.!?؟](?=\s|$)/gu;
const closing = /[)\]}"'»”’]/u;
const apostrophe = /^['’]+|['’]+$/gu;
const unsafe = /[@#_/\\\p{N}`=|]|[\p{L}\p{M}][.:+][\p{L}\p{M}]|::|->|\p{L}\([^)]*\)|^(?:--|\.|<)\p{L}/u;
const instances = new WeakMap();

const numeral = /^["(«“]*\p{Nd}[\p{Nd}٬٫]*(?=\u200c+\p{Script=Arabic})/u;
const letter = /\p{L}/u;
function protectedSpans(text, suffixes) {
	const spans = [];
	const add = ({ index, 0: token }) => spans.push([index, index + token.length]);
	let open;
	for (const match of text.matchAll(/`+/gu)) {
		if (!open) {
			if (match.index && /[\p{L}\p{M}\p{N}]/u.test(text[match.index - 1])) continue;
			open = match;
		} else if (open[0] === match[0]) {
			spans.push([open.index, match.index + match[0].length]);
			open = undefined;
		}
	}
	if (open?.[0].length >= 3) spans.push([open.index, text.length]);
	for (const match of text.matchAll(/<\/?[\p{L}_][^>\r\n]*>/gu)) add(match);
	for (const m of text.matchAll(/\S+/gu)) {
		if (unsafe.test(suffixes ? m[0].replace(numeral, "") : m[0])) add(m);
	}
	return spans.sort((a, b) => a[0] - b[0]);
}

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
		const row = distance[i], prev = distance[i - 1];
		if (row[j] === prev[j - 1] + Number(before[i - 1] !== after[j - 1])) {
			positions[--i] = --j;
		} else if (row[j] === prev[j] + 1) {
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
	const reh = sorani && rules.initial_reh, zwnj = sorani && rules.remove_zwnj;
	const protect = text => protectedSpans(text, zwnj);
	const protectedName = sorani ? "بێهەڵە" : "bêhele";
	const words = sorani ? /(?:\p{Nd}+(?=\u200c))?(?:(?=\p{L})\p{Script=Arabic}|[\p{M}ـ\u200c\u200d])+/gu
		: /(?:(?=\p{L})\p{Script=Latin}|[\p{M}\u200c\u200d'’ʼ])+/gu;
	const fold = char => sorani ? char.replace(/ھ/gu, "ه") : char === "İ" ? char : char.toLowerCase();
	const codes = rules.codes ?? {};
	const code = char => codes[char] ?? codes[fold(char)];
	const canonical = char => code(char) ?? fold(char);
	const hehs = (data, extra = []) => new Map(Object.entries(sorani ? data ?? {} : {}).map(([char, spec]) => [
		char, { ...spec, before: new Set(spec.not_after), words: new Set([...extra, ...(spec.not_words ?? [])]) },
	]));
	const finals = hehs(rules.code_finals), mids = hehs(rules.code_mids, [protectedName]);
	const sequences = (rules.code_seqs ?? []).map(([key, value]) => [
		sorani ? [...key] : key.normalize("NFC").match(clusters), value,
	])
		.sort((a, b) => b[0].length - a[0].length);
	const wrong = new Map(Object.entries(rules.wrong ?? {}));
	const lowercaseWords = new Set(rules.wrong_lowercase);
	const preferLeft = new Map(Object.entries(rules.near_prefer_left ?? {})
		.map(([word, cues]) => [word, new Set(cues)]));
	const between = new Map((rules.near_between ?? []).map(([left, word, right, fix]) =>
		[`${left} ${word} ${right}`, fix]));
	const numericWords = new Set((rules.near ?? [])
		.filter(([side, neighbor]) => side === "after" && neighbor === "0").map(row => row[2]));
	const near = new Map((rules.near ?? []).map(([side, neighbor, word, right, condition, ...extra]) => {
		if (extra.length || (condition !== undefined && condition !== "lowercase")) {
			throw new RangeError("Invalid near row");
		}
		return [`${side} ${neighbor} ${word}${condition ? " lowercase" : ""}`, right];
	}));
	const joins = entries => new Map(Object.entries(entries ?? {})
		.map(([word, neighbors]) => [word, new Set(neighbors)]));
	const next = joins(rules.join_next), prev = joins(rules.join_prev);
	const region = sorani && rules.regional;
	const syllables = new Map(Object.entries(region?.join ?? {}));
	const cues = new Set((region?.foreign ?? []).map(word => [...word].map(canonical).join("")));
	const prefixes = region?.foreign_prefixes ?? [];
	for (const word of [...cues]) for (const prefix of prefixes) cues.add(prefix + word);
	const keeps = (region?.keep_contexts ?? []).map(([left, word, right]) =>
		[left, word, right ? right.split(" ") : []]);
	const initialOK = new Set(region?.keep_initial);
	const hehRight = rules.code_seqs?.find(([key]) => key === hehSequence)?.[1];
	const vowelKey = word => word.replaceAll("ه", "ە");
	const spec = rules.code_mids?.["ه"];
	const endings = new Set(spec?.endings);
	const omitJoiners = word => zwnj ? word.replaceAll("\u200c", "") : word;
	const stems = new Map((spec?.stems ?? []).map(([stem, positions, limited]) => [
		vowelKey(omitJoiners(stem)),
		[positions.map(i => omitJoiners(stem.slice(0, i)).length), limited],
	]));
	const lengths = [...new Set([...stems.keys()].map(key => key.length))].sort((a, b) => b - a);
	const joinCues = new Map();
	for (const phrase of syllables.keys()) {
		const cue = phrase.split(" ").at(-1);
		if (cues.has(cue)) joinCues.set(cue, [...(joinCues.get(cue) ?? []), phrase]);
	}

	function matchStem(word) {
		const vowels = vowelKey(word);
		let open;
		for (const size of lengths) {
			if (size > word.length) continue;
			const ending = endings.has(vowels.slice(size));
			const [real, limited] = stems.get(vowels.slice(0, size)) ?? [];
			if (limited && !ending || !real?.every(i => word[i] === "ه")) continue;
			if (ending) return [real, word.length];
			open ??= [real, size];
		}
		return open;
	}

	function middleReplacements(letters, text, initial, foreignAt) {
		if (!mids.size || !letters.some(({ base }) => mids.has(base))) return;
		const replacements = new Map();
		const bases = letters.filter(({ base }, i) => base !== "ـ" && !mark.test(base[0]) &&
			!(zwnj && base === "\u200c" && letters[i - 1]?.base !== "ه"))
			.flatMap(unit => lamAlef.test(unit.base) ? [...spelling(unit.base)].map(base => ({ ...unit, base })) : [unit]);
		const stemBases = bases.filter(({ base }) => !zwnj || base !== "\u200c");
		const original = ["^", ...bases.map(({ base, start }) =>
			base === "ة" && text[start] === "ە" ? "ە" : canonical(base))];
		if (initial === bases[0]) original[1] = "ڕ";
		const originalSpelling = original.slice(1).join("");
		const match = matchStem(omitJoiners(originalSpelling));
		if (match) {
			const [real, limit] = match;
			const exempt = mids.get("ه").words.has(originalSpelling);
			for (let i = 0; i < limit; i++) {
				const unit = stemBases[i];
				if (unit.base !== "ه") continue;
				if (real.includes(i)) replacements.set(unit, "ه");
				else if (!exempt && !foreignAt(unit.start) && !inForeign(text, unit, true)) replacements.set(unit, "ە");
			}
		}
		const matches = (positions, start) => positions.every((allowed, i) =>
			original[start + i] && allowed.includes(original[start + i]));
		for (const [i, unit] of bases.entries()) {
			const spec = mids.get(unit.base);
			if (!spec || unit.base === "ھ" || replacements.has(unit) || spec.words.has(originalSpelling) ||
					/^[\u200c\u200d]$/u.test(bases[i - 1]?.base ?? "") ||
					!/\p{L}/u.test(bases[i + 1]?.base ?? "")) continue;
			if (spec.contexts.some(([before, after]) => matches(before, i + 1 - before.length) &&
					matches(after, i + 2)) && !foreignAt(unit.start) && !inForeign(text, unit, true)) {
				replacements.set(unit, spec.right);
			}
		}
		return replacements;
	}

	function protectedHeh(letters, i, sequence, following = "") {
		const spec = finals.get("ه");
		let j = i - 1;
		while (sequence && letters[j]?.base === "ـ") j--;
		const previous = letters[j]?.base;
		const before = previous === "\u200c" && letters[j - 1]?.base === "ه" ? hehRight : canonical(spelling(previous ?? "")).at(-1);
		const prefix = letters.slice(0, i + 1).map(unit => sequence && unit.base === "ـ" ? ""
			: canonical(spelling(unit.base))).join("");
		return spec?.before.has(before) || spec?.words.has(prefix)
			|| (hehRight && spec?.words.has(prefix.replaceAll(hehSequence, hehRight)))
			|| !sequence && prefix === "خانه" && /^ م\p{M}*ن/u.test(following);
	}

	function token(raw, start, text, foreignAt) {
		const letters = Array.from(raw.matchAll(clusters), ({ 0: cluster, index }) => {
			const normalized = sorani ? soraniLetters(cluster) : cluster.normalize("NFC");
			const [starter] = normalized;
			const base = sorani ? starter : normalized;
			const accents = (cluster.startsWith(base) ? cluster : normalized).slice(base.length);
			return { starter, base, accents, start: start + index, end: start + index + cluster.length };
		});
		const startLetter = letters.find(({ base }) => !(mark.test(base) || zwnj && base === "\u200c"));
		const foreign = unit => foreignAt(unit.start) || inForeign(text, unit, true, true);
		const initial = reh && startLetter?.base === "ر" &&
			letters.slice(letters.indexOf(startLetter) + 1).some(unit => letter.test(unit.base)) &&
			!foreign(startLetter) ? startLetter : undefined;
		const middle = middleReplacements(letters, text, initial, foreignAt);
		const last = letters.at(-1), final = finals.get(last?.base);
		const finalRight = final && !middle?.has(last) && last.base !== "ھ" &&
			!protectedHeh(letters, letters.length - 1, false, text.slice(last.end)) &&
			!foreignAt(last.start) && !inForeign(text, last) ? final.right : undefined;
		const units = [];
		let leading;
		for (let i = 0; i < letters.length;) {
			const first = letters[i];
			if (zwnj && first.base === "\u200c" && !units.length &&
					letter.test(startLetter?.base ?? "") && !foreign(startLetter)) {
				leading ??= first.start;
				i++;
				continue;
			}
			const sequence = sequences.find(([key]) => {
				if (sorani && key.join("") === hehSequence) {
					return first.base === "ه" && middle?.get(first) !== "ه" && letters[i + 1]?.base === "\u200c" &&
						!protectedHeh(letters, i, true) && !(zwnj ? foreign(first) : inForeign(text, first));
				}
				return key.every((char, k) => fold(letters[i + k]?.base ?? "") === fold(char));
			});
			let size = sequence ? sequence[0].length : 1;
			if (zwnj && letters[i + size]?.base === "\u200c" &&
					(letter.test(first.base) || numeral.test(raw)) && !foreign(first)) {
				while (letters[i + size]?.base === "\u200c") size++;
			}
			const control = leading !== undefined || size > 1 && letters[i + 1]?.base === "\u200c";
			const mid = !sequence && middle?.get(first) === "ە" ? "ە" : undefined;
			const ta = first.base === "ة" && text[first.start] === "ە" ? "ە" : undefined;
			const accentedCode = !sorani && first.starter !== first.base && code(first.starter);
			const replacement = sequence ? sequence[1] : mid ?? ta ?? (first === initial ? "ڕ" : undefined)
				?? (first === last ? finalRight : undefined) ?? code(first.base) ?? (accentedCode || undefined)
				?? (control ? first.base : undefined);
			const accents = accentedCode ? first.base.slice(first.starter.length) : first.accents;
			const key = accentedCode && !sequence ? replacement + accents : replacement || first.base;
			units.push({
				...first, start: leading ?? first.start, markStart: first.start, end: letters[i + size - 1].end,
				markEnd: first.end, replacement, control, color: mid || ta || first === initial && leading === undefined ? "red" : "blue",
				accents: accents + letters.slice(i + 1, i + size).map(letter => letter.accents).join(""),
				key: mark.test(first.base[0]) ? "" : fold(sorani ? spelling(key) : key),
			});
			leading = undefined;
			i += size;
		}
		const key = !sorani && mark.test(raw[0]) ? raw : units.map(unit => unit.key).join("");
		const literal = sorani ? [...soraniLetters(raw).replace(/\p{M}/gu, "")].map(canonical).join("") : key;
		return { raw, start, end: start + raw.length, key, literal, units };
	}

	function correct(word, right) {
		const capitals = !sorani && upper.test(word.raw);
		if (capitals) {
			if (!lower.test(word.raw)) return capitalize(right);
			if (upper.test(word.units[0]?.base ?? "") && !word.units.slice(1).some(unit => upper.test(unit.base))) {
				return right.replace(/\p{L}/u, capitalize);
			}
		}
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

	function scan(text, spans = protect(text)) {
		const tokens = [];
		const matches = [...text.matchAll(words)];
		const language = region || zwnj ? new Uint8Array(text.length) : null;
		const bridge = /^(?:(?=\p{L})\p{Script=Arabic}|[\p{M}ـ\u200c ])$/u;
		if (language) {
			const distance = (index, step) => {
				let letters = 0;
				while (index + step >= 0 && index + step < text.length && letters < (prefixes.length ? 42 : 21) &&
						bridge.test(text[index + step])) {
					index += step;
					if (!mark.test(text[index]) && text[index] !== "\u200c" &&
							!(step === 1 ? text[index - 1] === "ل" && /[اآإأٱ]/u.test(text[index])
								: text[index] === "ل" && /[اآإأٱ]/u.test(text[index + 1]))) letters++;
				}
				return index;
			};
			const cue = (start, end) => language.fill(1, distance(start, -1), distance(end - 1, 1) + 1);
			for (const { 0: raw, index } of text.matchAll(/(?<!\p{L})(?:خانه ما|دل من)(?!\p{L})|[\u06D6-\u06DC]/gu)) {
				cue(index, index + raw.length);
			}
			for (const { 0: raw, index } of matches) {
				const normalized = soraniLetters(raw).replace(/\p{M}/gu, "");
				const key = [...normalized].map(canonical).join("");
				const accent = prefixes.length ? raw.search(/[^ەێۆڵڕڤ][ًٌٍ]/u) : -1;
				const persian = /^می\u200c/u.test(key) && !matchStem(omitJoiners(key));
				if (joinCues.get(key)?.some(phrase => {
					const start = index + raw.length - phrase.length;
					const before = text[start - 1] ?? "";
					return start >= 0 && !letter.test(before) && !closing.test(before) &&
						text.slice(start, index + raw.length) === phrase;
				})) continue;
				if (!cues.has(key) && !persian && accent < 0) continue;
				const anchor = index + Math.max(0, accent);
				language.fill(1, distance(anchor, -1), Math.max(index + raw.length, distance(anchor, 1) + 1));
			}
		}
		const foreignAt = i => language?.[i];
		let guardText = text;
		if (region?.unfold_ta && text.includes("ة")) {
			const chars = text.split("");
			for (const { 0: raw, index } of matches) {
				for (const { index: i } of raw.matchAll(/ة/gu)) {
					if (!foreignAt(index + i) && (/\p{L}/u.test(raw[i + 1] ?? "") ||
							/[پچژگەێۆڵڕڤة]/u.test(raw.slice(Math.max(0, i - 12), i)))) chars[index + i] = "ە";
				}
			}
			guardText = chars.join("");
		}
		let span = 0;
		for (const match of matches) {
			const raw = sorani ? match[0] : match[0].replace(apostrophe, "");
			const start = match.index + (sorani ? 0 : match[0].search(/[^'’]/u));
			if (!raw) continue;
			while (spans[span]?.[1] <= start) span++;
			if (spans[span]?.[0] < start + raw.length) continue;
			tokens.push(token(raw, start, guardText, foreignAt));
		}
		const gaps = new Set(), edits = [];
		function edit(start, end, replacement, color, markStart = start, markEnd = end, unit, kind, shared) {
			if (text.slice(start, end) === replacement) return;
			edits.push({ event: { start, end, replacement, color, markStart, markEnd, kind }, unit, shared });
		}
		for (let i = 0; i < tokens.length; i++) {
			const word = tokens[i], foreign = foreignAt(word.start);
			const adjacent = (a, b) => a && b?.start === a.end + 1 && text[a.end] === " ";
			if (zwnj && /^\u200c+$/u.test(word.raw) &&
					(!word.start || /\s/u.test(text[word.start - 1])) &&
					(word.end === text.length || /\s/u.test(text[word.end])) && !foreign) {
				edit(word.start, word.end, "", "blue", word.start, word.end, word.units[0], "code");
				continue;
			}
			let joined, through = i;
			if (syllables.size && !foreign && !closing.test(text[word.start - 1] ?? "")) {
				let key = word.key, literal = word.literal;
				for (let j = i + 1; j <= i + 2 && tokens[j]?.start === tokens[j - 1].end + 1 &&
						text[tokens[j - 1].end] === " "; j++) {
					key += " " + tokens[j].key;
					literal += " " + tokens[j].literal;
					const target = syllables.get(literal) ?? syllables.get(key);
					if (target !== undefined) {
						joined = target;
						through = j;
					}
				}
			}
			if (joined) {
				const compounds = tokens.slice(i, through + 1);
				edit(word.start, tokens[through].end, correct({
					raw: text.slice(word.start, tokens[through].end),
					units: compounds.flatMap(part => part.units),
				}, joined), "red", word.start, tokens[through].end, undefined, "join");
				i = through;
				continue;
			}
			const previous = tokens[i - 1];
			const protectedWord = word.key === protectedName || keeps.some(([before, key, after]) => key === word.key &&
				(!before || adjacent(previous, word) && previous.key === before) &&
				after.every((key, j) => adjacent(tokens[i + j], tokens[i + j + 1]) && tokens[i + j + 1].key === key));
			const lowercase = !upper.test(word.raw);
			const whole = lowercase || !lowercaseWords.has(word.key) ? wrong.get(word.key) : undefined;
			let joinAt, right = protectedWord || foreign ? undefined : whole, priority = 0, nearby = false;
			const number = numericWords.has(word.key) && /^ [(]?[0-9٠-٩۰-۹]/u.test(text.slice(word.end, word.end + 3));
			const following = number ? { key: "0", start: word.end + 1, raw: "" } : tokens[i + 1];
			const contexts = [["after", following, next], ["before", previous, prev]];
			const suggestions = new Map();
			for (const [side, neighbor, joins] of protectedWord || foreign ? [] : contexts) {
				if (!neighbor) continue;
				const gap = side === "after" ? word.end : neighbor.end;
				const end = side === "after" ? neighbor.start : word.start;
				if (end !== gap + 1 || text[gap] !== " ") continue;
				const [leftWord, rightWord] = side === "after" ? [word, neighbor] : [neighbor, word];
				const join = !closing.test(text[leftWord.start - 1] ?? "") &&
					(sorani || !upper.test(rightWord.raw)) && joins.get(word.key)?.has(neighbor.key);
				const key = `${side} ${neighbor.key} ${word.key}`;
				const restricted = lowercase ? near.get(key + " lowercase") : undefined;
				const suggestion = restricted ?? near.get(key);
				if (suggestion !== undefined) suggestions.set(side, suggestion);
				const score = 2 * neighbor.key.length + Number(Boolean(join));
				if (score <= priority || !join && suggestion === undefined) continue;
				priority = score;
				joinAt = join ? gap : undefined;
				right = suggestion;
				nearby = suggestion !== undefined;
			}
			const left = suggestions.get("before"), after = suggestions.get("after");
			if (left !== undefined && preferLeft.get(word.key)?.has(previous.key) ||
					left !== undefined && after !== undefined && left !== after) {
				right = preferLeft.get(word.key)?.has(previous.key) ? left : "";
				joinAt = undefined;
				nearby = true;
			}
			if (between.size && !protectedWord && !foreign && adjacent(previous, word) &&
					/^ [\p{L}\p{N}]/u.test(text.slice(word.end, word.end + 3))) {
				const prefix = `${previous.key} ${word.key} `;
				const exact = adjacent(word, following) ? between.get(prefix + following.key) : undefined;
				const override = exact ?? between.get(prefix + "*");
				if (override !== undefined) {
					right = override;
					joinAt = undefined;
					nearby = true;
				}
			}
			if (region?.terminal_be && !foreign && right === undefined && word.key === "بو" &&
					adjacent(previous, word) && text[word.end] !== " ") {
				right = "بوو";
				nearby = true;
			}
			if (joinAt !== undefined) {
				const joined = correct(word, word.key);
				const shared = gaps.has(joinAt);
				if (joined === word.raw) {
					edit(joinAt, joinAt + 1, "", "red", word.start, word.end, undefined, "join", shared);
				} else {
					edit(shared ? word.start : Math.min(word.start, joinAt),
						shared ? word.end : Math.max(word.end, joinAt + 1),
					joined, "red", word.start, word.end, undefined, zwnj && word.raw.includes("\u200c") ? "code" : "join");
				}
				gaps.add(joinAt);
			} else if (right !== undefined) {
				edit(word.start, word.end, right === "" ? null : correct(word, right), "red",
					word.start, word.end, undefined, zwnj && word.raw.includes("\u200c") ? "code" :
						nearby ? "neighbor" : right.includes(" ") ? "split" : "word");
			} else {
				for (const [j, unit] of word.units.entries()) {
					const ta = unit.base === "ة";
					if (region && !foreignAt(unit.markStart) && !initialOK.has(word.key) &&
							(ta || j === 0 && /^[اآأإ](?!ل)/u.test(word.key))) {
						const modern = ta && region.unfold_ta;
						const letters = modern ? /[پچژگەێۆڵڕڤة]/u : /[ەێۆڵڕڤ]/u;
						const native = word.units.slice(Math.max(0, j - 12), j + 13).some(x => x !== unit && letters.test(x.base));
						if (modern && letter.test(word.units[j + 1]?.base ?? "") ||
								native && (!ta || modern || !word.key.startsWith("ال") && !inForeign(text, unit))) {
							const right = ta ? "ە" : unit.base === "آ" ? "ئا" : null;
							edit(unit.start, unit.end, right && right + unit.accents, "red",
								unit.markStart, unit.markEnd, unit, "letter");
							continue;
						}
					}
					if (foreignAt(unit.markStart) || unit.replacement === undefined || unit.base === "ھ" && !unit.control) continue;
					const right = !sorani && upper.test(unit.base) ? capitalize(unit.replacement) : unit.replacement;
					edit(unit.start, unit.end, right + unit.accents, unit.color, unit.markStart, unit.markEnd, unit,
						unit.control || unit.color === "blue" ? "code" : "letter");
				}
			}
		}
		const result = [];
		let guarded;
		for (const { event, unit, shared } of edits) {
			const { color } = event;
			if (sorani && color === "blue" && inForeign(guardText, unit)) {
				if (guarded === undefined) {
					guarded = "";
					let cursor = 0;
					for (const { event: red } of edits) {
						if (red.color !== "red") continue;
						guarded += guardText.slice(cursor, red.markStart) + guardText.slice(red.markStart, red.markEnd)
							.replace(region?.unfold_ta ? /[الة]/gu : /[ال]/gu, "ب");
						cursor = red.markEnd;
					}
					guarded += guardText.slice(cursor);
				}
				if (inForeign(guarded, unit)) continue;
			}
			result.push({ ...event, shared });
		}
		return result;
	}

	function plan(text) {
		const events = [];
		const protectedRanges = protect(text);
		let first = 0;
		function append(part, index) {
			while (protectedRanges[first]?.[1] <= index) first++;
			const local = [];
			for (let i = first; protectedRanges[i]?.[0] < index + part.length; i++) {
				const [start, end] = protectedRanges[i];
				local.push([start - index, end - index]);
			}
			const rows = scan(part, local);
			const withheld = new Map();
			while (true) {
				const candidate = apply(part, rows).text;
				if (candidate === part) break;
				let shift = 0;
				const manual = new Map();
				for (const [i, row] of rows.entries()) {
					if (row.shared) continue;
					if (row.replacement !== null) shift += row.replacement.length - (row.end - row.start);
					else if (withheld.has(i)) {
						const old = withheld.get(i);
						manual.set(`${old.start + shift}:${old.end + shift}`, old.replacement);
					}
				}
				const unstable = scan(candidate).find(row => row.replacement !== null &&
					manual.get(`${row.start}:${row.end}`) !== row.replacement);
				if (!unstable) break;
				let delta = 0, nearest = Infinity, index = -1;
				for (const [i, row] of rows.entries()) {
					if (row.shared || row.replacement === null) continue;
					const start = row.start + delta, end = start + row.replacement.length;
					const distance = Math.max(0, unstable.start - end, start - unstable.end);
					if (distance < nearest) {
						nearest = distance;
						index = i;
					}
					delta += row.replacement.length - (row.end - row.start);
				}
				const row = rows[index];
				withheld.set(index, row);
				rows[index] = { ...row, start: row.markStart, end: row.markEnd, replacement: null };
			}
			for (const row of rows) {
				for (const key of ["start", "end", "markStart", "markEnd"]) row[key] += index;
				events.push(row);
			}
		}
		for (const { 0: part, index } of text.matchAll(paragraph)) {
			let start = 0;
			for (const end of sorani ? part.matchAll(sentence) : []) {
				append(part.slice(start, end.index + 1), index + start);
				start = end.index + 1;
			}
			if (start < part.length) append(part.slice(start), index + start);
		}
		return events;
	}

	function run(text, observe) {
		return apply(text, plan(text), observe);
	}
	run.plan = plan;
	run.protectedSpans = protect;
	return run;
}

function apply(text, events, observe, include) {
	let fixed = 0, left = 0, from = 0, result = "";
	for (const { shared, ...event } of events) {
		observe?.(event);
		if (shared) continue;
		const { start, end, replacement, kind } = event;
		if (include && !include({ start, end, original: text.slice(start, end), replacement, kind })) continue;
		if (replacement === null) left++;
		else {
			result += text.slice(from, start) + replacement;
			from = end;
			fixed++;
		}
	}
	return { text: result + text.slice(from), fixed, left };
}

function engine(rules, lang) {
	const cached = instances.get(rules) ?? Object.create(null);
	instances.set(rules, cached);
	return cached[lang] ??= make(rules, lang);
}

function changes(text, rules, lang) {
	return engine(rules, lang).plan(text).filter(row => !row.shared)
		.map(({ start, end, replacement, kind }) => ({ start, end, original: text.slice(start, end), replacement, kind }));
}

function fix(text, rules, lang, include) {
	return apply(text, changes(text, rules, lang), undefined, include).text;
}

function inForeign(text, unit, ignoreTatweel = false, extra = false) {
	const letters = part => soraniLetters(part).replace(ignoreTatweel ? /[\p{M}ـ]/gu : /\p{M}/gu, "")
		.replace(/ل([اآأإٱ])/gu, "$1");
	const before = letters(text.slice(Math.max(0, unit.start - 96), unit.start));
	const after = letters(text.slice(unit.markEnd ?? unit.end, unit.end + 96));
	return /[ةإ]/u.test(before.slice(-24) + after.slice(0, 24))
		|| pastArticle.test(before) || article.test((unit.base + after).slice(0, 18))
		|| extra && /\s(?:است|في|بود|از)\s|[﴿﴾]|دڤێت|پێدڤی|دبێژ/u.test(before.slice(-24) + unit.base + after.slice(0, 24));
}

if (typeof module !== "undefined" && module.exports) {
	module.exports = Object.assign(make, { changes, fix });
} else {
	root.makeBehele = make;
	root.BeheleFix = { changes, fix };
}
})(globalThis);
