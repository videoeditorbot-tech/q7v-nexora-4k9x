"""Visual checks for the long-video renderer. They test layout rules and broken output, not beauty."""
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import renderer as r  # noqa: E402

TWO = [("ahmed", "idle"), ("mona", "idle")]


def shot(chars=TWO, prop=None, text="كلام"):
    return {"text": text, "bg": "room", "chars": chars, "prop": prop}


def drawing(path, width, height):
    im = Image.new("RGB", (width + 40, height + 40), (0, 255, 0))
    im.paste((40, 90, 180), (20, 20, width + 20, height + 20))
    im.save(path)
    return str(path)


@pytest.fixture
def lib(tmp_path):
    person = drawing(tmp_path / "p.png", 260, 700)
    room = tmp_path / "room.jpg"
    Image.new("RGB", (1280, 720), (180, 160, 140)).save(room)
    return {"backgrounds": {"room": str(room)},
            "characters": {"ahmed": {"idle": person}, "mona": {"idle": person}},
            "props": {"train": drawing(tmp_path / "train.png", 1500, 300)}}


def test_people_keep_their_side():
    plans = r.seat_plan([shot(), shot(TWO[::-1]), shot()])
    assert plans[0] == plans[1] == plans[2]


def test_camera_never_repeats_twice_in_a_row():
    shots = [shot(text=t) for t in ["كلام", "فجأة", "محتار", "كلام"] * 5]
    for scene in range(8):
        kinds = r.shot_kinds(shots, [96] * len(shots), scene)
        assert all(a != b for a, b in zip(kinds, kinds[1:]))


@pytest.mark.parametrize("kind", ["pull", "push", "medium", "pan", "hold"])
@pytest.mark.parametrize("prop", [None, "train"])
def test_nobody_is_cut_off_at_the_side(lib, kind, prop):
    scene = shot(prop=prop)
    seats = r.seat_plan([scene])[0]
    edges = r.spans(scene, lib, seats)
    focus = r.W * 0.75, 260
    for step in range(11):
        cx, _, zoom = r.view(kind, step / 10, focus, 1.2, 1)
        cx, zoom = r.fit(cx, zoom, edges)
        left, _, right, _ = r.window(cx, r.H / 2, zoom, r.W, r.H)
        assert all(a >= left - 1 and b <= right + 1 for a, b in edges)


def test_long_object_leaves_room_for_people(lib):
    assert r.prop_size(shot(prop="train"), lib)[0] <= 300
    assert r.prop_size(shot([("ahmed", "idle")], "train"), lib)[0] <= 500


def test_empty_drawing_is_refused(tmp_path):
    path = tmp_path / "empty.png"
    Image.new("RGB", (100, 100), (0, 255, 0)).save(path)
    with pytest.raises(ValueError):
        r.cutout(str(path), 50)


def test_frames_have_the_right_size_and_are_not_blank(lib):
    levels = [1000.0] * 48
    frames = list(r.draw_shot(shot(), lib, levels, 0, 48, 0))
    assert len(frames) == 48
    for data in (frames[0], frames[-1]):
        assert len(data) == r.W * r.H * 3
        low, high = Image.frombytes("RGB", (r.W, r.H), data).convert("L").getextrema()
        assert high - low > 40


@pytest.mark.parametrize("style", ["رحلة في التاريخ", "لغز وتشويق"])
def test_characters_keep_their_own_colours(lib, style):
    frames = list(r.draw_shot(shot(), lib, [0.0] * 24, 0, 24, 0, style, kind="hold"))
    frame = Image.frombytes("RGB", (r.W, r.H), frames[-1])
    seats = r.seat_plan([shot()])[0]
    for x in seats.values():
        pixel = frame.getpixel((round(r.W * x), 400))
        assert all(abs(a - b) <= 6 for a, b in zip(pixel, (40, 90, 180))), pixel
