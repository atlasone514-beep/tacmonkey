"""Party picker (1.8): on the game's team screen (PartyEditor2), switch to a party by its name.

The party name button (main/Team) is a pulldown; while it's open its text holds every party's
name joined by " | " (20 on a normal account: "General | Boss | VCR | Team 4 | ..."), and each
row is Pulldown_contents/Item_N with the name as its text (about 8 show; the list scrolls).
Pressing a row picks that party. The choice is ONE setting shared by every stage, and the game
saves it the moment it's pressed, even without Go (tested 2026-11-30).
Some stages bring their own fixed party (Road to the Top: reported 2026-12-01) and have no
pulldown: there the party is left as it is and the stage runs with it.

Mixed into a farm (GenesisFarm subclasses): uses elements, press, tap, send, sleep, wait_for, log.
"""
import re

KEEP = "Keep current"   # leave the game's party alone
TEAM = "PartyEditor2(Clone)/CanvasBoundsPanel/main/Team"
PULL_ITEM = re.compile(r"Pulldown_contents/Item_(\d+)$")
PULL_LIST = "Team/bg/Pulldown_bg/Scroll_View"
OUTSIDE = (0.5, 0.95)


class PartyMixin:
    parties = ()          # the game's party names, as last read
    first_party = None    # the party the game had when the farm first saw a team screen
    on_parties = None     # called with the names whenever they're read
    party_set = None      # the last party this farm switched to (None: never switched)
    fixed_noted = False   # "fixed party" already logged for this stage
    pull_failed = False   # the last read_parties couldn't open the pulldown

    def party_button(self, els=None):
        """The party pulldown button, or None on a team screen without one (a fixed party)."""
        e = self.team_el(els)
        return e if e and e.get("on", True) else None

    def team_el(self, els=None):
        return next((e for e in (els or self.elements()) if e["top"] and e["path"].endswith(TEAM)),
                    None)

    def party_now(self):
        """The picked party's name, read off the closed button (open, it lists them all) - or
        None while the pulldown is open."""
        if self.pulldown_items():
            return None
        e = self.team_el()
        return e["text"].strip() if e and e["text"] else None

    def pulldown_items(self):
        out = []
        for e in self.elements():
            m = PULL_ITEM.search(e["path"])
            if m and e["top"] and e["text"]:
                out.append((int(m.group(1)), e))
        return sorted(out, key=lambda x: x[0])

    def open_pulldown(self):
        if self.pulldown_items():
            return True
        btn = self.party_button()
        if not btn:
            return False
        self.press(btn, "Party")
        return bool(self.wait_for(self.pulldown_items, 4))

    def note_fixed(self, why):
        if not self.fixed_noted:
            self.fixed_noted = True
            self.say(f"  Party: {why} - this stage runs with the party it has", "warn")

    def close_pulldown(self, name):
        """Close it on `name` (the party already picked: pressing it changes nothing)."""
        if self.pulldown_items():
            if not (name and self.pick_item(name)):
                self.tap(OUTSIDE)
            self.wait_for(lambda: not self.pulldown_items(), 3)

    def read_parties(self):
        """On a team screen: every party's name. The pulldown is opened and closed again on
        the party that was picked. self.pull_failed: it didn't open (a fixed party?)."""
        self.pull_failed = True
        if not self.party_button():   # a fixed party: nothing to read here
            return list(self.parties)
        now = self.party_now()
        if self.first_party is None:
            self.first_party = now
        if not self.open_pulldown():
            return list(self.parties)
        self.pull_failed = False
        e = self.team_el()
        names = [n.strip() for n in (e["text"] if e else "").split(" | ") if n.strip()]
        if len(names) > 1:
            self.parties = names
            if self.on_parties:
                self.on_parties(list(names))
        self.close_pulldown(now)
        return list(self.parties)

    def pick_item(self, name):
        """In the open pulldown: scroll until the row named `name` shows, press it."""
        anchor = None
        for step in range(7):
            hit = next((e for _, e in self.pulldown_items()
                        if e["text"].strip() == name and 0.15 < e["y"] < 0.95), None)
            if hit:
                self.press(hit, name)
                return True
            anchor = anchor or next((e for e in self.elements() if e["top"]
                                     and PULL_LIST in e["path"]), None)
            if not anchor:
                return False
            self.send(f"scroll {anchor['x']:.4f} {anchor['y']:.4f} {1 - step / 6:.3f}")
            self.sleep(0.4)
        return False

    def set_party(self, name):
        """On a team screen: make `name` the party (nothing to do when it already is)."""
        if not name or name == KEEP:
            return
        if not self.party_button():
            self.note_fixed("no party button (a fixed party)")
            return
        now = self.party_now()
        if self.first_party is None:
            self.first_party = now
        if now == name:
            return
        if name not in self.parties:   # none read yet, or it's new since the last read
            self.read_parties()
            if self.pull_failed:
                self.read_parties()   # once more: the game may have been slow
            if self.pull_failed:
                self.note_fixed("the party button didn't open")
                return
        if self.parties and name not in self.parties:
            raise RuntimeError(f'the party "{name}" isn\'t in the game\'s list any more '
                               "(renamed?) - pick it again")
        if not self.open_pulldown() and not self.open_pulldown():
            # pressed twice and nothing opened: a fixed party with a button that does nothing
            self.note_fixed("the party button didn't open")
            return
        if not self.pick_item(name):
            # the saved names may be old: read the game's list (the menus get it) and say so
            self.read_parties()
            if name not in self.parties:
                raise RuntimeError(f'the party "{name}" isn\'t in the game\'s list any more '
                                   "(renamed?) - pick it again")
            raise RuntimeError(f'couldn\'t pick the party "{name}"')
        if not self.wait_for(lambda: self.party_now() == name, 4):
            raise RuntimeError(f'the party didn\'t change to "{name}"')
        self.party_set = name
        self.log(f"  Party: {name}")


__all__ = ["PartyMixin", "KEEP"]
