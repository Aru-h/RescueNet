/* RNPlace: drawing a real place (data/real_cities/maps/<id>.json, GET /api/maps/<id>) with its real outlines and streets.
   The simulation itself runs on 10 m blocks and cells; these are what stands there, drawn over them. Coordinates are in
   cells from the sector's north-west corner. Around the sector the real city carries on, faded: it is not simulated.
     RNPlace.streets(x, place, q, ink)            the sector's streets
     RNPlace.water(x, place, q)                   the sector's river
     RNPlace.damage(o, blocks)                    an outline's damage now: its own, or destroyed once its block has collapsed in the run
     RNPlace.buildings(x, place, q, blocks, ink)  the sector's buildings; blocks: { id: damage now }
     RNPlace.around(x, place, q, ox, oy, style)   the faded city around it; style as RNContext.draw's */
(function (root) {
  'use strict';
  var W = 36, R = 36, ROADW = [0, .26, .4, .56, .78], ROADA = [0, .2, .3, .4, .55], WATER = '#1d4263', BANDS = 16;
  function trace(x, rings, q) { rings.forEach(function (r) { r.forEach(function (p, i) { x[i ? 'lineTo' : 'moveTo'](p[0] * q, p[1] * q); }); x.closePath(); }); }
  function shape(x, rings, q, d, ink, lw, a) {
    var N = root.RNNotation, k = d == null ? 'none' : N.damageClass(d);
    x.beginPath(); trace(x, rings, q); x.lineWidth = lw; x.strokeStyle = ink;
    if (k !== 'none') { x.globalAlpha = a; x.fillStyle = N.COLOUR[k]; x.fill('evenodd'); }
    x.globalAlpha = a * (k === 'none' ? .7 : .55); x.stroke(); x.globalAlpha = 1;
  }
  function streets(x, place, q, ink) {
    x.save(); x.strokeStyle = ink; x.lineCap = x.lineJoin = 'round';
    x.beginPath(); x.rect(0, 0, W * q, W * q); x.clip();
    for (var c = 1; c <= 4; c++) {
      x.globalAlpha = ROADA[c]; x.lineWidth = q * ROADW[c]; x.beginPath();
      place.streets.forEach(function (s) { if (s['class'] === c) s.line.forEach(function (p, i) { x[i ? 'lineTo' : 'moveTo'](p[0] * q, p[1] * q); }); });
      x.stroke();
    }
    x.restore();
  }
  function water(x, place, q) {
    x.save(); x.beginPath(); x.rect(0, 0, W * q, W * q); x.clip();
    x.fillStyle = WATER; x.beginPath(); trace(x, place.water || place.around.water, q); x.fill('evenodd'); x.restore();
  }
  function damage(o, blocks) { return blocks && blocks[o.block] === 100 ? 100 : o.damage; }
  function buildings(x, place, q, blocks, ink, lw) {
    x.save(); x.lineJoin = 'round';
    place.outlines.forEach(function (o) { shape(x, o.rings, q, damage(o, blocks), ink, lw || 1, 1); });
    x.restore();
  }
  function fade(px, py) { var d = Math.max(-px, px - W, -py, py - W, 0), k = Math.max(0, 1 - d / R); return k * k * .8; }
  /* streets are cut into short pieces, so that a long one fades along its length */
  function pieces(place) {
    if (place._pieces) return place._pieces;
    var out = [];
    for (var i = 0; i < BANDS * 5; i++) out.push([]);
    place.around.streets.forEach(function (s) {
      for (var i = 1; i < s.line.length; i++) {
        var a = s.line[i - 1], b = s.line[i], n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 2));
        for (var k = 0; k < n; k++) {
          var p = [a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n], r = [a[0] + (b[0] - a[0]) * (k + 1) / n, a[1] + (b[1] - a[1]) * (k + 1) / n];
          var f = fade((p[0] + r[0]) / 2, (p[1] + r[1]) / 2) / .8;
          if (f > .01) out[Math.min(BANDS - 1, Math.floor(f * BANDS)) * 5 + s['class']].push([p, r]);
        }
      }
    });
    return (place._pieces = out);
  }
  function around(x, place, q, ox, oy, style) {
    x.save(); x.translate(ox, oy);
    x.fillStyle = WATER; x.globalAlpha = .45; x.beginPath(); trace(x, place.around.water, q); x.fill('evenodd');
    x.strokeStyle = style.ink; x.lineCap = 'butt';
    pieces(place).forEach(function (list, i) {
      if (!list.length) return;
      var c = i % 5, b = Math.floor(i / 5);
      x.globalAlpha = (b + .5) / BANDS * .8 * ROADA[c]; x.lineWidth = q * ROADW[c]; x.beginPath();
      list.forEach(function (s) { x.moveTo(s[0][0] * q, s[0][1] * q); x.lineTo(s[1][0] * q, s[1][1] * q); }); x.stroke();
    });
    x.lineJoin = 'round';
    place.around.outlines.forEach(function (o) {
      var p = o.rings[0][0], a = fade(p[0], p[1]); if (a < .02) return;
      shape(x, o.rings, q, o.damage, style.mute || style.ink, 1, a);
    });
    x.restore();
  }
  root.RNPlace = { streets: streets, water: water, buildings: buildings, damage: damage, around: around };
})(typeof window !== 'undefined' ? window : globalThis);
