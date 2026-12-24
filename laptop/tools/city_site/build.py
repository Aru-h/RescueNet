#!/usr/bin/env python3
"""Export one recorded city as a static site: the app's own city view and sim page (templates/city.html, sim.html, as
they are now), playable without the app from any static host or as pages of an artifact.

  python3 laptop/tools/city_site/build.py CITY_ID OUT_DIR [--recordings DIR] [--back ../replay.html]

OUT_DIR gets index.html (the city; index.html#t300 opens it at tick 300), sector.html (one sector: sector.html#E-t300),
static/, data/ and runs/. Hosts for artifacts serve no .gz, so a recording travels as base64 inside a .json file and the
page unpacks it. Live runs, take-over and boards need the app and are switched off.
"""
import argparse
import base64
import json
import pathlib
import re
import shutil
import sys

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
import city_data  # noqa: E402
import city_run  # noqa: E402

STATIC = ['shared/rn-sky.js', 'shared/rn-notation.js', 'shared/rn-context.js', 'shared/rn-place.js', 'shared/rn-run.js', 'shared/rn-loader.js',
          'three/three.module.js', 'three/three.core.js', 'three/addons/OrbitControls.js',
          'fonts/archivo-latin.woff2', 'fonts/archivo-latin-ext.woff2', 'fonts/jetbrains-mono-latin.woff2',
          'fonts/jetbrains-mono-latin-ext.woff2', 'fonts/OFL-Archivo.txt', 'fonts/OFL-JetBrainsMono.txt']

CITY_ADAPTER = '''<script>
/* the static export (laptop/tools/city_site): no app behind this page */
window.RN_STATIC = (function () {
  var t = /t(\\d+)$/.exec(location.hash || '');
  return { query: t ? 't=' + t[1] : '', data: 'data/city.json', back: %(back)s, place: function (s) { return 'data/place_' + s.sector + '.json'; },
    cityHref: function (t) { return 'index.html#t' + t; }, sectorHref: function (s, t) { return 'sector.html#' + s.sector + '-t' + t; } };
})();
window.addEventListener('hashchange', function () { location.reload(); });
</script>
'''

SECTOR_ADAPTER = '''<script>
/* the static export (laptop/tools/city_site): no app behind this page. It plays one recorded sector of the city and
   answers the app's /api/ calls from the files beside it */
window.RN_STATIC = (function () {
  var FILES = %(files)s, m = /^#([A-Z])(?:-t(\\d+))?$/.exec(location.hash || ''), L = m && FILES[m[1]] ? m[1] : %(centre)s;
  return { sector: L, file: FILES[L], query: 'run=' + encodeURIComponent(FILES[L]) + (m && m[2] ? '&t=' + m[2] : ''),
    cityHref: function (t) { return 'index.html#t' + t; }, runHref: function (t) { return '#' + L + '-t' + t; },
    sectorHref: function (s, t) { return '#' + s.sector + '-t' + t; } };
})();
window.addEventListener('hashchange', function () { location.reload(); });
(function () {
  var real = window.fetch.bind(window), S = window.RN_STATIC;
  var json = function (o, status) { return new Response(JSON.stringify(o), { status: status || 200, headers: { 'Content-Type': 'application/json' } }); };
  window.fetch = function (url, opts) {
    if (typeof url !== 'string' || url.indexOf('/api/') !== 0) return real(url, opts);
    if (/^\\/api\\/recordings\\/[^/]+\\/preview$/.test(url)) return real('data/around_' + S.sector + '.json').then(function (r) { return r.json(); }).then(function (c) { return json(c.place ? c : { context: c }); });
    if (/^\\/api\\/recordings\\/[^/]+$/.test(url)) return real('runs/' + S.sector + '.json').then(function (r) { if (!r.ok) throw new Error('This sector could not be read.'); return r.json(); }).then(function (j) {
      var bin = atob(j.data), b = new Uint8Array(bin.length); for (var i = 0; i < bin.length; i++) b[i] = bin.charCodeAt(i);
      return new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip')), { headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
    });
    return Promise.resolve(json({ status: 'error', message: 'This copy plays recorded runs only; live runs need the RescueNet app.' }, 409));
  };
})();
</script>
<style>#takeover { display: none !important; }</style>
'''


def page(name, adapter):
    """A template with the app's absolute /static/ paths made relative ('./': import maps take nothing barer) and the
    adapter put before every other script."""
    html = (TOOLS / 'templates' / name).read_text()
    if '{{' in html or '{%' in html:
        raise SystemExit(f'{name} now uses template tags; the export copies it as plain HTML')
    html = html.replace('/static/', './static/')
    head = re.search(r'<title>.*?</title>\n', html)
    return html[:head.end()] + adapter + html[head.end():]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('city_id')
    ap.add_argument('out')
    ap.add_argument('--recordings', default=str(TOOLS / 'recordings'))
    ap.add_argument('--back', default=None, help="where the city's back link goes (default: no back link)")
    a = ap.parse_args()
    recordings, out = pathlib.Path(a.recordings), pathlib.Path(a.out)
    city = city_data.overview(recordings, a.city_id)
    if city is None:
        raise SystemExit(f'no city {a.city_id} in {recordings}')
    for d in ('data', 'runs', 'static/shared', 'static/three/addons', 'static/fonts'):
        (out / d).mkdir(parents=True, exist_ok=True)
    for f in STATIC:
        shutil.copyfile(TOOLS / 'static' / f, out / 'static' / f)
    shutil.copyfile(TOOLS / 'static/three/LICENSE', out / 'static/three/LICENSE.txt')
    (out / 'static/fonts/fonts.css').write_text((TOOLS / 'static/fonts/fonts.css').read_text().replace('/static/fonts/', ''))
    (out / 'data/city.json').write_text(json.dumps(city, separators=(',', ':')))
    for s in city['sectors']:
        letter = s['sector']
        around = city_data.context(city, letter)
        if s.get('map'):                          # a real place: its outlines, for the city and (with its surroundings) the sector
            now = (city_run.load_place(city['place']['id']) or {'maps': {}})['maps'].get((s['col'], s['row']))
            if now != s['map']:
                raise SystemExit(f"sector {letter} was run on a map that is not here or has changed since")
            place = json.loads((city_run.MAPS_DIR / f"{s['map']['id']}.json").read_text(encoding='utf-8'))
            around = {'context': None, 'place': place}
            (out / f'data/place_{letter}.json').write_text(json.dumps(city_data.inside(place), separators=(',', ':')))
        (out / f'data/around_{letter}.json').write_text(json.dumps(around, separators=(',', ':')))
        (out / f'runs/{letter}.json').write_text(json.dumps({'file': s['file'], 'encoding': 'gzip+base64',
                                                             'data': base64.b64encode((recordings / s['file']).read_bytes()).decode()}))
    files = {s['sector']: s['file'] for s in city['sectors']}
    centre = sorted(files)[len(files) // 2]
    html = page('city.html', CITY_ADAPTER % {'back': json.dumps(a.back)})
    if not a.back:
        html = html.replace('<a class="back mono" id="back" href="/replay">', '<a class="back mono" id="back" hidden href="#">')
    (out / 'index.html').write_text(html)
    (out / 'sector.html').write_text(page('sim.html', SECTOR_ADAPTER % {'files': json.dumps(files), 'centre': json.dumps(centre)}))
    made = [p for p in out.rglob('*') if p.is_file()]
    print(f'{a.city_id} -> {out}: {len(made)} files, {sum(p.stat().st_size for p in made) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
