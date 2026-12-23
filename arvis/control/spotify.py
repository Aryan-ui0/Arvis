"""Play a song in the Spotify app.

Spotify's official way needs a Premium account. This uses the app's own quick
search instead (Ctrl+K, type, Shift+Enter), as you would by hand. Keys are only
pressed while Spotify is the window in front, so nothing is typed elsewhere.
"""

import time

from arvis.control import windows_input as win

PROGRAMS = {"spotify.exe"}

OPEN_SECONDS = 20       # for the window to appear
START_SECONDS = 6       # for a newly started Spotify to finish loading
RESULT_SECONDS = 2      # for the search results
PLAY_SECONDS = 6        # for the song to start


def find_window():
    return win.find_window(PROGRAMS)


def play(query):
    """Play the best match. Returns what is now playing, or None if it didn't
    start. Raises OSError if Spotify isn't installed."""

    query = win.clean_text(query, 100)

    window = find_window()
    if not window:
        win.start("spotify:")
        window = win.wait(find_window, OPEN_SECONDS)
        if not window:
            return None
        time.sleep(START_SECONDS)
        window = find_window() or window

    before = win.title(window)

    try:
        win.bring_to_front(window, PROGRAMS)
        win.press(PROGRAMS, win.CTRL, ord("K"))
        time.sleep(0.6)
        win.type_text(PROGRAMS, query)
        time.sleep(RESULT_SECONDS)
        win.press(PROGRAMS, win.SHIFT, win.ENTER)
    except win.NotInFront:
        print("\n[SPOTIFY] Another window was in front, so I stopped.")
        return None

    # The title is "Artist - Song" while playing, and "Spotify ..." when not.
    def started():
        title = win.title(window)
        if not title or title.lower().startswith("spotify"):
            return None
        words = [word for word in query.lower().split() if len(word) > 2]
        if title != before or any(word in title.lower() for word in words):
            return title
        return None

    return win.wait(started, PLAY_SECONDS)
