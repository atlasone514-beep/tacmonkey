"""The window's look, shared by every page: Claude's dark theme (neutral near-black greys, a blue
accent, saturated green for Start) and the font.
"""

BG, PANEL, FIELD = "#1c1c1c", "#242424", "#2f2f2f"
FG, MUTED, DARK = "#ececec", "#9b9b9b", "#151515"
GREEN, YELLOW, ORANGE, RED, GREY, BLUE = ("#12a312", "#e8b33c", "#e8833f", "#e5534b",
                                          "#5c5c5c", "#5aa2f0")
ACCENT_TEXT = "#8cc2ff"   # blue text on the selected page's tint
NAV_SEL = "#1d3857"       # the selected page in the sidebar
TILE = "#2a2a2a"          # unit tiles on the Box events tab
ELEMENT_COLORS = {"Fire": "#e5534b", "Water": "#5aa2f0", "Thunder": "#e8b33c",
                  "Wind": "#3fb950", "Light": "#f0e6c0", "Dark": "#b48ce6"}
FONT = "Segoe UI"


def state_color(state):
    for prefix, color in (("Running", GREEN), ("Paused", YELLOW), ("Waiting", ORANGE),
                          ("Stuck", RED)):
        if state.startswith(prefix):
            return color
    return GREY
