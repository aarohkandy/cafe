"""The final review's website findings (reviewer E, 2026-12-01): E-1 to E-11, and the lead's L-2 to L-4.

There is no browser in the suite: each test reads `cafe/static/app.js`, `index.html` or `style.css` as text, the way `test_round22_d.py` does. Each one
fails on the files at 8d137f7 (the commit these fixes start from) and passes after. What a text test cannot show (that the page really behaves so) is said
in the hand-back (`review/final_2026-12-01/handback_web.md`)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).parent.parent
STATIC = ROOT / "cafe" / "static"
JS = (STATIC / "app.js").read_text()
HTML = (STATIC / "index.html").read_text()
CSS = (STATIC / "style.css").read_text()


def calls(name, text=JS):
    """The whole text of every `name(...)` call (balanced brackets)."""
    out = []
    for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\(", text):
        depth, j = 0, m.end()
        while True:
            c = text[j]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                if depth == 0:
                    break
                depth -= 1
            j += 1
        out.append(text[m.start():j + 1])
    return out


def function(name):
    """The text of `function name(...) { ... }` up to the next top-level `function` or comment banner."""
    i = JS.index(f"function {name}(")
    return JS[i:i + 6000]


def test_e1_a_leg_that_only_some_runs_reached_says_the_share():
    share = r"` in \$\{fmt\(\(l\.completed \?\? NaN\) \* 100, 0\)\}% of runs`"
    assert re.search(r"arrives in \$\{fmt\(l\.eta_min_p50, 0\)\} min` \+ \(l\.completed > 0 && l\.completed < 1 \? " + share, JS)
    assert "doesn't arrive" in JS


def test_e2_the_kind_and_the_battery_come_from_the_run_not_the_plan():
    assert "fleet.find(f => f.id === id)?.kind" not in JS
    assert "res.drones[id].kind || designFor(id)?.kind" in JS and "res.drones[id].battery_wh ?? designFor(id)?.battery_wh" in JS
    assert "r.z?.[0] < -2" in JS                                            # an unknown kind that went below -2 m is under water


def test_e2_an_unknown_kind_is_never_printed_as_surface():
    assert ': "surface";' not in JS                                         # the old fall-through of fillNow
    assert 'kind === "usv" ? "surface" : "—"' in JS
    assert 'kind === "usv" ? "on the surface" : ""' in JS and "where ? `${id}, ${where}` : id" in JS


def test_e3_the_status_line_counts_the_runs_the_verdict_counts():
    assert "${m.result.samples} runs" not in JS
    assert "the nominal run and ${m.result.fleet?.runs ?? m.result.samples - 1} more" in JS


def test_e4_enter_in_the_add_a_robot_dialog_presses_ok():
    menu = HTML[HTML.index("<menu>"):HTML.index("</menu>")]
    assert menu.index('value="ok"') < menu.index('value="cancel"')          # the first submit button is the one Enter presses
    assert re.search(r"^menu \{[^}]*flex-direction: row-reverse", CSS, re.M)   # and Cancel is still drawn on its left


def test_e5_a_flight_of_the_firmware_is_not_told_it_lacks_forces_has_no_resistance_badge_and_no_rate():
    assert "A flight of the firmware records position and attitude only" in JS
    assert re.search(r'kind === "usv" && src && !src\.resistance', JS)
    assert 'const rate = r => res.mode === "emulator" ? "One flight" : pct(r);' in JS
    assert "${pct(" not in JS[JS.index("function showResult"):JS.index("function storyBlock")]      # showResult prints its rate through `rate`


def test_e6_the_result_is_drawn_after_the_mission_page_is_shown():
    assert re.search(r'location\.hash = "plan"; route\(\); chart\.invalidateSize\(\); showResult\(', JS)


def test_e7_a_robot_with_no_track_is_skipped_and_said():
    assert "No track was recorded for this robot." in JS
    assert re.search(r"const r = rowAt\(res\.drones\[id\]\.track, t\);\n\s+if \(!r\) continue;", JS)


def test_e8_a_marginal_mission_with_no_reasons_says_the_runs_are_too_few():
    assert 'res.fleet.verdict === "MARGINAL" ? ", but the runs are too few to be sure" : ""' in JS


def test_e9_pressing_run_stops_the_animation_and_the_loop_survives_a_missing_run():
    run = JS[JS.index('$("#run").onclick'):JS.index("async function pollMission")]
    assert 'playing = false; $("#play").textContent = "Play";' in run
    assert "(function loop(now) { if (!playing || !current) return;" in JS


def test_e10_no_negative_zero_depth_for_a_surfaced_sub():
    assert len(re.findall(r"-\(r\.z", JS)) == JS.count("Math.max(0, -(r.z") == 2          # a depth is a height, negated: every one is clamped at 0


def test_e10_every_chart_names_itself():
    assert 'class: "tchart", role: "img", "aria-label": title' in JS
    charts = [c for c in calls("lineChart") if "rows:" in c]
    assert len(charts) == 3 and all("against mission time" in c for c in charts)
    assert "Depth and height of each robot against mission time" in JS and "Distance between ${lk.a} and ${lk.b} against mission time" in JS


def test_e10_a_design_row_answers_space_as_well_as_enter():
    assert 'e.key === "Enter" || e.key === " "' in JS


def test_e10_every_inline_number_and_select_of_the_route_editor_has_a_name():
    nums = [c for c in calls("num") if "=>" in c]                            # the calls, not the definition `const num = (v, on, attrs = {})`
    assert len(nums) == 9 and all("aria-label" in c for c in nums), [c for c in nums if "aria-label" not in c]
    editor = JS[:JS.index("// ---------------------------------------------------------------- hangar")]      # the Robots page's select sits inside a <label>
    selects = [c for c in calls("el", editor) if c.startswith('el("select", { class: "inline"')]
    assert len(selects) == 4 and all("aria-label" in c for c in selects), selects


def test_e11_the_size_of_a_vector_of_nulls_is_not_a_number():
    assert "const mag = v => Array.isArray(v) && v.length && v.every(Number.isFinite) ? Math.hypot(...v) : NaN;" in JS


def test_l2_no_field_request_is_made_for_a_map_with_no_width_or_height():
    r = function("refreshField")
    assert "b.getNorth() > b.getSouth() && b.getEast() > b.getWest()" in r
    assert r.index("b.getNorth() > b.getSouth()") < r.index("/api/env/field")


def test_l3_the_force_chart_says_what_thrust_and_drag_are_and_what_a_peak_is():
    i = JS.index("Solid: thrust")
    hint = JS[i:i + 400]
    assert "propellers" in hint and "hull" in hint and "once-a-second readings" in hint and "shorter than a second" in hint


def test_l4_the_comment_about_the_empty_line_follows_the_rule_it_is_about():
    line = next(x for x in CSS.splitlines() if x.startswith(".empty:has(+ :not(:empty))"))
    assert '"nothing here yet" goes when the list after it fills' in line
    assert CSS.count('"nothing here yet" goes when the list after it fills') == 1
