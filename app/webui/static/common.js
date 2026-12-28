/* common.js — gemeinsame Frontend-Helfer.
 *
 * Ein Helfer je Zweck (Maskieren, Abrufe, Meldungen, Speichern) statt eigener
 * Varianten je Seite. Ein gemeinsamer Name kann nicht falsch geschrieben
 * werden, ohne sofort aufzufallen; seitenlokale Namen führen dagegen erst an
 * der Aufrufstelle zu einem ReferenceError, wenn sie nicht zur Definition passen.
 */

/* HTML-Text maskieren. Für alles, was per innerHTML/Template-String in die Seite
 * kommt und nicht aus dem eigenen Code stammt: Server-Antworten, Fehlertexte
 * fremder Dienste, Namen, E-Mail-Adressen, Dateinamen. */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

/* Für Werte, die in ein Attribut gehen (value="…", title="…").
 * Identisch zu esc(), aber als eigener Name, damit an der Aufrufstelle
 * erkennbar bleibt, in welchem Zusammenhang maskiert wird. Zeilenumbrüche
 * werden zusätzlich entfernt — in einem Attribut haben sie nichts zu suchen
 * und brechen die Darstellung. */
function escAttr(s) {
  return esc(s).replace(/[\r\n]+/g, ' ');
}

/* Kurzmeldung an einem Element: Text + Zustand + einblenden.
 * Der gemeinsame Weg für Kurzmeldungen aller Seiten.
 *
 * Der Zustand geht als data-state hinaus und NIE als style.color/background:
 * Der Browser normalisiert JS-gesetzte Inline-Styles zu rgb(), und die Dark-Mode-Attribut-Selektoren [style*="…#hex"] greifen dann
 * nicht mehr. Die Farbe gehört ins CSS, das beide Modi abdeckt. */
function showMsg(el, text, ok) {
  if (typeof el === 'string') el = document.getElementById(el);
  if (!el) return;
  delete el.dataset.laeuft;      // ein Ergebnis beendet den drehenden Pfeil (laeuftZeigen)
  el.textContent = text;
  el.dataset.state = ok ? 'ok' : 'err';
  // `hidden` mit räumen: style.css setzt [hidden] auf display:none !important,
  // dagegen kommt style.display nicht an. Eine Fortschrittsanzeige trägt es
  // nach knopfAktion() immer — ohne das bliebe das Ergebnis dort unsichtbar.
  el.hidden = false;
  el.style.display = 'block';
}

/* Statuszeile: ein Zustand, der sich durch eine Aktion ändert — abgesetzt vom
 * Fließtext (Klasse .statuszeile in style.css/dark-mode.css).
 *   statusZeigen(el, zustand, text, {quelle: {text, href}})
 * zustand: 'ok' | 'warnung' | 'fehler' | 'aus' | 'laedt'. quelle nennt, woraus der
 * Zustand folgt („aus Direktversand“), mit href als Verweis dorthin.
 * Ändert sich Zustand oder Text gegenüber dem letzten Aufruf, leuchtet die Zeile
 * kurz auf (data-neu, 1,6 s); der erste Aufruf nach dem Laden nicht.
 * Die Farbe folgt allein aus data-zustand. */
const STATUS_ZUSTAENDE = ['ok', 'warnung', 'fehler', 'aus', 'laedt'];
function statusZeigen(el, zustand, text, optionen) {
  if (typeof el === 'string') el = document.getElementById(el);
  if (!el) return;
  if (STATUS_ZUSTAENDE.indexOf(zustand) < 0) zustand = 'aus';
  const q = (optionen || {}).quelle;
  let html = '<span class="statuszeile-text">' + esc(text) + '</span>';
  if (q && q.text) {
    const was = q.href ? '<a href="' + escAttr(q.href) + '">' + esc(q.text) + '</a>' : esc(q.text);
    html += '<span class="statuszeile-quelle">aus ' + was + '</span>';
  }
  const vorher = el.dataset.statusStand;
  const jetzt = zustand + '|' + html;
  el.classList.add('statuszeile');
  el.setAttribute('role', 'status');
  el.setAttribute('aria-live', 'polite');
  el.dataset.zustand = zustand;
  if (vorher === jetzt) return;
  el.innerHTML = html;
  el.dataset.statusStand = jetzt;
  el.hidden = false;
  if (vorher !== undefined && zustand !== 'laedt') {
    el.removeAttribute('data-neu');
    void el.offsetWidth;                       // Animation neu starten
    el.setAttribute('data-neu', '');
    clearTimeout(el._statusNeu);
    el._statusNeu = setTimeout(() => el.removeAttribute('data-neu'), 1600);
  }
}

/* Statuszeile ausblenden (z. B. „nichts zu melden“) — setzt den Merker zurück, damit
 * ein späterer statusZeigen() mit gleichem Inhalt sie wieder einblendet. */
function statusVerbergen(el) {
  if (typeof el === 'string') el = document.getElementById(el);
  if (!el) return;
  el.hidden = true;
  delete el.dataset.statusStand;
}

/* Anfrage mit einheitlicher Fehlerbehandlung — der gemeinsame Kern von
 * postJSON, sendJSON und sendeFormular. Wirft nicht, sondern liefert immer
 * ein Objekt mit ok/error. `ok` aus der Antwort gilt vor dem HTTP-Status.
 *
 * Gescheiterter ABRUF (kein Netz, Antwort ohne JSON — etwa die 502-Seite des
 * Proxys während eines Neustarts) ist etwas anderes als eine fachliche Antwort
 * `ok:false` und trägt deshalb `abrufFehler: true`. Bei HTTP-Fehlern steht der
 * Status in `http` (0 = keine Verbindung). Beides fehlt bei Erfolg. */
function _abrufFehler(http, error) {
  return { ok: false, error: error, abrufFehler: true, http: http };
}

async function _anfrage(url, opts) {
  let r;
  try { r = await fetch(url, opts); } catch (e) { return _abrufFehler(0, 'Netzwerkfehler: ' + e); }
  const ct = r.headers.get('content-type') || '';
  let d = {};
  if (ct.indexOf('application/json') === 0) {
    try { d = await r.json(); } catch (e) { return _abrufFehler(r.status, 'Antwort unlesbar (HTTP ' + r.status + ')'); }
  }
  if (!r.ok && !d.message && !d.error && !d.detail) return _abrufFehler(r.status, 'HTTP ' + r.status);
  if (d.ok === undefined) d.ok = r.ok;
  if (!r.ok) d.http = r.status;
  return d;
}

/* JSON-POST mit einheitlicher Fehlerbehandlung. Wirft nicht, sondern liefert
 * immer ein Objekt mit ok/error — damit Aufrufstellen nicht jeweils eigene
 * try/catch-Varianten bauen. */
async function postJSON(url, body) {
  return _anfrage(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
}

/* GET mit einheitlicher Fehlerbehandlung. Liefert immer ein Objekt:
 * bei Netzwerk- oder HTTP-Fehler { ok:false, error:"…" } statt zu werfen
 * (mit `http`, bei gescheitertem Abruf zusätzlich `abrufFehler` — siehe
 * _anfrage). Für Anzeige-Widgets, die sonst still leer blieben.
 * ⚠️ Bei Erfolg wird `ok: true` in den Rumpf geschrieben — für Antworten, deren
 * Schlüssel frei benannte Daten sind (Wörterbuch Name → …), ungeeignet. */
async function getJSON(url) {
  let r;
  try { r = await fetch(url); } catch (e) { return _abrufFehler(0, 'Netzwerkfehler: ' + e); }
  const ct = r.headers.get('content-type') || '';
  // getJSON erwartet JSON: alles andere (auch eine Anmeldeseite mit 200 nach
  // einer Weiterleitung) ist ein gescheiterter Abruf, kein leerer Erfolg.
  if (ct.indexOf('application/json') !== 0) return _abrufFehler(r.status, 'Keine JSON-Antwort (HTTP ' + r.status + ')');
  let d;
  try { d = await r.json(); } catch (e) { return _abrufFehler(r.status, 'Antwort unlesbar (HTTP ' + r.status + ')'); }
  if (!r.ok) {
    const meldung = d.error || d.message || d.detail;
    return meldung ? { ok: false, error: meldung, http: r.status } : _abrufFehler(r.status, 'HTTP ' + r.status);
  }
  if (d.ok === undefined) d.ok = true;
  return d;
}

/* Wie postJSON, aber mit frei wählbarer Methode — für DELETE und PUT. */
async function sendJSON(method, url, body) {
  const opts = { method: method };
  if (body !== undefined && body !== null) {
    opts.headers = { 'Content-Type': 'application/json' };
    opts.body = JSON.stringify(body);
  }
  return _anfrage(url, opts);
}

/* Fehlertext aus einer Antwort von getJSON/postJSON/sendJSON/sendeFormular. */
function errText(d) {
  return (d && (d.error || d.message || d.detail)) || 'Unbekannter Fehler';
}

/* FormData-POST (Datei-Uploads). Wirft nicht, liefert immer {ok, …} wie
 * postJSON — statt je Vorlage fetch + json().catch + eigener ok-Deutung. */
async function sendeFormular(url, formData) {
  return _anfrage(url, { method: 'POST', body: formData });
}

/* Datei per GET holen und im Browser speichern. Den Namen gibt der Server per
 * Content-Disposition vor, sonst `vorgabeName`. Wirft nicht: liefert
 * {ok, name, groesse} oder {ok:false, error}. */
async function dateiHerunterladen(url, vorgabeName) {
  try {
    const r = await fetch(url);
    if (!r.ok) return { ok: false, error: 'HTTP ' + r.status };
    const blob = await r.blob();
    const m = (r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/);
    const name = m ? m[1] : vorgabeName;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    URL.revokeObjectURL(a.href);
    return { ok: true, name: name, groesse: blob.size };
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

/* Knopf für die Dauer einer Arbeit sperren und zeigen, dass sie läuft — EIN Weg
 * für jeden Knopf mit Aktion.
 *
 * Während der Arbeit dreht ein Pfeil (`data-laeuft`, Regel in style.css): am
 * Knopf, oder — wenn die Seite eine Fortschrittsanzeige neben dem Knopf hat
 * (optionen.anzeige) — an dieser. Die Anzeige bleibt Absicht: Lange Abläufe
 * ohne Abschlussbericht sagen dort, welcher Teilschritt gerade läuft.
 * `arbeit(text)` bekommt eine Funktion, mit der sie den Arbeitstext unterwegs
 * ändert (Phasen, „dauert länger als üblich“).
 *
 * Danach Sperre und Inhalt zurück — auch, wenn die Arbeit wirft. Ausnahme
 * optionen.gesperrtLassen: Ist das Ergebnis ok, bleibt alles, wie es ist, und
 * der Pfeil dreht weiter, bis die Seite neu lädt (Neustart, Update).
 *
 * Liefert, was `arbeit()` liefert (bei postJSON/sendJSON/getJSON immer {ok, …}).
 * Meldet selbst nichts: Wie das Ergebnis erscheint (showAlert, showMsg,
 * wacheFertig), entscheidet die Seite — nicht jede Oberfläche hat showAlert. */
async function knopfAktion(knopf, arbeitsText, arbeit, optionen) {
  optionen = optionen || {};
  if (typeof knopf === 'string') knopf = document.getElementById(knopf);
  let anzeige = optionen.anzeige;
  if (typeof anzeige === 'string') anzeige = document.getElementById(anzeige);
  const vorher = knopf ? knopf.innerHTML : '';
  const traeger = anzeige || knopf;
  const text = (t) => laeuftZeigen(traeger, t);
  if (knopf) knopf.disabled = true;
  laeuftZeigen(traeger, arbeitsText || undefined);   // ohne Text: nur der Pfeil
  let erg;
  try {
    erg = await arbeit(text);
  } finally {
    if (!(optionen.gesperrtLassen && erg && erg.ok)) {
      laeuftZeigen(traeger, null);
      if (knopf) {
        knopf.innerHTML = vorher;
        // Ein Speichern-Knopf mit Wache geht nur wieder auf, wenn noch etwas offen ist: Die Arbeit hat das Sichern
        // meist schon gemeldet (wacheFertig), ein blindes Freigeben höbe das auf.
        const wache = knopf.id && _wachen.get(knopf.id);
        knopf.disabled = !!(wache && wache.gesperrt && wache.gesperrt());
        if (wache) _speicherLeisteZeichnen();
      }
    }
  }
  return erg;
}

/* Zeigt an `el` (Knopf oder Fortschrittsanzeige neben ihm), dass etwas läuft:
 * drehender Pfeil (data-laeuft, style.css) und Text. `text === null` beendet
 * die Anzeige; eine Fortschrittsanzeige verschwindet dann wieder. Sperrt
 * nichts — das entscheidet der Aufrufer. Der EINE Ort, der data-laeuft setzt:
 * knopfAktion() nutzt es, ebenso Anzeigen neben einem Knopf und Zellen, in denen
 * eine Abfrage läuft. Zustandszeilen (Karten, Lauf-Kasten der Aktualisierung)
 * zeigen ihren Lauf über statusZeigen(…, 'laedt', …). */
function laeuftZeigen(el, text) {
  if (typeof el === 'string') el = document.getElementById(el);
  if (!el) return;
  const istAnzeige = !el.matches('button, .btn, input');
  if (text === null) {
    delete el.dataset.laeuft;
    if (istAnzeige) { el.hidden = true; el.style.display = ''; el.textContent = ''; }
    return;
  }
  el.dataset.laeuft = '';
  // style.display und data-state räumen: Eine Anzeige, die zuvor per showMsg()
  // ein Ergebnis zeigte, trägt beides noch — `hidden` griffe sonst nicht mehr.
  if (istAnzeige) {
    el.classList.add('fortschritt'); el.hidden = false;
    el.style.display = ''; delete el.dataset.state;
  }
  if (text !== undefined) el.textContent = text;
}

/* Neues Fenster IM KLICK öffnen — EIN Weg für jedes Fenster der Oberfläche.
 * Nach einem `await` gilt der Klick nicht mehr als Nutzergeste, und der Browser
 * blockiert das Fenster je nach Einstellung stumm (Safari immer). Deshalb zuerst
 * ein leeres Fenster, Inhalt danach. `popup`: kleines Fenster statt Tab; 'links'
 * setzt es zusätzlich an den linken Bildschirmrand, damit rechts daneben die
 * Seite mit Anleitung und Einfügefeld sichtbar bleibt (Relay-Erstanmeldung,
 * Rückadresse kopieren). Holt das
 * Fenster nach vorn — ein noch offenes gleichen Namens würde sonst im Hintergrund
 * wiederverwendet. Liefert das Fenster oder null (blockiert).
 * Geprüft von tests/test_popup_nutzergeste.py: window.open nur hier. */
const FENSTER_BLOCKIERT = 'Der Browser hat das Fenster blockiert — Popups für diese Seite erlauben und erneut klicken';

function fensterImKlick(name, popup) {
  let win = null;
  const lage = popup === 'links'
    ? ',left=' + (screen.availLeft || 0) + ',top=' + (screen.availTop || 0) : '';
  try { win = window.open('about:blank', name || '_blank', popup ? 'width=520,height=700' + lage : ''); } catch (e) { win = null; }
  if (win) { try { win.focus(); } catch (e) { /* manche Browser verweigern */ } }
  return win;
}

/* Anmelde-/Zustimmungsfenster (Microsoft-Login u. ä.): Fenster im Klick öffnen,
 * dann die Adresse holen und dort laden. `quelle`: URL eines Endpunkts, der
 * {auth_url} liefert, oder eine async-Funktion, die die Adresse liefert.
 * `popup` wie bei fensterImKlick (true oder 'links').
 * Wirft nicht: {ok, fenster} oder {ok:false, blockiert, fehler}. */
async function anmeldeFenster(quelle, name, popup) {
  const win = fensterImKlick(name, popup);
  if (!win) return { ok: false, blockiert: true, fehler: FENSTER_BLOCKIERT };
  try {
    let url;
    if (typeof quelle === 'function') {
      url = await quelle();
    } else {
      const r = await fetch(quelle);
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
      url = d.auth_url;
    }
    if (!url) throw new Error('Keine Anmeldeadresse erhalten');
    win.location.href = url;
    try { win.focus(); } catch (e) { /* s. o. */ }
    return { ok: true, fenster: win };
  } catch (e) {
    try { win.close(); } catch (x) { /* schon zu */ }
    return { ok: false, fehler: e.message || String(e) };
  }
}

function eur(cents) {
  return (Number(cents || 0) / 100).toLocaleString('de-DE', {
    style: 'currency', currency: 'EUR',
  });
}

/* ── Markdown ────────────────────────────────────────────────────────────────
 * Kleiner Wandler für die Texte, die als Markdown vorliegen: Rechtstexte,
 * CA-Bedingungen, Changelog-Einträge. EIN Wandler für alle Anzeigen: Eine
 * Anzeige ohne ihn gäbe den Text ROH aus, mit sichtbaren `**`, Backticks und
 * Tabellenstrichen.
 *
 * Bewusst klein gehalten: Überschriften, Listen, Tabellen, Trennlinien, fett,
 * kursiv, Code, Verweise. Kein vollständiges Markdown — was hier ankommt,
 * schreiben wir selbst.
 *
 * Die Farben haben eine Regel in dark-mode.css;
 * ohne Angabe griffe
 * beim Verweis das Browser-Standardblau, das im Dark Mode schlecht lesbar ist.
 */
function _mdInline(s) {
  return esc(s)
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    // Kursiv NACH fett — danach sind keine ** mehr übrig
    .replace(/\*([^*\n]+)\*/g,'<em>$1</em>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    // color:#0369a1 hat eine Regel in dark-mode.css und wird im
    // Dark Mode zu #7dd3fc umgeschaltet. Ohne Angabe griffe das Browser-Standardblau,
    // das auf dunklem Grund schlecht lesbar ist — eine globale a-Regel gibt es nicht.
    .replace(/(https?:\/\/[^\s<)]+)/g,
             '<a href="$1" target="_blank" rel="noopener" style="color:#0369a1">$1</a>');
}
function _mdToHtml(md) {
  var out = [], tbl = null;
  // In Absätze zerlegen (Leerzeile trennt), Tabellen/Listen bleiben zeilenweise
  var blocks = String(md || '').replace(/\r\n/g, '\n').split(/\n{2,}/);
  blocks.forEach(function(block) {
    var lines = block.split('\n').filter(function(l) { return l.trim() !== ''; });
    if (!lines.length) return;
    // Tabelle: mindestens zwei Zeilen, alle beginnen mit |
    if (lines.length >= 2 && lines.every(function(l) { return l.trim().charAt(0) === '|'; })) {
      var rows = lines.filter(function(l) { return !/^\|[\s:|-]+\|$/.test(l.trim()); });
      var html = '<table style="width:100%;border-collapse:collapse;margin:8px 0;font-size:12px">';
      rows.forEach(function(l, i) {
        var cells = l.trim().replace(/^\||\|$/g, '').split('|');
        var tag = i === 0 ? 'th' : 'td';
        html += '<tr>' + cells.map(function(c) {
          return '<' + tag + ' style="border:1px solid #e2e8f0;padding:4px 8px;text-align:left">'
                 + _mdInline(c.trim()) + '</' + tag + '>';
        }).join('') + '</tr>';
      });
      out.push(html + '</table>');
      return;
    }
    // Überschrift
    var h = lines[0].match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      var lvl = Math.min(h[1].length + 1, 4);
      out.push('<h' + lvl + ' style="margin:14px 0 6px;font-size:' + (16 - h[1].length) + 'px">'
               + _mdInline(h[2]) + '</h' + lvl + '>');
      lines = lines.slice(1);
      if (!lines.length) return;
    }
    // Trennlinie
    if (lines.every(function(l) { return /^-{3,}$/.test(l.trim()); })) {
      out.push('<hr style="border:none;border-top:1px solid #e2e8f0;margin:12px 0">');
      return;
    }
    // Liste
    if (lines[0].trim().charAt(0) === '-') {
      var items = [], cur = '';
      lines.forEach(function(l) {
        if (/^\s*-\s+/.test(l)) { if (cur) items.push(cur); cur = l.replace(/^\s*-\s+/, ''); }
        else { cur += ' ' + l.trim(); }     // Fortsetzungszeile anhängen
      });
      if (cur) items.push(cur);
      out.push('<ul style="margin:6px 0 6px 18px;padding:0">'
        + items.map(function(i) { return '<li style="margin:2px 0">' + _mdInline(i) + '</li>'; }).join('')
        + '</ul>');
      return;
    }
    // Normaler Absatz: harte Umbrüche zu Leerzeichen zusammenziehen
    out.push('<p style="margin:0 0 10px">' + _mdInline(lines.join(' ')) + '</p>');
  });
  return out.join('');
}

/* Ursache eines gefangenen Fehlers sichtbar machen.
 *
 * Ein catch-Zweig, der den Fehler verwirft und eine allgemeine Meldung zeigt
 * („Nutzungsbedingungen konnten nicht geladen werden"), verdeckt etwa einen
 * ReferenceError im eigenen Code.
 * Mit „… : _mdEscape is not defined" im Text ist die Ursache sofort sichtbar.
 *
 * Deshalb tut die Funktion beides: sie protokolliert den vollständigen Fehler
 * samt Aufrufkette in der Konsole UND liefert einen kurzen Anhang für die
 * Anzeige. Rückgabe ist ein FERTIGES Textstück inklusive Klammern, damit die
 * Aufrufstelle nur anhängen muss:
 *
 *     catch (e) { el.textContent = 'Netzwerkfehler' + ursache(e, 'certTerms'); }
 *
 * Ist keine Ursache zu ermitteln, bleibt der Satz ohne Anhang — ein
 * angehängtes „(undefined)" hilft niemandem.
 */
function ursache(e, ort) {
  try { console.error('[' + (ort || 'unbekannt') + ']', e); } catch (_) { /* Konsole fehlt */ }
  var t = '';
  if (e == null) t = '';
  else if (typeof e === 'string') t = e;
  else t = e.message || e.name || String(e);
  t = String(t).trim();
  if (!t || t === '[object Object]') return '';
  return ' (' + (t.length > 160 ? t.slice(0, 157) + '…' : t) + ')';
}


/* Fehler DIREKT am betroffenen Feld anzeigen — nicht am Ende des Abschnitts.
 *
 * Steht eine Feldmeldung („Mindestbetrag 25 €.") in der Sammelmeldung ganz
 * unten und das Eingabefeld weiter oben, sieht man bei einem langen Abschnitt
 * beides nie gleichzeitig; man liest eine Rüge und muss suchen,
 * worauf sie sich bezieht.
 *
 * Die Meldung wird als Geschwister direkt hinter das Feld gehängt und beim
 * nächsten Aufruf wiederverwendet, damit sich bei mehrfacher Eingabe nichts
 * stapelt. `fieldClear()` räumt sie weg, sobald der Wert wieder stimmt.
 *
 * Farbe kommt aus dem CSS (.field-msg[data-state]) — hier wird nur der Zustand
 * gesetzt, nie eine Farbe: per JS gesetzte Farben normalisiert der Browser zu
 * rgb(), die Dunkelmodus-Regeln griffen dann nicht.
 */
function fieldMsg(el, text, ok) {
  if (typeof el === 'string') el = document.getElementById(el);
  if (!el) return;
  var box = el.nextElementSibling;
  if (!box || !box.classList || !box.classList.contains('field-msg')) {
    box = document.createElement('div');
    box.className = 'field-msg';
    el.parentNode.insertBefore(box, el.nextSibling);
  }
  box.textContent = text;
  box.dataset.state = ok ? 'ok' : 'err';
  box.style.display = 'block';
  // Auch das Feld selbst kennzeichnen: bei mehreren Eingaben nebeneinander ist
  // sonst nicht zu sehen, welches gemeint ist.
  el.dataset.invalid = ok ? '' : '1';
  // Liegt das Feld in einem eingeklappten Bereich, wäre die Rüge unsichtbar —
  // der Vorgang bräche scheinbar grundlos ab. Deshalb alle umschliessenden
  // <details> aufklappen. Das gehört hierher und nicht an die Aufrufstellen,
  // sonst muss jede künftige daran denken.
  if (!ok && el.closest) {
    var d = el.closest('details');
    while (d) {
      d.open = true;
      d = d.parentElement && d.parentElement.closest ? d.parentElement.closest('details') : null;
    }
  }
}

function fieldClear(el) {
  if (typeof el === 'string') el = document.getElementById(el);
  if (!el) return;
  var box = el.nextElementSibling;
  if (box && box.classList && box.classList.contains('field-msg')) box.style.display = 'none';
  el.dataset.invalid = '';
}

/* Getrimmter Wert eines Eingabefeldes (Element oder ID); '' wenn es fehlt.
 * Statt `(document.getElementById(x).value || '').trim()` an jeder Stelle. */
function feldWert(el) {
  if (typeof el === 'string') el = document.getElementById(el);
  return el ? String(el.value == null ? '' : el.value).trim() : '';
}


/* Lange Erklärtexte auf zwei Zeilen kürzen, mit „mehr"/„weniger".
 *
 * Lange Hinweistexte (300–480 Zeichen) drängen das Bedienbare nach unten und werden gerade deshalb nicht gelesen.
 *
 * Warum die Zeilenbegrenzung per CSS und kein Aufteilen am ersten Satz: Text zu
 * zerlegen geht an Abkürzungen („z.B.", „i.S.d.", „Ziffer 6.11") schief. Die
 * Begrenzung braucht den Inhalt gar nicht zu kennen, wirkt bei jedem künftigen
 * Text und lässt sich ohne Änderung an den Vorlagen einführen.
 *
 * Ohne JavaScript bleibt der volle Text stehen — die Kürzung ist eine Zutat,
 * keine Voraussetzung fürs Lesen.
 *
 * Nur Block-Elemente. Die Kürzung setzt `display:-webkit-box`; bei einem
 * inline stehenden Hinweis hinter einem Feld macht das aus ihm einen Block und
 * verschiebt das Layout, ohne Platz zu sparen.
 *
 * ⚠️ Nicht am Tag festmachen („keine span"): Auf den Einstellungsseiten stehen
 * Hinweise regelmässig als `span.hint` mit `display:block` unter dem Feld und
 * laufen auf einem Telefon über vier Zeilen. Entscheidend
 * ist nicht das Tag, sondern wie das Element tatsächlich dargestellt wird —
 * und das steht nicht im Quelltext, sondern erst im Browser.
 *
 * Ob gekürzt wird, entscheidet die Messung. Eine Zeichenschwelle (etwa 150)
 * taugt nicht, denn wie viel sichtbar ist, hängt an der Breite des Kastens:
 * In einer breiten Karte stehen 250 Zeichen bequem in zwei Zeilen — der
 * Schalter verspräche dann „mehr", und beim Klick käme nichts dazu.
 *
 * Also wird nach dem Setzen der Begrenzung nachgesehen, ob der Text
 * tatsächlich überläuft (scrollHeight > clientHeight). Nur dann bekommt er
 * einen Schalter.
 */
function _hintMessbar(p) {
  // Unsichtbar (eingeklappter Bereich, geschlossenes <details>, Karte mit
  // display:none): Höhen sind 0, jede Messung wertlos.
  return !!p.offsetParent || p.offsetHeight > 0;
}

function _hintBewerten(p, schalter) {
  var vorher = p.dataset.clamp;
  p.dataset.clamp = 'zu';
  // Nicht "ein Pixel mehr", sondern "mindestens eine weitere Zeile": Rundung
  // und Unterlängen lassen Absätze um wenige Pixel überlaufen, ohne dass
  // etwas verborgen ist. Bei -webkit-line-clamp:2 ist clientHeight/2
  // eine Zeile; ein Viertel davon liegt sicher über jedem Rundungsrest und
  // sicher unter einer echten Zeile.
  var laeuftUeber = p.scrollHeight - p.clientHeight > p.clientHeight / 4;
  if (!laeuftUeber) {
    p.dataset.clamp = 'aus';                                // CSS greift nur bei "zu"
  } else if (vorher === 'auf') {
    p.dataset.clamp = 'auf';                                // vom Nutzer geöffnet: so lassen
  }
  if (schalter) schalter.style.display = laeuftUeber ? '' : 'none';
  return laeuftUeber;
}

function _hintAusstatten(p) {
  if (!_hintBewerten(p, null)) return;
  _hintSchalterAnlegen(p);
}

function _hintSchalter(p) {
  var s = p.nextElementSibling;
  return s && s.classList.contains('hint-toggle') ? s : null;
}

function _hintSchalterAnlegen(p) {
  var schalter = document.createElement('button');
  schalter.type = 'button';
  schalter.className = 'hint-toggle';
  schalter.textContent = 'mehr';
  // Unter seinem Text: ein eingerückter Erklärtext (etwa unter einem Kästchen)
  // nimmt seinen Schalter mit.
  schalter.style.marginLeft = getComputedStyle(p).marginLeft;
  schalter.addEventListener('click', function () {
    var zu = p.dataset.clamp === 'zu';
    p.dataset.clamp = zu ? 'auf' : 'zu';
    schalter.textContent = zu ? 'weniger' : 'mehr';
  });
  p.parentNode.insertBefore(schalter, p.nextSibling);
}

/* Noch unsichtbare Texte: Bewertung aufschieben, bis sie eine Box haben.
 *
 * Ein unsichtbarer Text hat keine Höhe; ob er überläuft, lässt sich erst
 * messen, wenn er angezeigt wird (nachgeladene Abschnitte). */
var _hintBeobachter = null;
function _hintAufschieben(p) {
  if (typeof IntersectionObserver === 'undefined') {
    // Ohne Beobachter bleibt nur die Schätzung — betrifft nur sehr alte Browser
    if ((p.textContent || '').trim().length >= 150) _hintAusstatten(p);
    return;
  }
  p.dataset.clampWait = '1';   // damit ein zweiter Lauf ihn nicht erneut aufnimmt
  if (!_hintBeobachter) {
    _hintBeobachter = new IntersectionObserver(function (eintraege) {
      eintraege.forEach(function (e) {
        if (!e.isIntersecting) return;
        _hintBeobachter.unobserve(e.target);
        delete e.target.dataset.clampWait;
        _hintAusstatten(e.target);
      });
    });
  }
  _hintBeobachter.observe(p);
}

function initHintClamps(root) {
  var scope = root || document;
  var texte = scope.querySelectorAll(
    '.hint:not([data-clamp]):not([data-clamp-wait])');
  Array.prototype.forEach.call(texte, function (p) {
    if (!_hintMessbar(p)) { _hintAufschieben(p); return; }
    // Inline dargestellte Hinweise bleiben aussen vor — siehe Kopfkommentar.
    var anzeige = getComputedStyle(p).display;
    if (anzeige === 'inline' || anzeige === 'inline-block') return;
    _hintAusstatten(p);
  });
}


/* Nachgerenderte Abschnitte: neue Erklärtexte selbst aufnehmen.
 *
 * `initHintClamps()` erfasst, was beim Aufruf im DOM steht. Ein Hinweis, den
 * eine Ladefunktion später einfügt, bekommt nie einen Schalter — auch der
 * IntersectionObserver hilft nicht, denn angemeldet wird nur, was der Lauf
 * gesehen hat.
 *
 * Nicht zu verwechseln mit Hinweisen, die auf den IntersectionObserver warten
 * (`data-clamp-wait`) — die bekommen ihren Schalter, sobald man hinscrollt.
 *
 * Der Beobachter erfasst deshalb jeden später eingefügten Erklärtext, auch
 * auf Seiten, die heute keinen nachladen. Entprellt, weil beim Nachladen viele
 * Änderungen kurz hintereinander kommen.
 */
/* Neubewertung eines schon bewerteten Hinweises (Breite oder Text geändert).
 *
 * ⚠️ Läuft er jetzt über und hat noch keinen Schalter, bekommt er einen. Nur
 * zu kürzen reicht nicht: Ein Hinweis, dessen Text ein Skript erst NACH dem
 * Seitenaufbau setzt (DMARC-Ziel, „Letzter Abruf …“), gilt leer als „passt“,
 * bekommt keinen Schalter — und würde beim nächsten resize (am Telefon reicht
 * das Ein-/Ausblenden der Adressleiste) auf zwei Zeilen gekürzt, ohne Weg
 * zurück. `data-clamp="nie"` aus der Vorlage bleibt unangetastet. */
function _hintNeuBewerten(p) {
  var c = p.dataset.clamp;
  if (c === 'auf' || c === 'nie') return;
  var s = _hintSchalter(p);
  if (_hintBewerten(p, s) && !s) _hintSchalterAnlegen(p);
}

var _hintNachzuegler, _hintGeaendert = [];
if (typeof MutationObserver !== 'undefined') {
  new MutationObserver(function (aenderungen) {
    aenderungen.forEach(function (m) {
      var el = m.target.nodeType === 1 ? m.target : m.target.parentElement;
      var h = el && el.closest ? el.closest('.hint[data-clamp]') : null;
      if (h && _hintGeaendert.indexOf(h) < 0) _hintGeaendert.push(h);
    });
    clearTimeout(_hintNachzuegler);
    _hintNachzuegler = setTimeout(function () {
      var liste = _hintGeaendert; _hintGeaendert = [];
      liste.forEach(function (h) { if (h.isConnected) _hintNeuBewerten(h); });
      initHintClamps(document);
    }, 120);
  }).observe(document.documentElement, {childList: true, subtree: true, characterData: true});
}

/* Bei geänderter Fensterbreite passt derselbe Text plötzlich in zwei Zeilen
 * — oder eben nicht mehr. Ohne Neubewertung bliebe ein Schalter stehen, der
 * nichts mehr aufzuklappen hat. Vom Nutzer geöffnete Texte bleiben offen. */
var _hintZeitgeber;
window.addEventListener('resize', function () {
  clearTimeout(_hintZeitgeber);
  _hintZeitgeber = setTimeout(function () {
    document.querySelectorAll('.hint[data-clamp]').forEach(_hintNeuBewerten);
  }, 150);
});


// ── Zuletzt getroffene Auswahl merken ────────────────────────────────────────
//
// Wer immer dieselbe Signatur prüft, soll sie nicht bei jedem Öffnen neu
// wählen müssen. Gleichzeitig darf eine gemerkte Wahl, die es nicht mehr gibt
// (Postfach entfernt, Vorlage gelöscht), nie zu einer leeren Auswahl führen —
// dann stünde die Seite mit gefülltem Feld und leerer Fläche da.
//
// Bewusst allgemein: dieselbe Regel gilt für Postfach, Signatur, Banner und
// Disclaimer — eine Fassung statt vier Kopien, damit die Regel überall gleich
// bleibt.
// Der LEERE Wert wird mitgemerkt, nicht gelöscht: „— keine —" ist eine
// Entscheidung und keine fehlende Angabe. Wer den Banner bewusst weglässt,
// soll ihn beim nächsten Öffnen nicht wieder vorgesetzt bekommen.
//
// Für Auswahlen, in denen der leere Wert gar nicht vorkommt (das Postfach),
// bleibt es folgenlos: `auswahlWaehlen()` verwirft ihn, weil er nicht in der
// Liste der erlaubten Werte steht, und greift zur Vorgabe.
function auswahlMerken(schluessel, wert) {
  try { localStorage.setItem(schluessel, wert || ''); }
  catch (e) { /* privates Fenster o.ä. — dann eben ohne Gedächtnis */ }
}

function auswahlLesen(schluessel) {
  try { return localStorage.getItem(schluessel); }
  catch (e) { return null; }
}

// `erlaubte` sind die tatsächlich vorhandenen Werte. `vorgabe` greift, wenn
// nichts gemerkt ist oder das Gemerkte verschwunden ist; ohne Vorgabe fällt es
// auf den ersten Eintrag zurück.
function auswahlWaehlen(sel, schluessel, erlaubte, vorgabe) {
  const gemerkt = auswahlLesen(schluessel);
  let wahl;
  if (gemerkt !== null && erlaubte.includes(gemerkt)) wahl = gemerkt;
  else if (vorgabe !== undefined && erlaubte.includes(vorgabe)) wahl = vorgabe;
  else wahl = erlaubte[0] || '';
  sel.value = wahl;
  return wahl;
}

// Das Vorschau-Postfach — gemeinsam für Editor-Live-Vorschau und
// Vorschau-Seite. Zwei Kopien liefen sonst auseinander, und wer zwischen
// beiden wechselt, bekäme unterschiedliche Vorauswahlen.
const VORSCHAU_POSTFACH_SCHLUESSEL = 'exo.vorschau.postfach';

function vorschauPostfachMerken(email) {
  auswahlMerken(VORSCHAU_POSTFACH_SCHLUESSEL, email);
}

function vorschauPostfachWaehlen(sel, adressen) {
  // Ohne Vorgabe: das erste Postfach der Liste. Eine leere Auswahl wäre hier
  // nutzlos — es gibt nichts anzuzeigen, solange kein Postfach gewählt ist.
  const wahl = auswahlWaehlen(sel, VORSCHAU_POSTFACH_SCHLUESSEL, adressen);
  return wahl;
}


/* ────────────────────────────────────────────────────────────────────────────
 * Ungespeicherte Änderungen sichtbar machen
 *
 * Auf den Einstellungsseiten stehen viele Speichern-Knöpfe. Ohne gemeinsame
 * Linie ist vor einem Feld nicht zu erkennen, ob es einen Knopf braucht, welchen, und ob
 * das Drücken etwas bewirkt hat. Einzelne Schalter speichern sofort, andere
 * nicht — optisch identisch.
 *
 * `speicherWache()` beantwortet beides am selben Ort:
 *
 *   unverändert  → Knopf ist ausgegraut, daneben steht nichts
 *   geändert     → Knopf wird bedienbar, daneben „noch nicht gespeichert"
 *   gespeichert  → „gespeichert" für ein paar Sekunden, dann wieder still
 *
 * Der Knopf ist damit kein stummes Angebot mehr, sondern eine Aussage: Solange
 * er grau ist, gibt es nichts zu sichern.
 *
 * ⚠️ Farben ausschliesslich über `data-zustand` im CSS (siehe style.css und
 * dark-mode.css). In JS gesetzte Farben normalisiert der Browser zu rgb(), und
 * die Dark-Mode-Selektoren greifen dann nicht mehr.
 * ──────────────────────────────────────────────────────────────────────────── */

/* Vergleichswert über alle Felder eines Abschnitts.
 *
 * JSON statt Aneinanderhängen: Bei `join('')` wären ["ab", "c"] und ["a", "bc"]
 * derselbe Wert — zwei Felder, deren Inhalte zusammen gleich bleiben, während
 * sich beide geändert haben. Selten, aber lautlos.
 */
function _speicherStand(els) {
  return JSON.stringify(els.map(_speicherWert));
}

function _speicherWert(el) {
  if (!el) return '';
  if (el.type === 'checkbox' || el.type === 'radio') return el.checked ? '1' : '0';
  return el.value != null ? String(el.value) : '';
}

// ── Container-Modus für speicherWache ───────────────────────────────────────
//
// Manche Speichern-Knöpfe haben keine feste Feldliste: Benutzer-Overrides,
// eigene Variablen und S/MIME-Regeln bestehen aus Zeilen, die zur Laufzeit entstehen und verschwinden; die Key-Vault-Wahl
// ist eine Radiogruppe ohne id.
//
// `data-wache-container="#id"` überwacht stattdessen alles, was in einem
// Bereich steht — auch das, was es beim Laden noch nicht gab.
//
// ⚠️ Die ANZAHL der Zeilen gehört in den Vergleichswert. Wer eine leere Zeile
// hinzufügt oder eine gefüllte löscht, hat etwas geändert; ohne die Anzahl
// wäre „drei leere Felder" derselbe Stand wie „keine Felder".

function _speicherFelder(container) {
  return Array.prototype.slice.call(
    container.querySelectorAll('input, select, textarea'));
}

function _speicherStandContainer(container) {
  const els = _speicherFelder(container);
  return JSON.stringify([els.length].concat(els.map(_speicherWert)));
}

/* knopf   — der Speichern-Knopf (Element oder id)
 * felder  — Elemente oder ids, deren Änderung diesen Knopf betrifft
 * options — {hinweisId} für ein vorhandenes Meldungsfeld; sonst wird eines
 *           ans Ende der Knopfzeile (.actions) gesetzt, ohne Zeile direkt
 *           hinter den Knopf.
 *
 * Rückgabe: {erledigt(), fehlgeschlagen(), zuruecksetzen()} — `erledigt()`
 * nach erfolgreichem Speichern aufrufen; es merkt sich den neuen Stand als
 * „unverändert".
 */
function speicherWache(knopf, felder, options) {
  const opt = options || {};
  const btn = typeof knopf === 'string' ? document.getElementById(knopf) : knopf;
  const behaelter = opt.container
    ? (typeof opt.container === 'string' ? document.querySelector(opt.container) : opt.container)
    : null;
  // ⚠️ Bereich UND Einzelfelder, nicht Bereich ODER Einzelfelder.
  //
  // Ein gesetzter Bereich darf die Feldliste nicht verdrängen: Nicht alles
  // Überwachte steht beieinander — beim Signatur-Baukasten etwa nicht: Die Bausteine liegen in der linken Spalte, der Betreff einer
  // Nachricht an Postfachinhaber darüber im Kopf. Den Bereich weiter zu fassen
  // hilft nicht; dann läge die Postfachauswahl der Vorschau
  // mit darin und jeder Wechsel dort meldete eine ungespeicherte Änderung.
  const els = (felder || [])
    .map(f => (typeof f === 'string' ? document.getElementById(f) : f))
    .filter(Boolean);
  if (!btn || (!behaelter && !els.length)) {
    return {erledigt() {}, fehlgeschlagen() {}, zuruecksetzen() {}};
  }
  const standJetzt = () => JSON.stringify([
    behaelter ? _speicherStandContainer(behaelter) : 0,
    els.length ? _speicherStand(els) : 0,
  ]);

  let hinweis = opt.hinweisId ? document.getElementById(opt.hinweisId) : null;
  if (!hinweis) {
    hinweis = document.createElement('span');
    // Am ENDE der Knopfzeile, nicht direkt hinter dem Knopf: Dort schöbe das
    // Ein- und Ausblenden von „✓ gespeichert“ nachfolgende Knöpfe und
    // Ergebnisse seitlich hin und her.
    const zeile = btn.closest('.actions');
    if (zeile) zeile.appendChild(hinweis);
    else btn.insertAdjacentElement('afterend', hinweis);
  }
  hinweis.classList.add('speicher-hinweis');

  let stand = standJetzt();
  let timer = null;

  // Was beim Klick auf Speichern dastand, und ob danach noch jemand etwas geändert hat. Eine Änderung während des
  // Speicherns ging nicht mit hinaus und muss offen bleiben. Ohne sie gilt der Stand NACH dem Speichern: Die Seite darf
  // Felder dabei selbst angleichen (Geheimnisfeld leeren, Schreibweise des Servers übernehmen).
  let gesendet = null, seitherGeaendert = false;
  btn.addEventListener('click', () => { gesendet = standJetzt(); seitherGeaendert = false; }, true);
  const eingabe = () => { seitherGeaendert = true; zeichnen(); };

  // ⚠️ DER BEOBACHTER DARF SICH NICHT SELBST AUSLÖSEN.
  //
  // `zeichnen()` ändert selbst das DOM — `btn.disabled` und den Hinweistext.
  // Liegt der Knopf INNERHALB des beobachteten Bereichs, meldet der
  // MutationObserver genau diese Änderung, ruft `zeichnen()` erneut, und das
  // wieder eine Mutation: eine Endlosschleife, die den Hauptthread festhält.
  // Die Seite erscheint noch fertig gerendert und nimmt danach keinen Klick
  // mehr an — auch das Hauptmenü nicht, denn das hängt am selben Thread.
  //
  // Beim Signatur-Baukasten liegt der Knopf im Bereich (`#baukasten-felder`),
  // bei anderen Container-Wachen ausserhalb der Tabelle. Die Wache muss
  // beide Anordnungen tragen.
  //
  // `beobachter.disconnect()` vor der Änderung und `observe()` danach:
  // Mutationen, die aus dem Zeichnen selbst stammen, kommen damit gar nicht
  // erst in die Warteschlange.
  let beobachter = null, fehlerStand = null;
  const BEOBACHTET = {childList: true, subtree: true,
                      attributes: true, characterData: true};

  function zeichnen() {
    if (beobachter) beobachter.disconnect();
    try {
      const jetzt = standJetzt();
      const offen = jetzt !== stand;
      // Liegt der Knopf im beobachteten Bereich, löst schon die Fehlermeldung ein Zeichnen aus. Sie bleibt stehen, bis
      // jemand etwas ändert.
      if (hinweis.dataset.zustand === 'fehler' && jetzt === fehlerStand) return;
      btn.disabled = !offen;
      _speicherLeisteZeichnen();
      if (offen) {
        clearTimeout(timer);
        hinweis.dataset.zustand = 'offen';
        hinweis.textContent = '← noch nicht gespeichert';
      } else if (hinweis.dataset.zustand === 'offen') {
        hinweis.dataset.zustand = '';
        hinweis.textContent = '';
      }
    } finally {
      // Auch nach einem Fehler wieder anhängen — sonst hört die Wache still auf.
      if (beobachter && behaelter) beobachter.observe(behaelter, BEOBACHTET);
    }
  }

  if (behaelter) {
    // Delegiert statt je Feld gebunden: Zeilen entstehen und verschwinden zur
    // Laufzeit, und eine Bindung an ein Feld, das es noch nicht gibt, geht ins
    // Leere. Der Beobachter fängt zusätzlich das Hinzufügen und Löschen selbst.
    behaelter.addEventListener('input', eingabe);
    behaelter.addEventListener('change', eingabe);
    // Zeile entfernen oder verschieben löst kein input aus.
    behaelter.addEventListener('click', e => { if (!btn.contains(e.target)) seitherGeaendert = true; });
    if (typeof MutationObserver !== 'undefined') {
      beobachter = new MutationObserver(zeichnen);
      beobachter.observe(behaelter, BEOBACHTET);
    }
  }
  // Auch neben einem Bereich: Ein Einzelfeld liegt meist außerhalb, seine Ereignisse kommen dort nie an.
  els.forEach(el => {
    el.addEventListener('input', eingabe);
    el.addEventListener('change', eingabe);
  });
  zeichnen();
  _speicherKnoepfe.push(btn);

  return {
    erledigt(text) {
      const offen = gesendet !== null && seitherGeaendert && gesendet !== standJetzt();
      stand = offen ? gesendet : standJetzt();
      gesendet = null;
      if (offen) { zeichnen(); return; }
      btn.disabled = true;
      _speicherLeisteZeichnen();
      hinweis.dataset.zustand = 'fertig';
      hinweis.textContent = text || '✓ gespeichert';
      clearTimeout(timer);
      timer = setTimeout(() => {
        // Nur löschen, wenn inzwischen nichts Neues geändert wurde.
        if (hinweis.dataset.zustand === 'fertig') {
          hinweis.dataset.zustand = '';
          hinweis.textContent = '';
        }
      }, 4000);
    },
    fehlgeschlagen(text) {
      gesendet = null;
      hinweis.dataset.zustand = 'fehler';
      fehlerStand = standJetzt();
      // Steht der Grund des Servers schon da (savePartial schreibt in denselben Hinweis), bleibt er stehen.
      const grund = hinweis.textContent.startsWith('✗ nicht gespeichert: ') ? hinweis.textContent : '';
      hinweis.textContent = text || grund || '✗ nicht gespeichert';
      btn.disabled = false;
      _speicherLeisteZeichnen();
    },
    zuruecksetzen() {
      stand = standJetzt();
      gesendet = null;
      zeichnen();
    },
    gesperrt() { return hinweis.dataset.zustand !== 'fehler' && standJetzt() === stand; },
  };
}


/* Mitlaufende Leiste: der Speichern-Knopf kommt zum Benutzer.
 *
 * Auf einem Telefon liegen zwischen einem geänderten Feld und seinem Knopf
 * leicht mehrere Bildschirmhöhen. Wer oben etwas ändert, scrollt
 * an ein bis zwei fremden Speichern-Knöpfen vorbei (die richtigerweise
 * gesperrt sind) und muss den eigenen erst finden.
 *
 * Die Leiste erscheint nur, wenn tatsächlich etwas offen ist, und verschwindet
 * nach dem Sichern. Sie ersetzt den Knopf am Abschnitt nicht — dort steht er
 * weiterhin, damit die Zuordnung sichtbar bleibt; sie erspart nur den Weg.
 *
 * Bei mehreren offenen Abschnitten wird nicht stillschweigend alles gesichert:
 * Die Leiste sagt, wie viele es sind, und speichert sie der Reihe nach erst auf
 * Klick. Ein „Speichern", das ungefragt fremde Abschnitte mitnimmt, wäre
 * dieselbe Überraschung wie eine unangekündigte Abbuchung.
 */
function _speicherLeiste() {
  var el = document.getElementById('speicher-leiste');
  if (el) return el;
  el = document.createElement('div');
  el.id = 'speicher-leiste';
  el.className = 'speicher-leiste';
  el.hidden = true;
  el.innerHTML = '<span class="speicher-leiste-text"></span>' +
                 '<button type="button" class="btn primary">Speichern</button>';
  el.querySelector('button').addEventListener('click', function () {
    // Der Reihe nach: Jeder Knopf meldet sein Ergebnis selbst über seine Wache.
    _speicherKnoepfe.filter(function (b) { return b && !b.disabled; })
                    .forEach(function (b) { b.click(); });
  });
  document.body.appendChild(el);
  return el;
}

/* Beschriftung des Abschnitts, zu dem ein Wächter-Knopf gehört.
 *
 * Die Leiste nennt den Abschnitt der offenen Änderung. „Eine Änderung …“
 * allein ließe bei maskierten Feldern in einem eingeklappten Abschnitt
 * nicht erkennen, WAS sich geändert hat (etwa durch Passwort-Autofill).
 * Der Name (bevorzugt `data-wache-label`, sonst die Überschrift des Abschnitts)
 * macht die Leiste zur Sprungmarke. Ohne auffindbaren Namen bleibt der
 * allgemeine Text. */
function _wacheLabel(btn) {
  if (btn.dataset && btn.dataset.wacheLabel) return btn.dataset.wacheLabel.trim();
  var sec = btn.closest && btn.closest('.settings-card, .card, .wizard-step, section, fieldset');
  if (sec) {
    // Die letzte Überschrift VOR dem Knopf in Dokumentreihenfolge, innerhalb der Karte: Hat die Karte mehrere
    // Abschnitte, gehört der Knopf zum nächsten davor — nicht zum ersten. Steht keine davor, bleibt der Name leer
    // (allgemeiner Text); nie eine Überschrift dahinter oder außerhalb der Karte.
    var hs = sec.querySelectorAll('h1, h2, h3, h4, legend, .card-title, .step-title');
    var name = '';
    for (var i = 0; i < hs.length; i++) {
      if (hs[i].compareDocumentPosition(btn) & Node.DOCUMENT_POSITION_FOLLOWING && hs[i].textContent.trim()) {
        name = hs[i].textContent.trim();
      }
    }
    return name;
  }
  return '';
}

function _speicherLeisteZeichnen() {
  var offen = _speicherKnoepfe.filter(function (b) { return b && !b.disabled; });
  var el = _speicherLeiste();
  if (!offen.length) { el.hidden = true; return; }
  el.hidden = false;
  var namen = [];
  offen.forEach(function (b) {
    var l = _wacheLabel(b);
    if (l && namen.indexOf(l) === -1) namen.push(l);
  });
  var text;
  if (offen.length === 1) {
    text = namen.length ? 'Noch nicht gespeichert: ' + namen[0]
                        : 'Eine Änderung ist noch nicht gespeichert';
  } else {
    text = offen.length + ' Abschnitte noch nicht gespeichert'
         + (namen.length ? ': ' + namen.slice(0, 3).join(', ')
                            + (namen.length > 3 ? ' …' : '') : '');
  }
  var span = el.querySelector('.speicher-leiste-text');
  span.textContent = text;
  // Sprungmarke: Klick auf den Text führt zum ersten offenen Abschnitt.
  span.style.cursor = 'pointer';
  span.onclick = function () {
    offen[0].scrollIntoView({behavior: 'smooth', block: 'center'});
  };
}

/* Kein Zeitgeber: `speicherWache()` ruft das nach jedem Zustandswechsel auf.
 * Ein Intervall, das viermal je Sekunde nachsieht, ob sich etwas geändert hat,
 * ist Arbeit für den Fall, dass nichts passiert. */

/* Alle überwachten Knöpfe der Seite — Grundlage für die Warnung beim Verlassen. */
const _speicherKnoepfe = [];

/* Ein bedienbarer Speichern-Knopf heisst: es liegt etwas Ungesichertes an.
 * Der Browser fragt dann beim Verlassen nach — die letzte Sicherung gegen
 * „ich dachte, das sei übernommen". */
window.addEventListener('beforeunload', (e) => {
  if (_speicherKnoepfe.some(b => b && !b.disabled)) {
    e.preventDefault();
    e.returnValue = '';
  }
});


/* Deklarative Einrichtung: `<button id="x" data-wache="feld1,feld2">`
 *
 * Jeden Knopf von Hand zu verdrahten (id suchen, Felderliste pflegen,
 * beim Laden registrieren, Ergebnis zurückmelden) bietet vier Gelegenheiten je
 * Knopf, etwas zu vergessen — und eine vergessene Wache sieht aus wie eine,
 * die nichts zu melden hat. Deshalb steht die Zuordnung dort, wo sie hingehört:
 * am Knopf.
 *
 * Speichernde Funktionen melden das Ergebnis mit `wacheFertig(id, ok)`.
 */
const _wachen = new Map();

function wacheEinrichten(wurzel) {
  // ⚠️ BEIDE Attribute. `data-wache` nennt feste Felder, `data-wache-container`
  // einen Bereich mit wechselndem Inhalt. Wer nur das erste sucht, richtet für
  // Container-Knöpfe gar keine Wache ein — und ein Knopf ohne Wache sieht aus
  // wie einer, bei dem gerade nichts zu tun ist.
  (wurzel || document)
    .querySelectorAll('button[data-wache], button[data-wache-container]')
    .forEach(btn => {
    if (!btn.id || _wachen.has(btn.id)) return;
    const felder = (btn.dataset.wache || '').split(',').map(s => s.trim()).filter(Boolean);
    const behaelter = btn.dataset.wacheContainer || '';
    if (!felder.length && !behaelter) return;
    _wachen.set(btn.id, speicherWache(btn, felder,
                                      {hinweisId: btn.dataset.wacheHinweis || null,
                                       container: behaelter || null}));
  });
}

/* Den Ausgangsstand NEU messen — ohne etwas zu melden.
 *
 * ⚠️ Nötig, sobald der überwachte Bereich ASYNCHRON gefüllt wird. Die Wache
 * misst ihren Ausgangsstand bei `DOMContentLoaded`; kommt der Inhalt erst
 * danach per `fetch`, vergleicht sie hinterher gegen einen leeren Bereich.
 * Zwei Folgen, beide falsch: Auf der frisch geöffneten Seite steht „noch nicht
 * gespeichert", und ein Bereich, der leer bleibt (kein Konto, Ladefehler),
 * lässt den Knopf dauerhaft gesperrt — er sieht dann aus wie einer, bei dem es
 * nichts zu tun gibt.
 *
 * Am Ende der Ladefunktion aufrufen, nicht nach jeder Änderung: Der Sinn ist
 * „so sah es aus, als es ankam". */
function wacheNeuMessen(knopfId) {
  const w = _wachen.get(knopfId);
  if (w) w.zuruecksetzen();
}

/* ok=true → „gespeichert“, ok=false → „nicht gespeichert“, Knopf bleibt bedienbar. */
function wacheFertig(knopfId, ok, text) {
  const w = _wachen.get(knopfId);
  if (!w) return;
  if (ok === false) w.fehlgeschlagen(text); else w.erledigt(text);
}

document.addEventListener('DOMContentLoaded', () => wacheEinrichten(document));

/* Enter in einem Kennwortfeld drückt den Knopf, zu dem es gehört: den aus `data-enter` (Ids, der erste sichtbare gilt),
 * sonst den Speichern-Knopf, der das Feld überwacht. Ein gesperrter Knopf bleibt gesperrt. */
function enterKnopf(feld) {
  const da = k => k && k.getClientRects().length > 0;
  if (feld.dataset.enter) return feld.dataset.enter.split(',').map(i => document.getElementById(i.trim())).find(da);
  return [...document.querySelectorAll('button[data-wache], button[data-wache-container]')].find(k => da(k)
    && ((k.dataset.wache || '').split(',').map(s => s.trim()).includes(feld.id)
        || (k.dataset.wacheContainer && feld.closest(k.dataset.wacheContainer))));
}
document.addEventListener('keydown', e => {
  const feld = e.target;
  if (e.key !== 'Enter' || e.isComposing || !feld.matches || !feld.matches('input[type="password"]')
      || feld.form || feld.hasAttribute('onkeydown')) return;
  const knopf = enterKnopf(feld);
  if (knopf && !knopf.disabled) { e.preventDefault(); knopf.click(); }
});


/* Knopf des laufenden Klicks — für Helfer, die selbst keinen Knopf übergeben
 * bekommen (savePartial). Gesetzt in der Capture-Phase, also vor jedem
 * onclick, und am Ende der Aufgabe wieder geleert: Wer erst nach einem
 * eigenen await speichert, bekommt keinen Knopf statt eines fremden. Ein
 * synthetischer Klick (Speicherleiste: b.click()) läuft als eigenes Ereignis
 * und trägt damit seinen eigenen Knopf. */
let _klickKnopf = null;
document.addEventListener('click', (e) => {
  const k = e.target && e.target.closest &&
            e.target.closest('button, .btn, input[type=button], input[type=submit]');
  if (!k) return;
  _klickKnopf = k;
  setTimeout(() => { if (_klickKnopf === k) _klickKnopf = null; }, 0);
}, true);

/* Knopf des laufenden Klicks oder null — für knopfAktion(klickKnopf(), …) in
 * Funktionen, die per onclick ohne `this` aufgerufen werden. Nur vor dem
 * ersten eigenen await gültig. */
function klickKnopf() { return _klickKnopf; }

/* Einstellungen schreiben — die EINE Fassung.
 *
 * Liefert einen Rückgabewert, damit der Aufrufer weiss, ob es geklappt hat —
 * ohne ihn erschiene eine Erfolgsmeldung auch nach HTTP 400.
 *
 * Farben kommen aus `.speicher-hinweis[data-zustand]` (style.css), nicht aus
 * `el.style.color`: JS-gesetzte Farben normalisiert der Browser zu rgb(), und
 * der Dark-Mode-Selektor greift dann nicht mehr.
 *
 * Der auslösende Knopf ist während des Abrufs gesperrt und zeigt den Pfeil
 * (knopfAktion). Ohne Knopf (Schalter speichern sofort) läuft derselbe Weg
 * ohne Sperre.
 *
 * Rückgabe: true bei Erfolg, false sonst.
 */
async function savePartial(payload, resultElId, ort) {
  return knopfAktion(klickKnopf(), '', () => _savePartial(payload, resultElId, ort));
}

async function _savePartial(payload, resultElId, ort) {
  const el = resultElId ? document.getElementById(resultElId) : null;
  const melde = (zustand, text) => {
    if (!el) return;
    el.classList.add('speicher-hinweis');
    el.dataset.zustand = zustand;
    el.textContent = text;
    if (zustand === 'fertig') {
      setTimeout(() => {
        if (el.dataset.zustand === 'fertig') { el.dataset.zustand = ''; el.textContent = ''; }
      }, 4000);
    }
  };
  try {
    const resp = await fetch('/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    if (resp.ok) { melde('fertig', '✓ gespeichert'); return true; }
    // Den Grund nennt der Server (abgelehnter Wert, fehlendes Recht). Ohne lesbare Antwort bleibt es beim kurzen Text.
    const d = await resp.json().catch(() => ({}));
    const grund = d && (d.error || d.message || d.detail);
    melde('fehler', '✗ nicht gespeichert' + (typeof grund === 'string' && grund ? ': ' + grund : ''));
    return false;
  } catch (e) {
    melde('fehler', '✗ Netzwerkfehler' + ursache(e, ort || 'savePartial'));
    return false;
  }
}


/* Zustimmung zu den Bedingungen einer Zertifizierungsstelle einholen.
 *
 * EIN Dialog für Einzelbestellung, Sammellauf und automatische Bestellung:
 * Ohne Zustimmungsbeleg scheitert jede Bestellung.
 *
 * `betreff` ist das, wofür zugestimmt wird: eine Adresse oder „4 Postfächer".
 * Liefert true/false; der Zeitstempel entsteht beim Aufrufer, denn nur dort ist
 * bekannt, WANN zugestimmt wurde.
 */
function caBedingungenZeigen(betreff, caLabel, termsUrl, docs, knopfText) {
  return new Promise(function(resolve) {
    var overlay = document.createElement('div');
    overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:9000;display:flex;align-items:center;justify-content:center';
    overlay.innerHTML = `
      <div style="background:#fff;border-radius:10px;padding:24px 28px;max-width:480px;width:90%;box-shadow:0 8px 32px rgba(0,0,0,.18)">
        <h3 style="margin:0 0 12px;font-size:16px">Bedingungen der Zertifizierungsstelle</h3>
        <p style="font-size:13px;color:#374151;margin:0 0 14px">
          Für <strong>${esc(betreff)}</strong> wird ein S/MIME-Zertifikat über
          <strong>${esc(caLabel)}</strong> beantragt. Als Zertifikatnehmer musst du
          den Bedingungen der Zertifizierungsstelle zustimmen.
        </p>
        <p style="margin:0 0 10px">
          <a href="${escAttr(termsUrl)}" target="_blank" rel="noopener"
             style="font-size:13px;color:#2563eb;text-decoration:underline">
            ↗ Bedingungen der Zertifizierungsstelle lesen (neues Tab)
          </a>
        </p>
        ${(docs || []).length ? `<p style="margin:0 0 16px;font-size:12px;color:#6b7280">
          Zum Nachschlagen — nicht Gegenstand der Zustimmung:<br>
          ${(docs || []).map(function(d) {
            return `<a href="${escAttr(d.url)}" target="_blank" rel="noopener"
                       style="color:#6b7280;text-decoration:underline">${esc(d.titel || d.url)}</a>`;
          }).join(' · ')}
        </p>` : ''}
        <label style="display:flex;align-items:flex-start;gap:8px;font-size:13px;cursor:pointer;margin-bottom:18px">
          <input type="checkbox" id="_ca-terms-cb" style="margin-top:2px;flex-shrink:0">
          <span>Ich habe die Bedingungen der Zertifizierungsstelle gelesen und akzeptiere sie.</span>
        </label>
        <div style="display:flex;justify-content:flex-end;gap:10px">
          <button id="_ca-terms-cancel" class="btn secondary" style="font-size:13px">Abbrechen</button>
          <button id="_ca-terms-ok" class="btn primary" style="font-size:13px" disabled>${esc(knopfText || 'Bestellung aufgeben')}</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    var cb = overlay.querySelector('#_ca-terms-cb');
    var okBtn = overlay.querySelector('#_ca-terms-ok');
    cb.addEventListener('change', function() { okBtn.disabled = !cb.checked; });
    overlay.querySelector('#_ca-terms-cancel').addEventListener('click', function() {
      document.body.removeChild(overlay); resolve(false);
    });
    okBtn.addEventListener('click', function() {
      document.body.removeChild(overlay); resolve(true);
    });
  });
}

/* ── Erweiterte Einstellungen ein-/ausblenden ─────────────────────────────────
 *
 * EINE Fassung für settings, settings_signature, settings_smime und
 * settings_connect.
 *
 * `id` benennt den Bereich (`sig`, `smime`, …). Alles mit `data-adv="<id>"`
 * folgt dem Schalter; die Wahl überlebt einen Seitenwechsel im
 * Sitzungsspeicher des Browsers.
 */
function _initAdv(id) {
  var show = localStorage.getItem('advsec_' + id) === '1';
  var cb = document.getElementById('adv-cb-' + id);
  if (cb) cb.checked = show;
  document.querySelectorAll('[data-adv="' + id + '"]').forEach(function(el) {
    el.style.display = show ? '' : 'none';
  });
}

function _toggleAdv(id, show) {
  localStorage.setItem('advsec_' + id, show ? '1' : '0');
  document.querySelectorAll('[data-adv="' + id + '"]').forEach(function(el) {
    el.style.display = show ? '' : 'none';
  });
}

// Sprung zu einem Anker (/setup#exo-auto-ausnahme, Links der Aufgaben):
// die KARTE ab ihrem Kopf zeigen, nicht nur die Zielzeile. Sonst landet
// das Ziel unter der festen Navigation, und Kopf samt Schritt-Nummer liegen
// oberhalb — man sieht angeschnittene Knöpfe ohne Kontext.
//
// Zwei Teile: `scroll-padding-top` = Navhöhe (auch für scrollIntoView an
// anderen Stellen; per JS, weil die Navigation auf schmalen Schirmen
// umbricht), und für Anker die Kartenoberkante, solange das Ziel dann
// noch im Bild steht — sonst das Ziel selbst.
//
// Einmal je Seite aufrufen, mit den Klassen der Karten, deren Kopf beim Sprung
// mit ins Bild soll: ankersprungEinrichten('.wizard-step, .settings-card, .card').
function ankersprungEinrichten(kartenSelektor) {
  var KARTE = kartenSelektor || '.card';
  function _navUnten() {
    var nav = document.querySelector('nav');
    return nav ? Math.ceil(nav.getBoundingClientRect().bottom) + 8 : 8;
  }
  function _polster() {
    document.documentElement.style.scrollPaddingTop = _navUnten() + 'px';
  }
  function ankerZeigen(hash) {
    if (!hash || hash.length < 2) return false;
    var ziel;
    try { ziel = document.getElementById(decodeURIComponent(hash.slice(1))); } catch (e) { return false; }
    if (!ziel || !ziel.getClientRects().length) return false;   // fehlt oder unsichtbar
    for (var d = ziel.closest('details'); d; d = d.parentElement && d.parentElement.closest('details')) d.open = true;
    var oben = _navUnten();
    var zielY = ziel.getBoundingClientRect().top + window.scrollY;
    var y = zielY - oben;
    var karte = ziel.closest(KARTE);
    if (karte && karte !== ziel) {
      var karteY = karte.getBoundingClientRect().top + window.scrollY;
      // Mindestens der Anfang des Ziels (bis 80px) muss unter dem Kartenkopf sichtbar bleiben.
      var rest = window.innerHeight - oben;
      if (zielY - karteY + Math.min(80, ziel.offsetHeight) <= rest) y = karteY - oben;
    }
    window.scrollTo(0, Math.max(0, y));
    return true;
  }
  // Der Browser springt beim Laden selbst noch einmal zum Ziel (nach
  // DOMContentLoaded), und Bilder oder spät gefüllte Bereiche verschieben
  // die Karte. Deshalb beim `load` nachziehen — aber nicht mehr, sobald
  // jemand selbst rollt.
  var _selbst = false;
  ['wheel', 'touchstart', 'keydown', 'mousedown'].forEach(function (art) {
    window.addEventListener(art, function () { _selbst = true; }, {passive: true, once: true});
  });
  // Neu laden und Zurück/Vor: Der Browser stellt die letzte Stelle selbst
  // wieder her. Ein Sprung zum Anker der Adresse überschriebe sie — nach
  // jeder Aktion mit location.reload() stünde man wieder beim Einstiegsziel.
  var _nav = (window.performance && performance.getEntriesByType &&
              performance.getEntriesByType('navigation')[0]) || {};
  var _rueckkehr = _nav.type === 'reload' || _nav.type === 'back_forward';
  document.addEventListener('DOMContentLoaded', function () {
    _polster();
    if (!_rueckkehr) ankerZeigen(location.hash);
  });
  window.addEventListener('load', function () {
    _polster();
    if (!_selbst && !_rueckkehr) requestAnimationFrame(function () { ankerZeigen(location.hash); });
  });
  window.addEventListener('resize', _polster);
  window.addEventListener('hashchange', function () { ankerZeigen(location.hash); });
  // Klick auf denselben Anker löst kein hashchange aus.
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href*="#"]');
    if (!a || a.hash !== location.hash || a.pathname !== location.pathname) return;
    if (ankerZeigen(a.hash)) e.preventDefault();
  });
}

// Reiterleisten: sichtbar machen, dass es seitlich weitergeht.
//
// Die Leiste rollt waagerecht, ihre Rollleiste ist aber absichtlich
// versteckt (auf dem Telefon wischt man). Auf dem Desktop fehlt diese
// Geste — ein halb abgeschnittener Reiter sieht dort nicht nach „weiter"
// aus, sondern nach einem Fehler. Deshalb zwei Ergaenzungen: ein Verlauf
// an der Seite, an der es weitergeht (CSS ueber `data-rollen`), und
// Rollen mit dem Mausrad.
//
// ⚠️ Der Zustand wird als data-Attribut gesetzt, nicht als Farbe im
// style-Attribut: JS-gesetzte Inline-Styles normalisiert der Browser zu
// rgb(), und die Dark-Mode-Selektoren greifen danach nicht mehr
// Hier faerbt ohnehin nichts — `mask-image` braucht
// keine Hintergrundfarbe und ist im Dunkelmodus von selbst richtig.

function reiterleistenEinrichten() {

  function _leistenRollhinweis(ul) {
    var rest = ul.scrollWidth - ul.clientWidth;
    // 1px Toleranz: Bei gebrochenen Geraetepixeln (Windows-Skalierung
    // 125/150 %) weichen scrollWidth und clientWidth um Bruchteile ab,
    // und die Leiste zeigte sonst dauerhaft einen Verlauf ohne Inhalt.
    ul.dataset.rollen =
      rest <= 1                     ? 'nein'
      : ul.scrollLeft <= 1          ? 'rechts'
      : ul.scrollLeft >= rest - 1   ? 'links'
                                    : 'beides';
  }
  // Pfeile ‹ › neben der Leiste: Auf dem Desktop gibt es keine Wischgeste,
  // und nicht jede Maus rollt waagerecht. Sichtbar nur in der Richtung, in
  // die die Leiste weiterrollt (data-rollen, Regeln in style.css).
  function _leistenPfeile(ul) {
    var rahmen = document.createElement('div');
    rahmen.className = 'nav-sub-rahmen';
    ul.parentNode.insertBefore(rahmen, ul);
    rahmen.appendChild(ul);
    [['links', '‹', 'Weitere Reiter links', -1], ['rechts', '›', 'Weitere Reiter rechts', 1]]
      .forEach(function (p) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'nav-sub-pfeil';
        b.dataset.richtung = p[0];
        b.textContent = p[1];
        b.setAttribute('aria-label', p[2]);
        b.addEventListener('click', function () {
          ul.scrollBy({ left: p[3] * Math.max(120, ul.clientWidth * 0.7), behavior: 'smooth' });
        });
        rahmen.appendChild(b);
      });
  }
  function _anmelden() {
    var leisten = document.querySelectorAll('.nav-sub-tabs');
    for (var i = 0; i < leisten.length; i++) {
      (function (ul) {
        _leistenPfeile(ul);
        _leistenRollhinweis(ul);
        ul.addEventListener('scroll', function () { _leistenRollhinweis(ul); },
                            { passive: true });
        window.addEventListener('resize', function () { _leistenRollhinweis(ul); });
        ul.addEventListener('wheel', function (e) {
          if (!e.deltaY) return;
          if (ul.scrollWidth - ul.clientWidth <= 1) return;
          ul.scrollLeft += e.deltaY;
          // Nur verschlucken, wenn wirklich gerollt wurde — sonst haengt
          // die Seite am Ende der Leiste fest und rollt nicht weiter.
          e.preventDefault();
        }, { passive: false });
        // Den aktiven Reiter ins Bild holen: Wer ueber die Adresszeile
        // auf einer Seite landet, deren Reiter rechts liegt, saehe ihn
        // sonst nicht — und haette keinen Hinweis, wo er steht.
        var aktiv = ul.querySelector('.nav-sub-tab.active');
        if (aktiv && aktiv.getBoundingClientRect().right > ul.getBoundingClientRect().right) {
          // Auf den Anfang eines Reiters einrasten: Sonst begänne die Leiste
          // mitten im Wort („MIME“ statt „S/MIME“).
          // Lage relativ zur Leiste (offsetLeft zählt ab dem nächsten
          // positionierten Vorfahren, nicht ab der Leiste).
          var basis = ul.getBoundingClientRect().left - ul.scrollLeft;
          var lage = function (el) { return el.getBoundingClientRect().left - basis; };
          var noetig = lage(aktiv) + aktiv.offsetWidth - ul.clientWidth + 16;
          var reiter = ul.querySelectorAll('.nav-sub-tab'), ziel = noetig;
          for (var j = 0; j < reiter.length; j++) {
            if (lage(reiter[j]) >= noetig) { ziel = lage(reiter[j]); break; }
          }
          ul.scrollLeft = Math.min(ziel, lage(aktiv));
        }
      })(leisten[i]);
    }
  }
  _anmelden();
}
