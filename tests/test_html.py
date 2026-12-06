"""The HTML report is one self-contained file: tabs, both themes, inline SVG, no fetches."""

import re
from html.parser import HTMLParser

import pytest
from helpers import LTL, contract, inv, parcel, run, ship

from freight_audit.html_report import TABS, hbar, lines, nice_ticks, stacked, to_html

A = run([inv("I1", linehaul=25000, fuel=5000),
         inv("I2", pro="P2", bol="B2", acc=(("SORT", 999),)),
         parcel("Q1", acc=(("ADHD", 1500),))],
        [ship(), ship("P2", "B2"), ship("Q1", "BQQ1", 10, 2, "")])
HTML = to_html(A)


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.ids = [], [], []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if "id" in d:
            self.ids.append(d["id"])
        if tag not in ("meta", "br", "line", "circle", "rect", "polyline", "path", "input"):
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if tag in ("line", "circle", "rect", "polyline", "path"):
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(tag)
        else:
            self.stack.pop()


def test_html_is_balanced():
    p = Tags()
    p.feed(HTML)
    assert p.errors == [] and p.stack == []


def test_ids_are_unique():
    p = Tags()
    p.feed(HTML)
    assert len(p.ids) == len(set(p.ids))


@pytest.mark.parametrize("tab", [k for k, _ in TABS])
def test_every_tab_has_a_section_and_a_link(tab):
    assert f'<section id="{tab}"' in HTML and f'href="#{tab}"' in HTML


def test_only_overview_visible_at_load():
    shown = re.findall(r'<section id="(\w+)"(?! hidden)>', HTML)
    assert shown == ["overview"]


def test_no_external_fetches():
    for url in re.findall(r'(?:src|href)="([^"#][^"]*)"', HTML):
        pytest.fail(f"external reference {url}")
    assert "@import" not in HTML and "url(" not in HTML


def test_dark_and_light_themes():
    assert "prefers-color-scheme:dark" in HTML and ":root[data-theme=dark]" in HTML
    assert 'id="theme"' in HTML and "data-theme" in HTML


def test_one_document():
    assert HTML.startswith("<!doctype html>") and HTML.count("<html") == 1
    assert HTML.endswith("</html>\n") and "<title>freight-audit report</title>" in HTML


def test_dispute_rows_and_filters():
    assert HTML.count('data-g="Test LTL"') == 2 and HTML.count('data-g="Test Parcel"') == 1
    assert 'data-k="all"' in HTML and "All (3)" in HTML


def test_values_are_escaped():
    bad = "A<b>&Co"
    c = contract(LTL, carrier=bad)
    a = run([inv(carrier=bad, acc=(("SORT", 100),))], [ship()], contracts={bad: c})
    out = to_html(a)
    assert bad not in out and "A&lt;b&gt;&amp;Co" in out


def test_svg_has_accessible_labels():
    for svg in re.findall(r"<svg[^>]*>", HTML):
        assert 'role="img"' in svg and "aria-label=" in svg


def test_note_in_footer():
    assert "All data is synthetic" in HTML.split("<footer>")[1]


@pytest.mark.parametrize("top,ticks", [
    (0, [0.0, 1.0]), (4, [0, 1, 2, 3, 4]), (9, [0, 5, 10]), (130, [0, 50, 100, 150]),
    (7000, [0, 2000, 4000, 6000, 8000]),
])
def test_nice_ticks(top, ticks):
    assert nice_ticks(top) == ticks


def test_hbar_empty_and_zero():
    assert "Nothing to show" in hbar([], "x")
    assert "Nothing to show" in hbar([("a", 0, 0)], "x")


def test_hbar_labels_and_values():
    out = hbar([("Alpha", 12345, 0), ("Beta", 100, 1)], "bars")
    assert "Alpha" in out and "$123" in out and out.count("<rect") == 2


def test_stacked_totals_on_top():
    out = stacked(["Jan", "Feb"], [("A", [100, 0]), ("B", [50, 400])], "s")
    assert "$2</text>" in out and "$4</text>" in out and out.count('class="bar') == 3


def test_stacked_empty():
    assert "Nothing to show" in stacked(["Jan"], [("A", [0])], "s")


def test_lines_draw_dashed_and_points():
    out = lines([("a", [1.0, 2.0, None, 3.0], 0, False), ("b", [2.0, 2.0, 2.0, 2.0], 1, True)],
                ["w1", "w2", "w3", "w4"], "l", "%", mark=2, mark_label="change")
    assert out.count("<polyline") == 2 and "dash" in out and out.count("<circle") == 3
    assert "change" in out and 'class="chg"' in out


def test_lines_empty():
    assert "Nothing to show" in lines([("a", [None], 0, False)], ["w"], "l")


def test_keyboard_and_screen_reader_basics():
    assert ":focus-visible" in HTML and "<main>" in HTML
    assert HTML.count('<th scope="col"') == len(re.findall(r"<th[ >]", HTML))
    assert HTML.count('class="scroll" tabindex="0" role="region" aria-label=') == \
        HTML.count('class="scroll"')
