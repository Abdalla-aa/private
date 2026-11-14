"""UT: the admission rule (H.1) on the three V2c cases and the edge cases."""

import pytest

from rfa.services.assistant import decide_admission


def decide(**kw):
    base = dict(
        breaker_open=False,
        running=0,
        queued=0,
        mine=0,
        g_s=15.0,
        g_max_s=20.0,
        max_active=2,
        max_waiting=2,
        deadline_s=45.0,
        overhead_s=7.3,
    )
    base.update(kw)
    return decide_admission(**base)


def test_free_slot_admitted():
    d = decide(running=1)
    assert d.admitted and d.queue_position == 2


@pytest.mark.parametrize("queued", [0, 1])
def test_waiting_slots_open_with_the_estimates(queued):
    d = decide(running=2, queued=queued)  # ceil(k/2) x 20 + 15 + 7.3 = 42.3 <= 45
    assert d.admitted and d.queue_position == 3 + queued


def test_queue_full_is_busy():
    d = decide(running=2, queued=2)
    assert not d.admitted and d.code == "assistant_busy" and d.retry_after_s == 20


def test_slow_gpu_closes_waiting_slots():
    assert not decide(running=2, g_s=17, g_max_s=22).admitted  # 22 + 17 + 7.3 = 46.3 > 45
    assert decide(running=1, g_s=17, g_max_s=22).admitted  # a free slot is still fine


def test_unreachable_deadline_is_unavailable():
    d = decide(g_s=38, g_max_s=40)  # 38 + 7.3 > 45 even with a free slot
    assert not d.admitted and d.code == "assistant_unavailable"


def test_breaker_and_per_user_limit_come_first():
    assert decide(breaker_open=True).code == "assistant_unavailable"
    assert decide(mine=1).code == "user_job_limit"
