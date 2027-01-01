"""Points that cannot be right go to a person, and two of the three answers must agree."""

from __future__ import annotations

import threading
from typing import Any

import numpy as np
import pytest

from app import gemini
from app.measurement import plausible
from app.measurement.mat import rectify_mat
from app.measurement.points import measure_garment
from tests.test_points import H_CM, POLO, W_CM, fake_gemini, polo_photo


@pytest.fixture(scope="module")
def photo() -> np.ndarray:
    return polo_photo(POLO)


def moved(name: str, p1: tuple[float, float] = (0, 0), p2: tuple[float, float] = (0, 0)):
    """A Gemini that is right except for one line, whose ends are shifted by (x, y) cm."""
    right = fake_gemini(POLO)

    def call(image: np.ndarray, names: Any) -> dict[str, Any]:
        raw = right(image, names)
        for m in raw["measurements"]:
            if m["name"] == name:
                for key, (dx, dy) in (("p1", p1), ("p2", p2)):
                    m[key] = [m[key][0] + dy / H_CM * 1000, m[key][1] + dx / W_CM * 1000]
        return raw

    return call


def in_turn(*callers):
    """Each ask gets the next answer. Asks run at the same time, so hand them out under a lock."""
    left, lock = list(callers), threading.Lock()

    def call(image: np.ndarray, names: Any) -> dict[str, Any]:
        with lock:
            caller = left.pop(0)
        return caller(image, names)

    return call


def by_name(result) -> dict:
    return {m.name: m for m in result.points.measurements}


def test_the_garment_is_cut_out_of_the_mat(photo) -> None:
    mask = plausible.garment_mask(rectify_mat(photo).rectified)
    h, w = mask.shape
    assert mask[h // 2, w // 2]  # the body
    assert not mask[int(0.05 * h), int(0.05 * w)]  # a printed marker
    assert not mask[int(0.6 * h), int(0.12 * w)]  # paper beside the body
    assert (mask == plausible.garment_mask(rectify_mat(photo).rectified)).all()  # same photo, same answer


def test_something_far_too_small_is_not_taken_for_a_garment() -> None:
    mat = np.full((900, 1000, 3), 200, np.uint8)
    mat[420:500, 460:540] = (70, 90, 160)  # 8 x 8 cm
    assert plausible.garment_mask(mat) is None


@pytest.mark.parametrize("asks", [1, 3])
def test_a_point_on_the_floor_goes_to_a_hand_check(photo, asks) -> None:
    """What the main model did with the red striped shirt on 29 Dec: confident, and 6 cm off the shirt."""
    r = measure_garment(photo, gemini_caller=moved("body_length", p1=(0, -6)), asks=asks)
    assert r.status == "check_by_hand"
    assert "body length (a point is not on the garment)" in r.message
    assert by_name(r)["chest_width"].status == "ok"


def test_a_diagonal_body_length_goes_to_a_hand_check(photo) -> None:
    r = measure_garment(photo, gemini_caller=moved("body_length", p1=(-15, 0), p2=(25, 0)), asks=1)
    assert r.status == "check_by_hand" and "not square" in r.message


def test_a_chest_line_across_the_shoulders_goes_to_a_hand_check(photo) -> None:
    r = measure_garment(photo, gemini_caller=moved("chest_width", p1=(0, -12), p2=(0, -12)), asks=1)
    assert r.status == "check_by_hand" and "too close to the shoulder" in r.message


def test_a_garment_turned_on_the_mat_is_not_flagged_for_its_angle() -> None:
    class Line:
        def __init__(self, name, p1, p2):
            self.name, self.p1, self.p2 = name, p1, p2

    # Chest and length both turned by the same 20 degrees.
    c, s = np.cos(np.radians(20)), np.sin(np.radians(20))

    def norm(x, y):
        return ((45 + x * s + y * c) / H_CM * 1000, (50 + x * c - y * s) / W_CM * 1000)

    chest = Line("chest_width", norm(-27, -10), norm(27, -10))
    length = Line("body_length", norm(-6, -30), norm(-6, 40))
    assert plausible.problems(None, [chest, length], W_CM, H_CM) == {}


def test_one_odd_answer_is_outvoted(photo) -> None:
    good, odd = fake_gemini(POLO), moved("sleeve_length", p2=(-5, 0))
    r = measure_garment(photo, gemini_caller=in_turn(good, odd, good), asks=3)
    sleeve = by_name(r)["sleeve_length"]
    assert r.status == "ok", r.message
    assert sleeve.length_cm == pytest.approx(POLO["sleeve_length"], abs=0.5)
    assert len(sleeve.answers_cm) == 3 and min(sleeve.answers_cm) < 18


def test_three_different_answers_go_to_a_hand_check(photo) -> None:
    good = fake_gemini(POLO)
    r = measure_garment(
        photo,
        gemini_caller=in_turn(good, moved("sleeve_length", p2=(-5, 0)), moved("sleeve_length", p2=(-9, 0))),
        asks=3,
    )
    assert r.status == "check_by_hand"
    assert "sleeve length (answers from" in r.message
    assert by_name(r)["chest_width"].status == "ok"


def test_close_answers_widen_the_uncertainty(photo) -> None:
    good, near = fake_gemini(POLO), moved("sleeve_length", p2=(0, 7))  # a little longer, still on the cuff
    one = by_name(measure_garment(photo, gemini_caller=good, asks=1))["sleeve_length"]
    many = by_name(measure_garment(photo, gemini_caller=in_turn(good, near, near), asks=3))["sleeve_length"]
    spread = max(many.answers_cm) - min(many.answers_cm)
    assert 0.5 < spread <= 1.5 and many.status == "ok"
    assert many.uncertainty_cm == pytest.approx(max(one.uncertainty_cm, spread), abs=0.2)


def test_failed_asks_leave_the_others_and_one_answer_alone_is_not_enough(photo) -> None:
    good = fake_gemini(POLO)

    def busy(*_: Any) -> dict:
        raise RuntimeError("quota")

    assert measure_garment(photo, gemini_caller=in_turn(good, busy, good), asks=3).status == "ok"
    alone = measure_garment(photo, gemini_caller=in_turn(busy, good, busy), asks=3)
    assert alone.status == "check_by_hand" and "only one usable answer" in alone.message
    none = measure_garment(photo, gemini_caller=busy, asks=3)
    assert none.status == "check_by_hand" and "quota" in none.message


def test_each_thread_knows_which_model_answered_it() -> None:
    seen = {}
    barrier = threading.Barrier(2)

    def ask(model: str) -> None:
        gemini._record(model)
        barrier.wait()  # both have recorded before either reads
        seen[model] = gemini.answered_by()

    threads = [threading.Thread(target=ask, args=(m,)) for m in ("main", "small")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == {"main": "main", "small": "small"}
