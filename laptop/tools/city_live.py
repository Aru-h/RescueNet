"""A city of several sectors run live: one simulator per sector, all on one clock (docs/REQUIREMENTS.md R8).

The clock is this module's, not the simulators'. They run with no delay of their own, and one tick of the city is one
frame read from each: a simulator that gets ahead blocks on its full output pipe until it is read again. So the sectors
never drift apart, a pause is simply not reading, and the pace can change at any moment. A simulator is at most a tick
or two ahead of the clock, which is when an order sent to it takes effect (its answer says exactly at which tick).

Everything else is as in a recorded city (city_run.py): the same seeds, recordings and index, so a live city that was
left alone is the very same run. Stopping it early keeps what was played.
"""
import gzip
import json
import queue
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import city_data
import city_run

EVENTS = {'STATICENV ': ('static_env', 'env'), 'STATICMAP ': ('static_map', 'map'), 'LIVEFRAME ': ('frame', 'frame'),
          'OVERRIDE ': ('override_was', 'order')}   # the last: an order given before the page joined


def event(line):
    """A recorded line as the sim page's stream sends it (app.py _live_run_response), or None. The JSON is passed on as
    text: a frame is some 50 KB, and every sector sends one a tick."""
    for start, (kind, key) in EVENTS.items():
        if line.startswith(start):
            return f'{{"type":"{kind}","{key}":{line[len(start):].rstrip()}}}'
    return None


class Sector:
    def __init__(self, binary, path, header):
        self.path, self.header, self.letter = path, header, header['city']['sector']
        self.entry = city_run.index_entry(path, header, 0)
        self.reader = city_data.SectorReader()
        self.lock = threading.Lock()              # the recording, the readers' queues and the orders sent
        self.lines, self.orders, self.sent, self.queues = 0, 0, [], []
        self.work = tempfile.TemporaryDirectory(prefix='city_live_')   # the simulator writes side files where it runs
        self.out = gzip.open(path, 'wt', compresslevel=5)
        self._record('RECORDING ' + json.dumps(header))
        self.proc = subprocess.Popen(city_run.sector_command(binary, header), cwd=self.work.name, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def _record(self, line):
        self.out.write(line + '\n')
        self.lines += 1

    def step(self):
        """One tick: take the simulator's lines in up to and including its next frame. False when it has no more."""
        for line in self.proc.stdout:
            if not line.endswith('\n'):
                return False                      # it died in the middle of a line
            line = line.rstrip('\n')
            if line.startswith('OVERRIDEACK '):
                self._answer(line)
            elif line.startswith(city_run.RECORDED):
                with self.lock:
                    frame = self.reader.feed(line)
                    self._record(line)
                    self._tell(event(line))
                if frame is not None:
                    return True
        return False

    def _tell(self, text):
        for q in self.queues:
            q.put(text)

    def _answer(self, line):
        """The simulator answers each order in turn. An applied one is recorded so that a takeover can repeat it."""
        ack = json.loads(line[len('OVERRIDEACK '):])
        with self.lock:
            cmd = self.sent.pop(0) if self.sent else ''
            self._record(line)
            if ack.get('result') == 'applied' and cmd:
                self.orders += 1
                self._record('OVERRIDE ' + json.dumps({'cmd': cmd.split()[0], 'effective_tick': ack['effective_tick'],
                                                       'team_id': ack['team_id'], 'incident_id': ack['incident_id']}))
            self._tell(json.dumps({'type': 'override_ack', **ack, 'cmd': cmd.split()[0] if cmd else None}))

    def order(self, text):
        with self.lock:
            self.proc.stdin.write(text + '\n')
            self.proc.stdin.flush()
            self.sent.append(text)

    def follow(self):
        """Every event of this sector so far, from its recording, then each new one; None now and then while nothing
        happens. Ends when the sector does."""
        q = queue.Queue()
        with self.lock:
            lines, over = self.lines, self.out.closed
            if not over:
                self.out.flush()                  # so the recording can be read up to this line
                self.queues.append(q)
        try:
            with gzip.open(self.path, 'rt') as fh:
                for _ in range(lines):
                    text = event(fh.readline())
                    if text:
                        yield text
            while not over:
                try:
                    text = q.get(timeout=10)
                except queue.Empty:
                    yield None
                    continue
                if text == '':
                    break
                yield text
        finally:
            with self.lock:
                if q in self.queues:
                    self.queues.remove(q)

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        for pipe in (self.proc.stdin, self.proc.stdout):
            try:
                pipe.close()
            except OSError:
                pass                              # an order that was still on its way to it
        with self.lock:
            self.out.close()
            self._tell('')
        self.work.cleanup()


class LiveCity:
    """state: starting -> running (paused or not) -> saving -> done | error."""

    def __init__(self, seed, ticks, fault_profile, link_loss, binary, out, size=3, place=None, delay_ms=200):
        self.index, self.plan = city_run.plan_city(seed, ticks, fault_profile, link_loss, binary, out, size, place)
        self.binary, self.out, self.ticks, self.delay = binary, out, ticks, delay_ms / 1000
        self.ticking = threading.Lock()           # held while a tick is taken in: who holds it sees all sectors at one tick
        self.change = threading.Condition()       # guards what follows; version counts its changes
        self.version, self.tick, self.state, self.message = 0, -1, 'starting', None
        self.paused, self.stopping, self.sectors = True, False, []   # it waits at its first tick until someone watches

    def _set(self, **what):
        with self.change:
            for k, v in what.items():
                setattr(self, k, v)
            self.version += 1
            self.change.notify_all()

    # ---- from the pages ----
    def pause(self, on):
        self._set(paused=bool(on))
        self._tell_clock()

    def pace(self, delay_ms):
        self._set(delay=delay_ms / 1000)
        self._tell_clock()

    def _tell_clock(self):
        """Whoever watches a sector sees the city's clock change, whoever changed it."""
        for s in self.sectors:
            with s.lock:
                s._tell(json.dumps({'type': 'clock', 'paused': self.paused, 'delay_ms': round(self.delay * 1000)}))

    def stop(self):
        self._set(stopping=True)

    def sector(self, letter):
        return next((s for s in self.sectors if s.letter == letter), None)

    def static(self):
        """JSON: the city as the city view first draws it, in city_data.overview's shape, as far as the run has come.
        None before the first tick."""
        with self.ticking:
            if self.tick < 0:
                return None
            return json.dumps({**{k: v for k, v in self.index.items() if k != 'type'}, 'every': city_data.EVERY,
                               'sectors': [s.reader.out(s.entry) for s in self.sectors]}, separators=(',', ':'))

    def news(self, since=-1, version=None, wait=0):
        """JSON: what is new since tick `since`, for a page that has the city up to there. Waits up to `wait` seconds for
        something newer than `version`."""
        with self.change:
            if version is not None:
                self.change.wait_for(lambda: self.version != version, timeout=wait)
        first = max(0, since // city_data.EVERY + 1)   # the first team sample the page does not have
        with self.ticking, self.change:
            got = {k: getattr(self, k) for k in ('version', 'state', 'tick', 'paused', 'message', 'stopping')}
            got.update(city=self.index['id'], ticks=self.ticks, delay_ms=round(self.delay * 1000), first=first, sectors=[
                {'sector': s.letter, 'now': s.reader.now, 'teams': s.reader.samples[first:], 'worksites': s.reader.worksites(),
                 'reports': s.reader.reports} for s in self.sectors])
            return json.dumps(got, separators=(',', ':'))

    # ---- the clock ----
    def run(self):
        """Runs the city to its end, or until stop(). Call it in a thread of its own. Returns the index, or None."""
        failed = None
        try:
            self.sectors = [Sector(self.binary, p, h) for p, h in self.plan]
            with ThreadPoolExecutor(max_workers=len(self.sectors)) as pool:
                due = time.monotonic()
                for t in range(self.ticks):
                    with self.ticking:
                        gone = [s.letter for s, ok in zip(self.sectors, pool.map(Sector.step, self.sectors)) if not ok]
                        if gone:
                            failed = f"the simulator of sector {', '.join(gone)} ended early"
                            break
                        self._set(tick=t, **({'state': 'running'} if t == 0 else {}))
                    due = max(due + self.delay, time.monotonic() - self.delay)   # a slow tick is caught up, a pause is not
                    with self.change:
                        while not self.stopping:
                            left = due - time.monotonic()
                            if self.paused:
                                self.change.wait()
                                due = time.monotonic() + self.delay
                            elif left > 0:
                                self.change.wait(left)
                                due = min(due, time.monotonic() + self.delay)   # the pace may have changed meanwhile
                            else:
                                break
                        if self.stopping:
                            break
                else:                             # played to the end: whatever the simulators still say after their last frame
                    list(pool.map(Sector.step, self.sectors))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            failed = str(exc) or type(exc).__name__
        finally:
            for s in self.sectors:
                s.close()
        frames = self.tick + 1
        if not frames:                            # nothing was played: nothing is kept
            for p, _ in self.plan:
                p.unlink(missing_ok=True)
            self._set(state='error', message=failed or 'The city was stopped before it began.')
            return None
        self._set(state='saving')
        try:
            orders = sum(s.orders for s in self.sectors)
            index = {**self.index, 'ticks': frames, **({'planned_ticks': self.ticks} if frames < self.ticks else {}),
                     **({'orders': orders} if orders else {})}
            index = city_run.save_index(index, self.plan, frames, self.out)
            city_data.overview(self.out, index['id'])   # so it opens at once
        except (OSError, EOFError, ValueError, KeyError) as exc:
            self._set(state='error', message=f'The city could not be saved: {exc}')
            return None
        self._set(state='done', message=failed and f'{failed[0].upper()}{failed[1:]}. What was played until then is saved.')
        return index
