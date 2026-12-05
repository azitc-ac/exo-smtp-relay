#!/usr/bin/env node
/*
 * Knöpfe mit Serveraufruf laufen über knopfAktion() — geprüft am Aufrufgraphen.
 *
 * Ein Knopf, der einen Abruf auslöst (fetch, postJSON, getJSON, sendJSON,
 * sendeFormular), soll während des Abrufs gesperrt sein und den Pfeil zeigen.
 * Das erledigt knopfAktion() bzw. laeuftZeigen() aus common.js. Ohne ihn
 * klickt der Anwender ein zweites Mal, weil nichts passiert, und löst die
 * Aktion doppelt aus.
 *
 * Geprüft wird nicht der Text, sondern der Weg: Für jeden Klick-Auslöser
 * (onclick-/onsubmit-Attribut, auch in per JavaScript gebauten Zeilen, und
 * addEventListener('click'|'submit', …)) wird der Aufrufgraph über die
 * Funktionen der Seite und von common.js verfolgt. Ein Weg, der einen Abruf
 * erreicht, ohne unterwegs eine Funktion zu passieren, die knopfAktion()
 * oder laeuftZeigen() aufruft, ist ein Fund.
 *
 * Das gilt für schreibende und lesende Abrufe. Bewusste Ausnahmen stehen mit
 * Grund in AUSNAHMEN (Seite:Funktion, oder Seite:* für eine ganze Seite) —
 * Reiter- und Blätterklicks, Abläufe mit eigener Anzeige am Ort und Seiten,
 * die common.js nicht laden. Ein neuer Knopf mit Abruf ist ohne Eintrag ein
 * Fund. Ein Eintrag, der nichts mehr trifft, ebenfalls (veraltete Ausnahme).
 * Ebenso ein Seitenskript, das sich nicht lesen lässt: Ohne Aufrufgraph fände
 * die Prüfung auf der Seite sonst still nichts.
 *
 *   node tools/spinnercheck.js app/webui/templates app/webui/static/common.js
 *   Exit 1 = Fund.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const acorn = require('acorn');

const ABRUF = new Set(['fetch', 'postJSON', 'getJSON', 'sendJSON', 'sendeFormular']);
const ANZEIGE = new Set(['knopfAktion', 'laeuftZeigen']);

// Seite:Funktion (bzw. Seite:*) → Grund. Nur mit fachlicher Begründung.
const AUSNAHMEN = {
  // Eigene Anzeige am Ort, kein Warten am Knopf.
  'log.html:toggleLogging': 'Umschalter des Live-Protokolls; Zustand steht am Knopf',
  'aktualisierung.html:_aktSchliessen': 'Abschlussdialog schließt sofort; die Quittung läuft danach ohne sichtbaren Knopf',
};

function skripte(html) {
  return [...html.matchAll(/<script(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script>/g)]
    .map(m => m[1]).join('\n;\n');
}

// Jinja-Kommentare ({# … #}) zuerst: Sie stehen auch mitten im Skript.
function ohneJinja(src) {
  return src.replace(/\{#[\s\S]*?#\}/g, '').replace(/\{\{[\s\S]*?\}\}/g, '0').replace(/\{%[\s\S]*?%\}/g, '');
}

function parse(code) {
  return acorn.parse(code, { ecmaVersion: 'latest', sourceType: 'script',
                             allowReturnOutsideFunction: true, allowAwaitOutsideFunction: true });
}

function kinder(node) {
  const out = [];
  for (const k of Object.keys(node)) {
    if (k === 'type' || k === 'start' || k === 'end') continue;
    const v = node[k];
    if (Array.isArray(v)) v.forEach(x => x && typeof x.type === 'string' && out.push(x));
    else if (v && typeof v.type === 'string') out.push(v);
  }
  return out;
}

/** Name des aufgerufenen Ziels: foo(), window.foo(), obj.foo() → 'foo'. */
function rufName(call) {
  const c = call.callee;
  if (c.type === 'Identifier') return c.name;
  if (c.type === 'MemberExpression' && !c.computed && c.property.type === 'Identifier') {
    if (c.object.type === 'Identifier' && c.object.name === 'window') return c.property.name;
  }
  return null;
}

/** Direkte Aufrufe und Funktionsreferenzen in einem Teilbaum. */
function aufrufe(node) {
  const namen = new Set();
  (function ab(n) {
    if (n.type === 'CallExpression' || n.type === 'NewExpression') {
      const r = rufName(n);
      if (r) namen.add(r);
      // Funktionsreferenz als Argument: setTimeout(speichern), liste.forEach(f)
      for (const a of n.arguments || []) if (a.type === 'Identifier') namen.add(a.name);
    }
    kinder(n).forEach(ab);
  })(node);
  return namen;
}

/** Benannte Funktionen eines Programms: function f(){}, const f = () => {}, window.f = function(){}. */
function funktionen(baum) {
  const fns = new Map();
  (function ab(n) {
    if (n.type === 'FunctionDeclaration' && n.id) fns.set(n.id.name, n);
    if (n.type === 'VariableDeclarator' && n.id.type === 'Identifier' && n.init &&
        /Function/.test(n.init.type)) fns.set(n.id.name, n.init);
    if (n.type === 'AssignmentExpression' && /Function/.test(n.right.type) &&
        n.left.type === 'MemberExpression' && !n.left.computed &&
        n.left.object.type === 'Identifier' && n.left.object.name === 'window') {
      fns.set(n.left.property.name, n.right);
    }
    kinder(n).forEach(ab);
  })(baum);
  return fns;
}

/** Klick-Auslöser: Code aus onclick/onsubmit-Attributen (auch in JS-Strings) und Listener. */
function ausloeser(html, baum) {
  const out = [];
  const attr = /\bon(?:click|submit)\s*=\s*(\\?["'])([\s\S]*?)\1/g;
  for (const m of html.matchAll(attr)) {
    const code = m[2].replace(/\\(["'])/g, '$1').replace(/'\s*\+[^+]*\+\s*'/g, '0');
    const zeile = html.slice(0, m.index).split('\n').length;
    let namen;
    try { namen = aufrufe(parse(ohneJinja(code))); }
    catch (e) { namen = new Set([...code.matchAll(/([A-Za-z_$][\w$]*)\s*\(/g)].map(x => x[1])); }
    out.push({ wo: `Zeile ${zeile}`, code: code.trim().slice(0, 60), namen });
  }
  if (baum) {
    (function ab(n) {
      if (n.type === 'CallExpression' && n.callee.type === 'MemberExpression' &&
          !n.callee.computed && n.callee.property.name === 'addEventListener' &&
          n.arguments[0] && n.arguments[0].type === 'Literal' &&
          ['click', 'submit'].includes(n.arguments[0].value) && n.arguments[1]) {
        const h = n.arguments[1];
        const namen = h.type === 'Identifier' ? new Set([h.name]) : aufrufe(h);
        const direkt = h.type === 'Identifier' ? null : h;
        out.push({ wo: `Listener @${n.start}`, code: '', namen, direkt });
      }
      kinder(n).forEach(ab);
    })(baum);
  }
  return out;
}

const benutzt = new Set();

function pruefe(datei, html, gemeinsam) {
  let baum = null;
  try { baum = parse(ohneJinja(skripte(html))); }
  catch (e) { return [`${datei}: Seitenskript nicht lesbar (${e.message}) — ohne Aufrufgraph keine Prüfung`]; }
  const fns = new Map([...gemeinsam, ...(baum ? funktionen(baum) : new Map())]);
  const zeigt = new Map();   // Funktion ruft selbst knopfAktion/laeuftZeigen
  const ruft = new Map();
  for (const [n, f] of fns) { const a = aufrufe(f.body || f); ruft.set(n, a);
    zeigt.set(n, [...a].some(x => ANZEIGE.has(x))); }

  // Erreicht `name` einen Abruf, ohne eine anzeigende Funktion zu passieren?
  const memo = new Map();
  function ungeschuetzt(name, stapel) {
    if (ABRUF.has(name)) return [name];
    if (ANZEIGE.has(name) || !fns.has(name) || zeigt.get(name)) return null;
    if (memo.has(name)) return memo.get(name);
    if (stapel.has(name)) return null;
    stapel.add(name);
    let weg = null;
    for (const z of ruft.get(name)) { const w = ungeschuetzt(z, stapel); if (w) { weg = [name, ...w]; break; } }
    stapel.delete(name);
    memo.set(name, weg);
    return weg;
  }

  const funde = [];
  for (const a of ausloeser(html, baum)) {
    if ([...a.namen].some(x => ANZEIGE.has(x))) continue;          // Auslöser selbst zeigt an
    for (const n of a.namen) {
      const weg = ungeschuetzt(n, new Set());
      if (!weg) continue;
      const schluessel = AUSNAHMEN[`${datei}:${weg[0]}`] ? `${datei}:${weg[0]}`
                       : AUSNAHMEN[`${datei}:*`] ? `${datei}:*` : null;
      if (schluessel) { benutzt.add(schluessel); continue; }
      funde.push(`${datei} ${a.wo}: ${weg.join(' → ')}${a.code ? `   [${a.code}]` : ''}`);
      break;
    }
  }
  return funde;
}

function main(argv) {
  const dir = argv[0];
  const common = argv[1];
  const gemeinsam = common ? funktionen(parse(fs.readFileSync(common, 'utf8'))) : new Map();
  // Abruf-Helfer und Anzeige sind Senken bzw. Schutz, nicht zu verfolgen.
  for (const n of [...ABRUF, ...ANZEIGE]) gemeinsam.delete(n);
  let funde = [];
  for (const f of fs.readdirSync(dir).filter(x => x.endsWith('.html')).sort()) {
    funde = funde.concat(pruefe(f, fs.readFileSync(path.join(dir, f), 'utf8'), gemeinsam));
  }
  for (const k of Object.keys(AUSNAHMEN)) {
    if (!benutzt.has(k)) funde.push(`AUSNAHMEN['${k}'] trifft nichts mehr — Eintrag entfernen`);
  }
  funde.forEach(x => console.log('✗ ' + x));
  console.log(`\n${funde.length} Klick-Auslöser mit Serveraufruf ohne knopfAktion/laeuftZeigen.`);
  return funde.length ? 1 : 0;
}

if (require.main === module) process.exit(main(process.argv.slice(2)));
module.exports = { pruefe, funktionen, parse, AUSNAHMEN };
