"""The Setup tab (the Octave app's Setup Info): the header of the highlighted flight and of every flight ticked in the
side bar, side by side. Above it the facts looked for first (firmware, board, craft, loop rates, RPM filter, debug);
on the left the header's groups, each with its count and how many lines differ; the lines grouped, the differing ones
marked; a switch to show only those, and a search over the names."""
import re

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..io import header
from . import theme
from .flight_tabs import dot_icon

# the header's lines by name, the first group that matches; the rest go to Other
GROUPS = (
    ('Firmware', r'Firmware|Product|Data version|DeviceUID|Board|Craft|Log start'),
    ('Logging', r'I interval|P interval|P ratio|fields_disabled_mask|blackbox|debug_mode$|gyro_debug_axis'),
    ('Chirp', r'chirp_'),
    ('Filters', r'gyro_lpf|gyro_lowpass|gyro_hardware_lpf|gyro_notch|dterm_lpf|dterm_lowpass|dterm_notch|dyn_notch|'
                r'dyn_lpf|rpm_filter|yaw_lowpass|acc_lpf|simplified_(dterm|gyro)_filter'),
    ('Feedforward', r'ff_|feedforward|angle_feedforward'),
    ('PID', r'.*PID$|d_max|d_min|iterm|anti_gravity|pid_at_min|abs_control|use_integrated_yaw|pidsum|simplified_|'
            r'acc_limit|tpa_'),
    ('Rates & RC', r'rc_|rates|rate_limits|deadband|yaw_deadband|thr_mid|thr_expo|serialrx'),
    ('Modes', r'angle_|horizon_|level_|ap_|altitude|gps_|pos_'),
    ('Motors & throttle', r'motor|dshot|dyn_idle|maxthrottle|minthrottle|throttle|thr_hover|airmode|vbat_sag|'
                          r'use_unsynced_pwm|ez_landing|landing_disarm|digitalIdle'),
    ('Hardware', r'gyro_|acc_|baro|mag_|vbat|current|looptime|pid_process_denom|mixer|features'),
)
OTHER = 'Other'


def group_of(key):
    return next((g for g, rx in GROUPS if re.match(rx, key)), OTHER)


def _search_icon():
    """A magnifier for the search field, in the dim text colour."""
    pix = QPixmap(16, 16)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(theme.TEXT_DIM), 1.6))
    p.drawEllipse(QPointF(6.5, 6.5), 4.5, 4.5)
    p.drawLine(QPointF(10, 10), QPointF(14, 14))
    p.end()
    return QIcon(pix)


def _blank(size=7):
    """No mark, as wide as the difference dot, so marked and unmarked names line up."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    return QIcon(pix)


def _value(si, key):
    return next((v.strip() for k, v in si if k.strip() == key), None)


def facts(L):
    """The few lines read first, as (label, value, detail): from the header, '—' where a log has none."""
    si = L.setup_info
    fw = _value(si, 'Firmware revision') or ''
    parts = fw.split()
    out = [('Firmware', ' '.join(parts[:2]) or '—', ' · '.join(p.strip('()') for p in parts[2:]))]
    out.append(('Board', _value(si, 'Board information') or '—', ''))
    out.append(('Craft', _value(si, 'Craft name') or '—', ''))
    try:  # looptime is the gyro's period in µs, the PID loop a divider of it
        gyro = 1000.0 / float(_value(si, 'looptime'))
        pid = gyro / float(_value(si, 'pid_process_denom') or 1)
        out.append(('Loop', f'{pid:g} kHz PID', f'gyro {gyro:g} kHz'))
    except (TypeError, ValueError, ZeroDivisionError):
        out.append(('Loop', '—', ''))
    h = _value(si, 'rpm_filter_harmonics')
    if h is None:
        out.append(('RPM filter', '—', ''))
    elif h == '0':
        out.append(('RPM filter', 'off', ''))
    else:
        out.append(('RPM filter', f'{h} harmonics', f'min {_value(si, "rpm_filter_min_hz") or "?"} Hz'))
    dbg = header.mode_name(getattr(L, 'debug_idx', None), L.debug_mode)
    out.append(('Debug', dbg or (_value(si, 'debug_mode') or '—'), ''))
    return out


class Fact(QFrame):
    """One fact as a small card: its name dim above, the value, a detail under it."""

    def __init__(self, label):
        super().__init__(objectName='card')
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(1)
        self.label = QLabel(label.upper(), objectName='factlabel')
        self.value = theme.words(QLabel('—', objectName='factvalue'))
        self.detail = theme.words(QLabel('', objectName='dim'))
        for w in (self.value, self.detail):
            w.setWordWrap(True)
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.label)
        v.addWidget(self.value)
        v.addWidget(self.detail)
        v.addStretch(1)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def show_fact(self, value, detail, differs):
        self.value.setText(value)
        self.detail.setText(detail + ('  ·  differs between the logs' if differs else ''))
        self.detail.setVisible(bool(detail or differs))
        self.setToolTip(theme.tooltip(f'{value}  {detail}'.strip()))


class SetupTab(QWidget):
    COMPARES = True

    def __init__(self, pool=None):
        super().__init__()
        self.flight, self.compare, self.trim = None, None, None
        self.rows, self.items, self.sections = [], {}, {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.facts = {}
        for label in ('Firmware', 'Board', 'Craft', 'Loop', 'RPM filter', 'Debug'):
            self.facts[label] = Fact(label)
            top.addWidget(self.facts[label], 1)
        lay.addLayout(top)

        bar = QHBoxLayout()
        self.search = QLineEdit(placeholderText='Filter parameters')
        self.search.addAction(_search_icon(), QLineEdit.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(360)
        self.show_all = QPushButton('All', objectName='segl', checkable=True)
        self.diff_only = QPushButton('Differences', objectName='segr', checkable=True)
        self.show_all.setChecked(True)
        seg = QButtonGroup(self)
        seg.setExclusive(True)
        for b in (self.show_all, self.diff_only):
            seg.addButton(b)
        segw = QHBoxLayout()
        segw.setSpacing(0)
        segw.addWidget(self.show_all)
        segw.addWidget(self.diff_only)
        self.count = QLabel('', objectName='dim')
        bar.addWidget(self.search, 1)
        bar.addSpacing(12)
        bar.addLayout(segw)
        bar.addStretch(1)
        bar.addWidget(self.count)
        lay.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(10)
        nav = QFrame(objectName='card')
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(6, 8, 6, 8)
        self.groups = QTreeWidget(objectName='groups')  # a name and its count, the count to the right
        self.groups.setColumnCount(2)
        self.groups.setHeaderHidden(True)
        self.groups.setRootIsDecorated(False)
        self.groups.setIndentation(0)
        self.groups.setFixedWidth(200)
        self.groups.header().setStretchLastSection(False)
        self.groups.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.groups.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        nl.addWidget(self.groups)
        body.addWidget(nav)
        panel = QFrame(objectName='card')
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(2, 2, 2, 2)
        self.tree = QTreeWidget(objectName='setup')
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QTreeWidget.NoSelection)
        self.tree.setFocusPolicy(Qt.NoFocus)
        self.tree.header().setStretchLastSection(True)
        self.tree.header().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        pl.addWidget(self.tree)
        body.addWidget(panel, 1)
        lay.addLayout(body, 1)

        self.mono = QFont()
        self.mono.setFamilies([f.strip() for f in theme.MONO.split(',')])
        self.diff_only.toggled.connect(self._filter)
        self.search.textChanged.connect(self._filter)
        self.groups.currentItemChanged.connect(self._filter)

    # the tab follows the side bar like the others; nothing to compute in the background
    def set_flight(self, L, trim):
        self.flight, self.trim = L, trim
        self._fill()

    def set_trim(self, t0, t1):
        self.trim = (t0, t1)  # the header is the whole log's

    def _run(self, wait=False):
        self._fill()

    def set_compare(self, flights, run=True):
        self.compare = list(flights)
        if run:
            self._fill()

    def forget(self, gone):
        """Flights taken off the list: not kept here (the window gives the tab the ones left when it is shown)."""
        self.compare = [c for c in self.compare or [] if not any(c[2] is L for L in gone)]
        if any(self.flight is L for L in gone):
            self.flight = None

    def _logs(self):
        """(colour or None, name, flight) of the logs shown, the highlighted one first."""
        cs = self.compare
        if cs and (self.flight is None or cs[0][2] is self.flight):
            return [(c[0], c[1], c[2]) for c in cs]
        return [] if self.flight is None else [(None, self.flight.name, self.flight)]

    def _fill(self):
        logs = self._logs()
        self.rows = header.compare_setups([L.setup_info for _, _, L in logs])
        multi = len(logs) > 1
        self._fill_facts(logs)
        t = self.tree
        t.clear()
        self.items, self.sections = {}, {}
        t.setColumnCount(1 + len(logs))
        head = QTreeWidgetItem(['Parameter'] + [name for _, name, _ in logs])
        for c, (colour, _, _) in enumerate(logs, 1):
            if colour and multi:
                head.setIcon(c, dot_icon(colour, 9))
        t.setHeaderItem(head)
        by_group = {}
        for key, vals, differs in self.rows:
            by_group.setdefault(group_of(key), []).append((key, vals, differs and multi))
        order = [g for g, _ in GROUPS] + [OTHER]
        warn, dim = QBrush(QColor(theme.WARN)), QBrush(QColor(theme.TEXT_DIM))
        mark, none = dot_icon(theme.WARN, 7), _blank()
        for g in order:
            if g not in by_group:
                continue
            sec = QTreeWidgetItem([g.upper()])
            sec.setFlags(Qt.ItemIsEnabled)
            sec.setForeground(0, dim)
            f = sec.font(0)
            f.setBold(True)
            f.setLetterSpacing(QFont.PercentageSpacing, 108)
            sec.setFont(0, f)
            t.addTopLevelItem(sec)
            sec.setFirstColumnSpanned(True)
            self.sections[g] = sec
            for key, vals, differs in by_group[g]:
                it = QTreeWidgetItem([key] + ['—' if v is None else v for v in vals])
                it.setIcon(0, mark if differs else none)
                for c, v in enumerate(vals, 1):
                    it.setFont(c, self.mono)
                    if v is None:
                        it.setForeground(c, dim)
                        it.setToolTip(c, 'not in this log')
                    elif differs:
                        it.setForeground(c, warn)
                if differs:
                    it.setToolTip(0, 'differs between the logs')
                sec.addChild(it)
                self.items[key] = (it, g, differs)
        t.expandAll()
        t.resizeColumnToContents(0)
        t.setColumnWidth(0, t.columnWidth(0) + 24)
        for c in range(1, len(logs)):
            t.setColumnWidth(c, max(220, (t.viewport().width() - t.columnWidth(0)) // len(logs)))
        n_diff = sum(d for _, _, d in self.items.values())
        self.diff_only.setText(f'Differences  {n_diff}' if multi else 'Differences')
        self.diff_only.setEnabled(multi)
        self.diff_only.setToolTip('' if multi else 'tick another flight in the side bar to compare')
        if not multi:
            self.show_all.setChecked(True)
        self._fill_groups(order, by_group)
        self._filter()

    def _fill_facts(self, logs):
        if not logs:
            for f in self.facts.values():
                f.show_fact('—', '', False)
            return
        each = [facts(L) for _, _, L in logs]
        for k, (label, value, detail) in enumerate(each[0]):
            differs = any(e[k][1] != value for e in each[1:])
            self.facts[label].show_fact(value, detail, differs)

    def _fill_groups(self, order, by_group):
        cur = self.groups.currentItem()
        keep = cur.data(0, Qt.UserRole) if cur else None
        self.groups.blockSignals(True)
        self.groups.clear()
        entries = [(None, 'All parameters', len(self.items), sum(d for _, _, d in self.items.values()))]
        entries += [(g, g, len(by_group[g]), sum(d for _, _, d in by_group[g])) for g in order if g in by_group]
        dim = QBrush(QColor(theme.TEXT_DIM))
        for g, name, n, nd in entries:
            it = QTreeWidgetItem([name, str(n)])
            it.setIcon(0, dot_icon(theme.WARN, 7) if nd else _blank())
            it.setData(0, Qt.UserRole, g)
            it.setForeground(1, dim)
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            it.setToolTip(0, f'{n} lines' + (f', {nd} differ' if nd else ''))
            self.groups.addTopLevelItem(it)
        rows = [self.groups.topLevelItem(i).data(0, Qt.UserRole) for i in range(self.groups.topLevelItemCount())]
        self.groups.setCurrentItem(self.groups.topLevelItem(rows.index(keep) if keep in rows else 0))
        self.groups.blockSignals(False)

    def pick_group(self, g):
        """Show one group's lines (None: all of them), as a click on the left does."""
        for i in range(self.groups.topLevelItemCount()):
            if self.groups.topLevelItem(i).data(0, Qt.UserRole) == g:
                self.groups.setCurrentItem(self.groups.topLevelItem(i))

    def _filter(self, *_):
        q = self.search.text().strip().lower()
        only = self.diff_only.isChecked()
        cur = self.groups.currentItem()
        pick = cur.data(0, Qt.UserRole) if cur else None
        shown = 0
        for key, (it, g, differs) in self.items.items():
            hide = bool((only and not differs) or (q and q not in key.lower()) or (pick and g != pick))
            it.setHidden(hide)
            shown += not hide
        for g, sec in self.sections.items():
            sec.setHidden(all(sec.child(i).isHidden() for i in range(sec.childCount())))
        n_diff = sum(d for _, _, d in self.items.values())
        self.count.setText(f'{shown} of {len(self.items)} parameters' + (f'  ·  {n_diff} differ' if n_diff else ''))

    def visible_rows(self):
        return sum(not it.isHidden() for it, _, _ in self.items.values())

    def row_of(self, key):
        return self.items[key][0]
