// Netz-Sperre für Node-Kindprozesse der Tests (netz_sperre.py): nur der eigene Rechner und Pipes.
const net = require('net');
const echt = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...a) {
  const o = Array.isArray(a[0]) ? a[0][0] : a[0];
  const host = o && typeof o === 'object' ? (o.path ? '' : o.host) : (typeof o === 'number' && typeof a[1] === 'string' ? a[1] : '');
  if (host && !/^(localhost|127\.\d+\.\d+\.\d+|::1)$/i.test(host)) throw new Error('Netz-Sperre der Tests: ' + host);
  return echt.apply(this, a);
};
