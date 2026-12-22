/* Kennzahlen eingelieferter Gerätepost als Kacheln.
 *
 * Gemeinsam für das Dashboard des EXO SMTP Relay und die Relay-Seite des Gateways: Dieselbe Zahl steht an beiden Orten
 * unter demselben Namen.
 *
 *   relayKacheln(ziel, null)     Gerüst mit „–“, solange nichts geladen ist
 *   relayKacheln(ziel, zahlen)   zahlen: zugestellt, tls, klartext, extern, abgelehnt, geraete, abgewiesen
 *
 * `beschriftung` ersetzt einzelne Texte, etwa {zugestellt: 'Angenommen'}.
 */
/* global esc */
function relayKacheln(ziel, zahlen, beschriftung) {
  var namen = Object.assign({
    zugestellt: 'Zugestellt', tls: 'davon mit TLS', extern: 'davon nach außen',
    abgelehnt: 'Abgelehnt / Fehler', geraete: 'Geräte', abgewiesen: 'Abgewiesene Geräte'}, beschriftung || {});
  var box = typeof ziel === 'string' ? document.getElementById(ziel) : ziel;
  if (!box.firstElementChild) {
    box.innerHTML = Object.keys(namen).map(function (k) {
      return '<div class="stat-card" id="c-' + k + '"><div class="stat-value" id="k-' + k + '">–</div>'
        + '<div class="stat-label">' + esc(namen[k]) + '<span id="k-' + k + '-anteil"></span></div></div>';
    }).join('');
  }
  if (!zahlen) return;
  Object.keys(namen).forEach(function (k) {
    document.getElementById('k-' + k).textContent = String(zahlen[k] || 0);
  });
  // Der Anteil steht in der Beschriftung, nicht im Wert: „25 (78 %)“ in 36px bräche dreizeilig um. Bezug sind die
  // Mails, deren Übertragung erfasst ist, sonst sänke er durch ältere Tage ohne diese Angabe.
  var erfasst = (zahlen.tls || 0) + (zahlen.klartext || 0);
  document.getElementById('k-tls-anteil').textContent = erfasst ? ' (' + Math.round(100 * zahlen.tls / erfasst) + '\u00a0%)' : '';
  document.getElementById('c-tls').classList.toggle('warn', (zahlen.klartext || 0) > 0);
  document.getElementById('c-abgelehnt').classList.toggle('warn', (zahlen.abgelehnt || 0) > 0);
  document.getElementById('c-abgewiesen').classList.toggle('warn', (zahlen.abgewiesen || 0) > 0);
}
