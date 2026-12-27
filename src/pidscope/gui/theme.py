"""Every visual constant of the GUI, in one place (as PStheme in the Octave app)."""
import os
import sys

FONT = 'Inter, Segoe UI, Noto Sans, sans-serif'
FONT_PT = 10
MONO = 'JetBrains Mono, DejaVu Sans Mono, monospace'

BG = '#121418'          # window
PANEL = '#1a1d23'       # side bar, cards
PANEL_HI = '#232730'    # hover, selected
BORDER = '#2c313b'
TEXT = '#e4e6eb'
TEXT_DIM = '#8b93a1'
ACCENT = '#4f8cff'      # lines and borders on the dark: hover, the active tab, the analysed window
ACCENT_FILL = '#2563eb'  # the same blue under white text (a button on, a selection): 5.2:1, the light one 3.2:1
OK = '#3ecf8e'
WARN = '#f5a524'
BAD = '#f0506e'

PLOT_BG = '#15181d'
GRID_ALPHA = 0.12
# the Support PIDscope button: Buy Me a Coffee's yellow and dark text, a button of our own (no logo of theirs)
SUPPORT_BG, SUPPORT_HOVER, SUPPORT_TEXT = '#ffdd00', '#ffe74d', '#0d0c22'
# a line's swatch in a legend, in characters the shipped Inter has: its box-drawing lines (the first legends') are
# missing and came out as boxes where the desktop has no other font
SWATCH = dict(solid='&#8213;&#8213;', dash='&#8211;&#8202;&#8211;', dot='&#183;&#8202;&#183;&#8202;&#183;')
# roll red, pitch green, yaw blue: the FPV convention, as Octave's PStheme has them (axisRoll/Pitch/Yaw); the blue a
# shade lighter than Octave's #4c73f2, whose titles read 4.05 against the cards (4.82 now, 4.5 wanted)
AXIS = ('#f25926', '#33d940', '#5f82f5')
SETPOINT_ALPHA = 0.55
THROTTLE = '#b0b7c3'
# motors 1-4 in every tab: hues told apart with any colour vision, the four lines lying on one another in the Motors
# tab (the two greens before could not be)
MOTORS = ('#ffa94d', '#4dabf7', '#f06595', '#8ce99a')
FLOWN = '#8b93a1'      # the tune as flown, in the autotune plots
PROPOSED = '#4f8cff'   # the proposal
# the Autotune columns: each preset, the gains typed by hand; a proposed gain under or over the flown one
PRESET_COLOURS = {'CALM': '#22d3ee', 'NORMAL': '#4f8cff', 'EXPERT': '#ff922b'}
CUSTOM = '#e599f7'
LOWER = '#ff8787'
HIGHER = '#69db7c'
GYRO = '#4f8cff'       # gyro filter chain, in the filter plots
DTERM = '#f5a524'      # D-term filter chain
HEAT_CMAP = 'inferno'  # every spectrogram
# the colour maps a spectrogram can take: the name shown, pyqtgraph's map (the Octave list's jet, hot and gray by
# their nearest built-in kin: no matplotlib in the packaged program)
HEAT_MAPS = (('inferno', 'inferno'), ('viridis', 'viridis'), ('magma', 'magma'), ('plasma', 'plasma'),
             ('cividis', 'cividis'), ('jet (turbo)', 'turbo'), ('hot (fire)', 'CET-L3'), ('grey', 'CET-L1'))
BAND = '#ffd43b'       # the <100 Hz band limits on a Freq x Throttle map (yellow, as Octave draws them)
CHANGED = '#ffd43b'    # a Filters field off the log's value (an applied advice, a value typed)
PERIOD = '#f0506e'     # the Period tool's two time marks
# the log viewer's per-axis signals besides gyro and setpoint (those take the axis' colour)
SIG_P = '#3ecf8e'
SIG_I = '#b197fc'
SIG_DPF = '#ffc078'
SIG_D = '#f5a524'
SIG_F = '#22d3ee'
SIG_SUM = '#e599f7'
SIG_ERR = '#ff8787'
SIG_TEST = '#ffffff'   # the Test signal (white dashed, as Octave draws it)
RAW = '#8b93a1'        # a signal before the Test signal's filters, against its axis colour after them
# one colour per loaded flight, kept for good (the side bar shows it), when several are compared; 10 as Octave's
# file lists allow
LOGS = ('#4f8cff', '#f5a524', '#3ecf8e', '#f0506e', '#b197fc', '#22d3ee', '#ffd43b', '#ff922b', '#a9e34b', '#e599f7')
# the lines over a heat map, per colour map: the estimate, the notches, motors 1-4, no outline under them. The
# estimate and the notches in light, vivid colours of a hue the map does not have (cyan and green on the warm maps,
# magenta on the cool ones and turbo): a darker blue or magenta, though farther from the map by the numbers, read
# weak on inferno, and a white or yellow line vanished on its yellow-white. The motors in the next farthest.
OVERLAYS = {
    'inferno': ('#00e5ff', '#22e622', '#3d8bff', '#c9b8ff', '#fab1f3', '#ff30f7'),
    'viridis': ('#ff30f7', '#ff9a1f', '#ff3b30', '#fab1f3', '#c9b8ff', '#ffffff'),
    'magma': ('#00e5ff', '#22e622', '#3d8bff', '#ff30f7', '#b06bff', '#fab1f3'),
    'plasma': ('#00e5ff', '#22e622', '#3d8bff', '#c9b8ff', '#fab1f3', '#ffffff'),
    'cividis': ('#ff30f7', '#00e5ff', '#ff3b30', '#b06bff', '#fab1f3', '#22e622'),
    'turbo': ('#ff30f7', '#ffffff', '#fab1f3', '#c9b8ff', '#ff4fa0', '#b06bff'),
    'CET-L3': ('#00e5ff', '#22e622', '#3d8bff', '#b06bff', '#ff30f7', '#fab1f3'),
    'CET-L1': ('#ff30f7', '#22e622', '#ff3b30', '#3d8bff', '#ffe100', '#00e5ff'),
}


def overlay(cmap):
    """The line colours over a heat map in a colour map (pyqtgraph's name): estimate, notches, motors 1-4."""
    c = OVERLAYS[cmap]
    return dict(est=c[0], notches=c[1], motors=c[2:])


def style(font_pt=FONT_PT):
    """The style sheet at a font size (the smoke test widens it to find text that would not fit on another
    desktop's fonts)."""
    return f"""
* {{ font-family: {FONT}; font-size: {font_pt}pt; color: {TEXT}; }}
*:disabled {{ color: {TEXT_DIM}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget#sidebar {{ background: {PANEL}; border-right: 1px solid {BORDER}; }}
QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {PANEL_HI}; color: {TEXT}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {TEXT_DIM}; padding: 8px 16px; border: none;
               border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QPushButton {{ background: {PANEL_HI}; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:checked {{ background: {ACCENT_FILL}; border-color: {ACCENT_FILL}; color: white; }}
QPushButton#flat {{ background: transparent; border: none; padding: 0px 2px; color: {TEXT_DIM}; }}
QPushButton#flat:hover {{ color: {TEXT}; }}
QPushButton#flat:disabled {{ color: {BORDER}; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QLabel#dim {{ color: {TEXT_DIM}; }}
QLabel#title {{ font-size: {font_pt + 2}pt; font-weight: 600; }}
QLabel#big {{ font-size: {font_pt + 8}pt; font-weight: 600; }}
QPlainTextEdit {{ background: {PLOT_BG}; border: 1px solid {BORDER}; border-radius: 6px;
                 font-family: {MONO}; }}
QDoubleSpinBox, QSpinBox, QComboBox {{ background: {PANEL_HI}; border: 1px solid {BORDER}; border-radius: 6px;
                                      padding: 3px 6px; color: {TEXT}; }}
QComboBox QAbstractItemView {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; outline: 0;
                              selection-background-color: {ACCENT_FILL}; selection-color: white; }}
QMenu {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 4px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {PANEL_HI}; }}
QMenu::item:disabled {{ color: {TEXT_DIM}; }}
QToolTip {{ background: {PANEL_HI}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
QTableWidget {{ background: {PANEL}; alternate-background-color: {PANEL_HI}; gridline-color: {BORDER}; border: none;
               selection-background-color: {PANEL_HI}; selection-color: {TEXT}; }}
QHeaderView::section {{ background: {PANEL_HI}; color: {TEXT_DIM}; border: none; border-bottom: 1px solid {BORDER};
                       padding: 4px 6px; }}
QTreeWidget#setup {{ background: {PANEL}; alternate-background-color: #1d2027; border: none; outline: 0; }}
QTreeWidget#setup::item {{ padding: 4px 6px; border: none; }}
QTreeWidget#setup::item:hover {{ background: {PANEL_HI}; }}
QTreeWidget#setup QHeaderView::section {{ background: {PANEL}; padding: 8px 6px; font-weight: 600; }}
QTreeWidget#groups {{ background: transparent; border: none; outline: 0; }}
QTreeWidget#groups::item {{ padding: 6px 4px; border: none; }}
QTreeWidget#groups::item:selected {{ background: {PANEL_HI}; color: {TEXT}; }}
QTreeWidget#groups::item:hover {{ background: {PANEL_HI}; }}
QLabel#factlabel {{ color: {TEXT_DIM}; font-size: {font_pt - 1}pt; font-weight: 600; letter-spacing: 0.5px; }}
QLabel#factvalue {{ font-size: {font_pt + 2}pt; font-weight: 600; }}
QPushButton#segl {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton#segr {{ border-top-left-radius: 0; border-bottom-left-radius: 0; border-left: none; }}
QPushButton#support {{ background: {SUPPORT_BG}; border-color: {SUPPORT_BG}; color: {SUPPORT_TEXT}; font-weight: 600; }}
QPushButton#support:hover {{ background: {SUPPORT_HOVER}; border-color: {SUPPORT_HOVER}; }}
QLineEdit {{ background: {PANEL_HI}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px 8px;
            color: {TEXT}; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: {PANEL}; border: none; margin: 0; }}
QScrollBar:vertical {{ width: 10px; }}
QScrollBar:horizontal {{ height: 10px; }}
QScrollBar::handle {{ background: {BORDER}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {TEXT_DIM}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none;
                                                                                        border: none; }}
"""


STYLE = style()


def palette():
    """The same colours for what the style sheet does not reach: a drop-down's list, menus (pyqtgraph's right-click
    menu is a window of its own), tooltips, dialogs. Without it they take the desktop's palette (light on most)
    under the style sheet's light text."""
    from PySide6.QtGui import QColor, QPalette

    p = QPalette()
    for role, colour in ((QPalette.Window, PANEL), (QPalette.WindowText, TEXT), (QPalette.Base, PANEL),
                         (QPalette.AlternateBase, PANEL_HI), (QPalette.Text, TEXT), (QPalette.Button, PANEL_HI),
                         (QPalette.ButtonText, TEXT), (QPalette.ToolTipBase, PANEL_HI), (QPalette.ToolTipText, TEXT),
                         (QPalette.Highlight, ACCENT_FILL), (QPalette.HighlightedText, '#ffffff'),
                         (QPalette.PlaceholderText, TEXT_DIM), (QPalette.Link, ACCENT), (QPalette.BrightText, BAD)):
        p.setColor(role, QColor(colour))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(TEXT_DIM))
    # a field left with its text selected (a spin box after its arrows) keeps a quiet mark, not the accent
    p.setColor(QPalette.Inactive, QPalette.Highlight, QColor(PANEL_HI))
    p.setColor(QPalette.Inactive, QPalette.HighlightedText, QColor(TEXT))
    return p


FONTS_DIR = os.path.join(os.path.dirname(__file__), 'fonts')
_fonts = []


def load_fonts():
    """Inter, shipped with the program (SIL Open Font License, fonts/LICENSE.txt): the same letters and widths on
    every desktop. The families loaded, once."""
    from PySide6.QtGui import QFontDatabase

    if not _fonts:
        for name in sorted(os.listdir(FONTS_DIR)):
            if name.endswith('.ttf'):
                _fonts.extend(QFontDatabase.applicationFontFamilies(
                    QFontDatabase.addApplicationFont(os.path.join(FONTS_DIR, name))))
    return sorted(set(_fonts))


def apply(app, font_pt=FONT_PT):
    """The look for the whole application, not one window: the shipped font, Qt's own Fusion style (the same on every
    desktop), the palette, the style sheet. On Windows the letters in their own shapes: fitted to the pixels, its
    default, they are thin and narrow."""
    load_fonts()
    app.setStyle('Fusion')
    app.setPalette(palette())
    app.setStyleSheet(style(font_pt))
    if sys.platform == 'win32':
        from PySide6.QtGui import QFont

        font = app.font()
        font.setHintingPreference(QFont.PreferNoHinting)
        app.setFont(font)


def words(label):
    """A label for words that are not the program's own: a log's header value or file name, what an error quotes of
    a log, the advisor's texts. They are shown as written. Left to itself, a label draws text that looks like markup
    as markup: a craft named "<img src=...>" was drawn as the picture it names, the file opened to do it."""
    from PySide6.QtCore import Qt

    label.setTextFormat(Qt.PlainText)
    return label


def tooltip(text):
    """Such words as a tooltip, which is drawn as markup too when its text looks like some: written out then."""
    import html

    from PySide6.QtGui import Qt

    text = str(text)
    return f'<p style="white-space: pre-wrap">{html.escape(text)}</p>' if Qt.mightBeRichText(text) else text
