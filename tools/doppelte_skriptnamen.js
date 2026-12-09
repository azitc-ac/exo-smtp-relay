#!/usr/bin/env node
/*
 * Kein globaler Name zweimal in dem, was EINE Seite lädt.
 *
 * Eine Seite lädt common.js, die Skripte von base.html, ihre eigenen und die der eingebundenen
 * Bausteine ({% include %}) — alles in EINEM globalen Gültigkeitsbereich. Eine zweite Funktion mit
 * demselben Namen ersetzt die erste still (die frühere samt ihrer Begründung ist toter Text); ein
 * zweites `const`/`let` gleichen Namens ist ein SyntaxError, und das ganze Skript läuft nicht.
 * Auch ein Baustein, der zweimal eingebunden wird, definiert seine Funktionen zweimal.
 *
 * Geprüft wird der Gültigkeitsbereich, nicht der Text: Gezählt werden nur Deklarationen auf oberster
 * Ebene (Funktion, const, let, var, class), nicht solche in einer Funktion oder einem Block.
 *
 *   node tools/doppelte_skriptnamen.js app/webui
 *   Exit 1 = Fund.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const acorn = require('acorn');

function skripte(html) {
  return [...html.matchAll(/<script(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script>/g)].map(m => m[1]).join('\n;\n');
}
function ohneJinja(src) {
  return src.replace(/\{#[\s\S]*?#\}/g, '').replace(/\{\{[\s\S]*?\}\}/g, '0').replace(/\{%[\s\S]*?%\}/g, '');
}
function parse(code) {
  return acorn.parse(code, { ecmaVersion: 'latest', sourceType: 'script',
                             allowReturnOutsideFunction: true, allowAwaitOutsideFunction: true });
}

/** Namen auf oberster Ebene eines Quelltexts. */
function oberste(code, wo) {
  const namen = [];
  for (const n of parse(code).body) {
    if (n.type === 'FunctionDeclaration' || n.type === 'ClassDeclaration') namen.push(n.id.name);
    if (n.type === 'VariableDeclaration') {
      for (const d of n.declarations) if (d.id.type === 'Identifier') namen.push(d.id.name);
    }
  }
  return namen.map(name => [name, wo]);
}

/** Skripte einer Vorlage samt ihrer Einbindungen; ein zweimal eingebundener Baustein zählt zweimal. */
function quellen(vorlagen, name, tiefe = 0) {
  if (tiefe > 5) return [];
  const html = fs.readFileSync(path.join(vorlagen, name), 'utf8');
  const aus = [[name, ohneJinja(skripte(html))]];
  for (const m of html.matchAll(/\{%-?\s*include\s+["']([^"']+)["']/g)) aus.push(...quellen(vorlagen, m[1], tiefe + 1));
  return aus;
}

function pruefe(web) {
  const vorlagen = path.join(web, 'templates');
  const gemeinsam = [['common.js', fs.readFileSync(path.join(web, 'static', 'common.js'), 'utf8')]];
  const funde = [];
  const seiten = fs.readdirSync(vorlagen).filter(f => f.endsWith('.html') && !f.startsWith('_') && f !== 'base.html');
  for (const seite of seiten) {
    const html = fs.readFileSync(path.join(vorlagen, seite), 'utf8');
    const teile = [...gemeinsam];
    if (/\{%\s*extends\s+["']base\.html["']/.test(html)) teile.push(...quellen(vorlagen, 'base.html'));
    teile.push(...quellen(vorlagen, seite));
    const gezaehlt = new Map();
    for (const [wo, code] of teile) {
      if (!code.trim()) continue;
      let namen;
      try { namen = oberste(code, wo); } catch (e) { funde.push(`${seite}: ${wo} lässt sich nicht lesen (${e.message})`); continue; }
      for (const [n, w] of namen) gezaehlt.set(n, [...(gezaehlt.get(n) || []), w]);
    }
    for (const [n, orte] of gezaehlt) if (orte.length > 1) funde.push(`${seite}: „${n}“ mehrfach (${orte.join(', ')})`);
  }
  return { funde, seiten: seiten.length };
}

module.exports = { pruefe, oberste, skripte, ohneJinja };

if (require.main === module) {
  const { funde, seiten } = pruefe(process.argv[2] || 'app/webui');
  if (!seiten) { console.error('keine Seiten gefunden'); process.exit(1); }
  funde.forEach(f => console.log('!!  ' + f));
  console.log(funde.length ? `${funde.length} Fund(e)` : `ok  ${seiten} Seiten ohne doppelte globale Namen`);
  process.exit(funde.length ? 1 : 0);
}
