"""Click, type and scroll in the user's own browser.

Windows can list the links, buttons and boxes on a page, which is how screen
readers work. That list is used here, on this laptop, to find what the user
named. The page is not sent anywhere.
"""

import difflib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from arvis.control import windows_input as win

try:
    from _ctypes import COMError
except ImportError:  # not on Windows
    class COMError(Exception):
        pass

BROWSERS = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
    "vivaldi.exe", "arc.exe", "zen.exe"
}

LIBRARY = "UIAutomationCore.dll"
AUTOMATION = "{ff48dba4-60ef-4201-aa87-54103eef594e}"

# Numbers from Microsoft's UI Automation documentation.
NAME, KIND, AREA, PASSWORD, ROLE, HEADING = 30005, 30003, 30001, 30019, 30101, 30173
INVOKE, SCROLL_ITEM, SELECT = 10000, 10017, 10010
SELECTED = 30079
DESCENDANTS = 4
BUTTON, CHECKBOX, COMBOBOX, EDIT, LINK, MENU_ITEM, RADIO, TAB, TEXT, DOCUMENT = (
    50000, 50002, 50003, 50004, 50005, 50011, 50013, 50019, 50020, 50030
)
CLICKABLE = (BUTTON, CHECKBOX, COMBOBOX, EDIT, LINK, MENU_ITEM, RADIO, TAB)
BOXES = (EDIT, COMBOBOX)

# Typing letters while one of these is selected would press shortcuts: buttons,
# links, lists, menus, tabs, trees and tables.
NOT_FOR_TEXT = {50000, 50002, 50005, 50006, 50007, 50008, 50009, 50010, 50011, 50012, 50013,
                50014, 50015, 50018, 50019, 50021, 50023, 50024, 50028, 50029, 50031, 50035,
                50036, 50037}

LOAD_SECONDS = 4        # after opening a page
REACT_SECONDS = 1.5     # after a click
NUMBERS_SECONDS = 60    # how long the number labels stay

# A click on one of these can cost money or can't be undone.
RISKY = re.compile(
    r"\b(?:buy|pay|payment|purchase|order|checkout|check out|book|bid|donate|"
    r"subscribe|unsubscribe|delete|remove|erase|discard|send|post|publish|submit|"
    r"tweet|share|transfer|withdraw|confirm|approve|accept|agree|authori[sz]e|"
    r"allow|sign out|log ?out|deactivate|cancel|install|download)\b", re.IGNORECASE
)


class NoBrowser(Exception):
    """No browser window is open."""


class NothingFound(Exception):
    """The page has nothing like that."""


class PasswordBox(Exception):
    """ARVIS never types passwords."""


@dataclass
class Item:
    name: str
    kind: int
    area: tuple
    element: Any
    heading: bool = False

    @property
    def middle(self):
        left, top, right, bottom = self.area
        return (left + right) / 2, (top + bottom) / 2


# Windows wants all of this done from one thread that nothing else uses.
_worker = ThreadPoolExecutor(1, thread_name_prefix="ARVIS-Browser")
_library = None
_automation = None

_ready_at = 0.0         # when the page should have finished loading
_waiting = None         # the item the user still has to say yes to
_closing = []           # the tabs the user still has to say yes to
_numbered = []
_numbered_until = 0.0

# Shows and hides the number labels. Set by the desktop app.
show_labels = None


def _in_worker(action):
    def run(*args, **kwargs):
        return _worker.submit(action, *args, **kwargs).result(timeout=30)
    return run


def page_changed(seconds=LOAD_SECONDS):
    """A page was opened, so give it a moment before looking for things."""
    global _ready_at
    _ready_at = time.monotonic() + seconds
    hide_numbers()


def _load():
    global _library, _automation
    if _automation is None:
        sys.coinit_flags = 0  # read by comtypes when it is first imported
        import comtypes.client
        _library = comtypes.client.GetModule(LIBRARY)
        _automation = comtypes.client.CreateObject(
            AUTOMATION, interface=_library.IUIAutomation
        )
    return _automation


def _window():
    time.sleep(max(0.0, min(LOAD_SECONDS, _ready_at - time.monotonic())))
    window = win.find_window(BROWSERS)
    if not window:
        raise NoBrowser
    win.bring_to_front(window, BROWSERS)
    return window


# ==================================================
# READING THE PAGE
# ==================================================

def _overlaps(a, b):
    """Whether the middle of one area is inside the other."""
    def inside(one, other):
        x, y = (one[0] + one[2]) / 2, (one[1] + one[3]) / 2
        return other[0] <= x <= other[2] and other[1] <= y <= other[3]
    return inside(a, b) or inside(b, a)


def _page(automation, root):
    return root.FindFirst(
        DESCENDANTS, automation.CreatePropertyCondition(KIND, DOCUMENT)
    )


def _wanted(automation):
    wanted = automation.CreatePropertyCondition(KIND, TEXT)
    for kind in CLICKABLE:
        wanted = automation.CreateOrCondition(
            wanted, automation.CreatePropertyCondition(KIND, kind)
        )
    return wanted


def _extra(item, number):
    try:
        return item.GetCachedPropertyValue(number)
    except COMError:  # not every browser fills this in
        return None


def _fetch(automation, page, wanted=None):
    """Get everything in one request, which is many times faster."""
    request = automation.CreateCacheRequest()
    for number in (NAME, KIND, AREA, ROLE, HEADING):
        request.AddProperty(number)
    found = page.FindAllBuildCache(
        DESCENDANTS, wanted or _wanted(automation), request)
    elements = [found.GetElement(i) for i in range(found.Length)]
    return [
        (item, item.CachedName, item.CachedControlType, item.CachedBoundingRectangle,
         _extra(item, ROLE), _extra(item, HEADING))
        for item in elements
    ]


def _read(window):
    """Return the page's visible area and everything on it that can be clicked."""

    automation = _load()
    root = automation.ElementFromHandle(window)
    page = _page(automation, root)
    if not page:
        return win.area(window), []

    items, headings = [], []
    for element, name, kind, spot, role, level in _fetch(automation, page):
        spot = (spot.left, spot.top, spot.right, spot.bottom)
        if spot[2] - spot[0] < 3 or spot[3] - spot[1] < 3:
            continue
        if role == "heading" or (level or 0) > 80050:
            headings.append(spot)
        name = " ".join((name or "").split())
        if kind in CLICKABLE and (name or kind in BOXES):
            items.append(Item(name, kind, spot, element))

    for item in items:
        item.heading = item.kind == LINK and any(
            _overlaps(item.area, spot) for spot in headings
        )

    shape = page.CurrentBoundingRectangle
    outer = win.area(window)
    view = (max(shape.left, outer[0]), max(shape.top, outer[1]),
            min(shape.right, outer[2]), min(shape.bottom, outer[3]))
    return view, items


def _look(window):
    """Read the page. Browsers only start listing it when first asked."""
    result = win.wait(lambda: (lambda found: found if found[1] else None)(_read(window)), 4)
    return result or (win.area(window), [])


def _visible(view, items):
    return [item for item in items
            if view[0] <= item.middle[0] <= view[2] and view[1] <= item.middle[1] <= view[3]]


def _plain(text):
    return " ".join(re.findall(r"\w+", text.lower()))


def best_match(items, words):
    """Return the item whose text is closest to what the user said, or None."""

    words = _plain(re.sub(r"\s+(?:button|link|tab|box|icon|option|menu)$", "", words.strip(),
                          flags=re.IGNORECASE)) or _plain(words)
    if not words:
        return None

    def score(item):
        name = _plain(item.name)
        if not name:
            return 0
        if name == words:
            return 4
        if name.startswith(words + " "):
            return 3
        if f" {words} " in f" {name} ":
            return 2
        if set(words.split()) <= set(name.split()):
            return 1.5
        close = difflib.SequenceMatcher(None, name, words).ratio()
        return close if close >= 0.75 else 0

    best = max(items, key=score, default=None)  # the first one wins a tie
    return best if best and score(best) else None


def _results(view, items):
    """The links a person would count: from the top of the view, going down."""
    links = [item for item in items if item.kind == LINK and item.area[3] > view[1]]
    main = [item for item in links if item.heading]
    return main if len(main) >= 2 else links


# ==================================================
# ACTIONS
# ==================================================

def _ability(item, number, interface):
    """Something Windows can do with an item directly, or None."""
    try:
        found = item.element.GetCurrentPattern(number)
        return found.QueryInterface(getattr(_library, interface)) if found else None
    except COMError:
        return None


def _click(item):
    window = _window()
    invoke = None
    if item.kind not in BOXES:
        invoke = _ability(item, INVOKE, "IUIAutomationInvokePattern")
    if invoke:
        invoke.Invoke()
    else:
        view = win.area(window)
        if not _visible(view, [item]):
            mover = _ability(item, SCROLL_ITEM, "IUIAutomationScrollItemPattern")
            if not mover:
                raise NothingFound
            mover.ScrollIntoView()
            time.sleep(0.5)
        spot = item.element.CurrentBoundingRectangle
        item.area = (spot.left, spot.top, spot.right, spot.bottom)
        if not _visible(view, [item]):
            raise NothingFound
        win.click(BROWSERS, *item.middle)
    page_changed(REACT_SECONDS)


@_in_worker
def click(target="", position=0, badge=False):
    """Click something. Returns (its text, whether it was clicked).

    It is not clicked if it could cost something. Call click_waiting() once the
    user agrees.
    """

    global _waiting

    if badge:
        if time.monotonic() > _numbered_until or not 1 <= position <= len(_numbered):
            raise NothingFound
        item = _numbered[position - 1]
    else:
        view, items = _look(_window())
        if position:
            choices = _results(view, items)
            if position > len(choices) or not choices:
                raise NothingFound
            item = choices[position - 1 if position > 0 else -1]
        else:
            item = best_match(_visible(view, items), target) or best_match(items, target)
            if item is None:
                raise NothingFound

    if item.kind != LINK and RISKY.search(item.name) or (
        # Links are mostly titles, where these words are harmless.
        item.kind == LINK and len(item.name.split()) <= 3 and RISKY.search(item.name)
    ):
        _waiting = item
        return item.name, False

    _click(item)
    return item.name, True


@_in_worker
def click_waiting():
    global _waiting
    item, _waiting = _waiting, None
    # The page may have changed since the question was asked.
    if item is None or " ".join((item.element.CurrentName or "").split()) != item.name:
        raise NothingFound
    _click(item)
    return item.name


# ==================================================
# TABS
# ==================================================

def _tabs(window):
    """The browser's own tabs, in order. Pages can have tabs too, so skip those."""
    automation = _load()
    root = automation.ElementFromHandle(window)
    page = _page(automation, root)
    wanted = automation.CreatePropertyCondition(KIND, TAB)

    def read(part):
        return [
            Item(" ".join((name or "").split()), kind,
                 (spot.left, spot.top, spot.right, spot.bottom), element)
            for element, name, kind, spot, _, _ in _fetch(automation, part, wanted)
            if kind == TAB
        ]

    inside = {(item.name, item.area) for item in read(page)} if page else set()
    return [item for item in read(root) if (item.name, item.area) not in inside]


def _is_selected(tab):
    try:
        return bool(tab.element.GetCurrentPropertyValue(SELECTED))
    except COMError:
        return False


def _select(tab):
    """Go to a tab, and make sure it worked."""

    def pick():
        found = _ability(tab, SELECT, "IUIAutomationSelectionItemPattern")
        if found:
            found.Select()

    def press():
        found = _ability(tab, INVOKE, "IUIAutomationInvokePattern")
        if found:
            found.Invoke()

    def use_mouse():
        # Tabs move when another one closes, so look again.
        spot = tab.element.CurrentBoundingRectangle
        tab.area = (spot.left, spot.top, spot.right, spot.bottom)
        if spot.right > spot.left and _visible(win.area(window), [tab]):
            win.click(BROWSERS, *tab.middle)

    window = win.find_window(BROWSERS)
    for way in (lambda: None, pick, press, use_mouse):
        try:
            way()
        except COMError:
            continue
        if win.wait(lambda: _is_selected(tab), 0 if _is_selected(tab) else 0.6):
            return
    raise NothingFound


def _find_tab(tabs, name, number):
    if number:
        if not tabs or number > len(tabs):
            raise NothingFound
        return tabs[number - 1 if number > 0 else -1]
    # If the tab in use fits, that is the one they mean.
    tab = best_match([tab for tab in tabs if _is_selected(tab)], name)
    tab = tab or best_match(tabs, name)
    if tab is None:
        raise NothingFound
    return tab


@_in_worker
def go_to_tab(name="", number=0):
    tabs = _tabs(_window())
    if not name:
        _select(_find_tab(tabs, name, number))
    else:
        # Already on one? Then they want the next one that fits.
        others = [tab for tab in tabs if not _is_selected(tab)]
        tab = best_match(others, name) or best_match(tabs, name)
        if tab is None:
            raise NothingFound
        _select(tab)
    page_changed(REACT_SECONDS)


def _close(tabs, back_to=None):
    for tab in tabs:
        _select(tab)
        win.press(BROWSERS, *SHORTCUTS["close tab"])
        time.sleep(0.3)
    if back_to is not None and back_to not in tabs:
        try:
            _select(back_to)
        except NothingFound:
            pass  # the tabs are closed, which is what matters
    page_changed(REACT_SECONDS)


@_in_worker
def close_tab(name="", number=0):
    """Close one tab, then return to the one that was in use."""
    tabs = _tabs(_window())
    current = next((tab for tab in tabs if _is_selected(tab)), None)
    _close([_find_tab(tabs, name, number)], current)


@_in_worker
def choose_tabs(which):
    """Pick several tabs to close: "all", "others", or words in their name.

    Returns how many. close_chosen() closes them once the user agrees.
    """
    global _closing
    tabs = _tabs(_window())
    if which == "others":
        # Without knowing which one is in use, that would close too much.
        if not any(_is_selected(tab) for tab in tabs):
            raise NothingFound
        _closing = [tab for tab in tabs if not _is_selected(tab)]
    elif which == "all":
        _closing = tabs
    else:
        words = _plain(which)
        _closing = [tab for tab in tabs if words and f" {words} " in f" {_plain(tab.name)} "]
    if not _closing:
        raise NothingFound
    return len(_closing)


@_in_worker
def close_chosen():
    global _closing
    chosen, _closing = _closing, []
    if not chosen:
        raise NothingFound
    tabs = _tabs(_window())
    current = next((tab for tab in tabs if _is_selected(tab)), None)
    if current and any(tab.name == current.name and tab.area == current.area for tab in chosen):
        current = None
    _close(chosen, current)
    return len(chosen)


def _check_box():
    """Make sure typing goes into a normal text box on the page."""
    focused = _load().GetFocusedElement()
    if not focused or focused.CurrentControlType not in BOXES:
        raise NothingFound
    if focused.CurrentIsPassword:
        raise PasswordBox


@_in_worker
def typing_place(program):
    """What is selected in the app in front: "box", "password", "no" or "unknown"."""
    try:
        focused = _load().GetFocusedElement()
        kind = focused.CurrentControlType if focused else None
        password = bool(focused.CurrentIsPassword) if focused else False
    except Exception as error:  # Windows can't tell, which happens in many ways
        print(f"\n[TYPING] {error!r}")
        kind, password = None, False

    if password:
        return "password"
    if kind in BOXES:
        return "box"
    # On a web page, or in a folder, every letter can be a shortcut.
    if program in BROWSERS or program == "explorer.exe":
        return "no"
    # A cell in Excel is part of a table, but made for typing.
    if kind in NOT_FOR_TEXT and program != "excel.exe":
        return "no"
    return "unknown"


@_in_worker
def type_text(text):
    _window()
    _check_box()
    win.type_text(BROWSERS, win.clean_text(text))


@_in_worker
def search(text):
    """Use the search box of the page that is open."""
    view, items = _look(_window())
    boxes = [item for item in items if item.kind in BOXES]
    box = next((item for item in boxes if re.search("search|find", item.name, re.I)), None)
    if box is None:
        raise NothingFound
    try:
        box.element.SetFocus()
        time.sleep(0.2)
        _check_box()
    except (COMError, NothingFound):
        _click(box)  # some sites only react to the mouse
        time.sleep(0.3)
        _check_box()
    win.press(BROWSERS, win.CTRL, ord("A"))
    win.type_text(BROWSERS, win.clean_text(text, 200))
    time.sleep(0.3)
    win.press(BROWSERS, win.ENTER)
    page_changed()


SHORTCUTS = {
    "back": (win.ALT, win.LEFT),
    "forward": (win.ALT, win.RIGHT),
    "refresh": (0x74,),
    "new tab": (win.CTRL, ord("T")),
    "close tab": (win.CTRL, ord("W")),
    "reopen tab": (win.CTRL, win.SHIFT, ord("T")),
    "next tab": (win.CTRL, win.TAB),
    "previous tab": (win.CTRL, win.SHIFT, win.TAB),
    "zoom in": (win.CTRL, 0xBB),
    "zoom out": (win.CTRL, 0xBD),
    "full screen": (0x7A,),
    "escape": (win.ESCAPE,),
    "enter": (win.ENTER,),
}


@_in_worker
def shortcut(name):
    _window()
    win.press(BROWSERS, *SHORTCUTS[name])
    page_changed(REACT_SECONDS)


@_in_worker
def scroll(direction, steps):
    window = _window()
    if direction in ("top", "bottom"):
        win.press(BROWSERS, win.CTRL, win.HOME if direction == "top" else win.END)
    else:
        left, top, right, bottom = win.area(window)
        win.scroll(BROWSERS, (left + right) / 2, (top + bottom) / 2,
                   steps if direction == "up" else -steps)
    hide_numbers()


@_in_worker
def show_numbers():
    """Number everything on screen that can be clicked. Returns how many."""
    global _numbered, _numbered_until
    view, items = _look(_window())
    items = _visible(view, items)[:99]
    if not items or show_labels is None:
        raise NothingFound
    _numbered = items
    _numbered_until = time.monotonic() + NUMBERS_SECONDS
    show_labels([item.area for item in items])
    return len(items)


def numbers_are_showing():
    return bool(_numbered) and time.monotonic() < _numbered_until


def hide_numbers():
    global _numbered
    if _numbered:
        _numbered = []
        if show_labels:
            show_labels([])
