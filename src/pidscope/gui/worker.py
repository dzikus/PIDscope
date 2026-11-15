"""Background jobs for the tabs: compute off the GUI thread, hand the result back with a token so a stale result
(an older flight or trim) is dropped."""
import numpy as np
from PySide6.QtCore import QObject, QRunnable, Signal

from . import theme


class NothingInRange(ValueError):
    """The analysed range holds no sample of the flight: the tabs say so instead of computing on nothing."""


def empty_range(L, trim):
    """Why there is nothing to analyse, or None. A section under 3 s has none in its default range (2 s off the start,
    1 s off the end: 2.0 to -0.9 s for 0.13 s), and the tabs drew empty axes without a word."""
    if L is None or trim is None or np.any((L.tta > trim[0] * 1e6) & (L.tta < trim[1] * 1e6)):
        return None
    dur = (L.tta[-1] - L.tta[0]) / 1e6 if len(L.tta) else 0.0
    return NothingInRange(f'nothing to analyse: no sample between {trim[0]:.1f} and {trim[1]:.1f} s of this '
                          f'{dur:.1f} s flight (the range is set in the Log tab)')


# a flight compared with others whose range holds no sample, where a label has no room for empty_range's sentence
NO_SAMPLE = 'no sample in range'


class _Signals(QObject):
    done = Signal(object, object)


class Job(QRunnable):
    """A job holds a reference to itself until it has run: a QRunnable whose Python side is collected while its
    thread runs loses its signals ("Signal source has been deleted") and the tab never fills. The pool it ran in
    keeps it for good besides (PySide's reference to a runnable it does not delete), so once run it lets go of what
    it computed from; a slot given to its signal should be a tab's own method, not a lambda holding the tab."""
    _alive = set()
    # the last computations that raised, for the smoke test (which empties the list as it goes): a tab that drops the
    # error draws nothing and no text says so
    failed = []
    FAILED_KEPT = 20

    def __init__(self, fn, token=0):
        super().__init__()
        self.setAutoDelete(False)
        self.fn, self.token, self.signals = fn, token, _Signals()
        Job._alive.add(self)

    def run(self):
        try:
            try:
                res = self.fn()
            except Exception as e:  # noqa: BLE001 - the tab shows it
                # without its traceback: the frames hold the flight computed on for as long as the error is kept
                res = e.with_traceback(None)
                Job.failed.append(res)
                del Job.failed[:-Job.FAILED_KEPT]
            self.signals.done.emit(self.token, res)
        finally:
            Job._alive.discard(self)
            self.fn = None  # the flight it closed over goes with it


def drop(pool, job):
    """A job still waiting in the pool's queue taken off it (a newer one made it needless: its answer would be
    dropped, after the newer one waited behind it); False for one that runs or has run."""
    if job is None or pool is None or not pool.tryTake(job):
        return False
    Job._alive.discard(job)  # it never runs: kept alive, it kept its flight for good
    job.fn = None
    return True


class AnalysisTab:
    """Mixin: set_flight / set_trim run self.compute(flight, trim) in the pool and call self.show_result(result)."""
    USES_TRIM = True  # a tab that reads the whole flight whatever the range says (Freq x Throttle) sets False

    def init_analysis(self, pool):
        self.pool, self.flight, self.trim, self.token = pool, None, None, 0
        self._job = None  # the one last handed to the pool
        self._owed = False  # a comparison given without a run (set_compare(run=False)): the next set_trim draws it
        self._new_flight = False  # the next result is another flight's: drawn in its own view (_done)
        self._edit_boxes, self._edit_vals = (), ()  # rerun_on_edit

    def set_flight(self, L, trim):
        self._new_flight = self._new_flight or L is not self.flight
        self.flight, self.trim = L, trim
        self._run()

    def set_trim(self, t0, t1):
        same = self.trim is not None and tuple(self.trim) == (t0, t1)
        self.trim = (t0, t1)
        # nothing new in the same range given again, nor in any range for a tab that reads the whole flight
        if self.flight is not None and (self._owed or (self.USES_TRIM and not same)):
            self._run()

    def job_args(self):
        """The settings a computation needs, read on the GUI thread when the job is made (not by the job)."""
        return {}

    def rerun_on_edit(self, *boxes):
        """Computes again when one of these number boxes is left with a value the last run did not have. Qt says
        "editing finished" at every focus out, changed or not, and before any flight is in."""
        self._edit_boxes += boxes
        for b in boxes:
            b.editingFinished.connect(self._edited)

    def _edited(self):
        if self.flight is not None and tuple(b.value() for b in self._edit_boxes) != self._edit_vals:
            self._run()

    def _run(self, wait=False):
        self.token += 1
        self._owed = False
        self._edit_vals = tuple(b.value() for b in self._edit_boxes)
        drop(self.pool, self._job)
        self._job = None
        L, trim, args = self.flight, self.trim, self.job_args()
        nothing = empty_range(L, trim) if self.USES_TRIM else None
        if nothing is not None and self.COMPARES and any(
                empty_range(F, tr) is None for _, _, F, tr in self.compare_flights()[1:]):
            nothing = None  # a ticked flight has data to draw
        if nothing is not None:
            self._done(self.token, nothing)
            return
        job = Job(lambda: self.compute(L, trim, **args), self.token)
        job.signals.done.connect(self._done)
        if wait:
            job.run()
        else:
            self._job = job
            self.pool.start(job)

    def _done(self, token, res):
        if token != self.token:
            return
        if self._new_flight:
            # zoomed in on the last flight, this one came out in that view: a corner of it, or nothing
            from .flight_tabs import reset_views  # here: flight_tabs imports this module
            self._new_flight = False
            reset_views(self)
        self.show_result(res)

    def forget(self, gone):
        """Flights taken off the list: nothing of them is kept. A tab not shown since held its flight, the flights
        compared with it and what it had computed from them for as long as the program ran (a 4 min flight's columns
        are 240 MB). The window gives the tab the flights left when it is next shown."""
        compared = getattr(self, 'compare', None) or []
        kept = [c for c in compared if not any(c[2] is L for L in gone)]
        mine = self.flight is not None and any(self.flight is L for L in gone)
        if mine:
            self.token += 1  # an answer on its way is that flight's
            drop(self.pool, self._job)
            self._job, self.flight = None, None
        if mine or len(kept) != len(compared):
            self.compare = kept
            self.forgotten()

    def forgotten(self):
        """What the tab keeps of its last results goes with a flight they were computed from."""
        if getattr(self, 'res', None) is not None:
            self.res = None

    # --- comparing flights (the side bar's ticks) -----------------------------------------------------------------
    COMPARES = False  # a tab that draws the ticked flights says so; the others ignore the ticks

    def set_compare(self, flights, run=True):
        """flights: the side bar's [(colour, label, Flight, trim)], the highlighted one first."""
        self.compare = list(flights)
        if not self.COMPARES or self.flight is None:
            return
        if run:
            self._run()
        else:
            self._owed = True

    def compare_flights(self):
        """[(colour, label, Flight, trim)] to draw: the highlighted flight (with the Log tab's window) and the ticked
        ones; the flight alone when the tab was given no comparison."""
        cs = getattr(self, 'compare', None)
        if not cs or cs[0][2] is not self.flight:
            return [(theme.LOGS[0], self.flight.name, self.flight, self.trim)]
        return [(cs[0][0], cs[0][1], self.flight, self.trim)] + [tuple(c) for c in cs[1:]]
