"""个人订单手动预约闭环：TC_FLOW_001。

一条用例从建单跑到预约信，中间在同一进程里轮询官网/回调。
CI 一次 pytest 即可，不再依赖 pending 文件或分两次执行。

findHaveTimeQuerying 本轮不做（QA HTTP 404）。
关托管 / 改托管时段成功态不在本文件（需要 INTERVIEWING 且 hosted=1）。
"""

from __future__ import annotations

from typing import Any

import allure
import pytest

from api.spain_order import SpainOrderApi
from api.spain_submit import SpainSubmitApi
from common.data_driver import parametrized_cases
from core.assertor import assert_success
from tests.order_factory import OrderStateFactory, wait_until
from tests.order_state import (
    APPOINTMENT_FAIL_STATUSES,
    SUBMIT_FAIL_STATUSES,
    OrderStatus,
    assert_appointment_letter,
    assert_detail,
    read_detail,
)


def _expect(case: dict[str, Any], key: str) -> dict[str, Any]:
    expected = (case.get("expected") or {}).get(key) or {}
    return {
        "order_status": expected.get("orderStatus"),
        "hosted": expected.get("hosted"),
        "apply_num": expected.get("applyNum"),
    }


@pytest.mark.flow
@pytest.mark.smoke
@pytest.mark.submit
@pytest.mark.slow_poll
@pytest.mark.phase2
@pytest.mark.parametrize("case", parametrized_cases("spain_flow/flow_001.yaml"))
def test_flow_001(
    case: dict[str, Any],
    order_api: SpainOrderApi,
    submit_api: SpainSubmitApi,
    order_factory: OrderStateFactory,
) -> None:
    """WAIT_FILL → APPLYING → WAIT_INTERVIEW → 选时 → 回调 → 预约信。超时/失败态记红。"""
    allure.dynamic.title(case["title"])
    setup = case.get("setup") or {}

    with allure.step("createOrder → WAIT_FILL"):
        prepared = order_factory.create_saved(
            create_order=setup.get("create_order"),
            save_order={},
        )
        order_id = prepared.visa_order_id
        assert_detail(order_api, order_id, **_expect(case, "after_create"))

    with allure.step("saveOrder → 仍为 WAIT_FILL"):
        save_order = setup.get("save_order") or {}
        saved = assert_success(
            order_api.save_order({**save_order, "visaOrderId": order_id}),
            expected={"code": 0, "data_type": "bool"},
        )
        assert saved is True
        assert_detail(order_api, order_id, **_expect(case, "after_save"))

    with allure.step("createApplyInfo + saveApply → WAIT_SUBMIT"):
        order_factory.add_applicant(prepared)
        assert_detail(order_api, order_id, **_expect(case, "after_apply"))

    with allure.step("submit → APPLYING"):
        order_factory.submit_order(prepared)
        assert_detail(order_api, order_id, **_expect(case, "after_submit"))

    def _status() -> dict[str, Any]:
        try:
            data = read_detail(order_api, order_id)
        except AssertionError as exc:
            return {"orderStatus": None, "error": str(exc)}
        return {
            "orderStatus": data.get("orderStatus"),
            "hosted": data.get("hosted"),
        }

    with allure.step("轮询详情到 WAIT_INTERVIEW"):
        wait_until(
            lambda: (
                OrderStatus.WAIT_INTERVIEW
                if _status().get("orderStatus") == OrderStatus.WAIT_INTERVIEW
                else None
            ),
            reason=f"WAIT_INTERVIEW visaOrderId={order_id}",
            status_reader=_status,
            on_timeout="fail",
            fail_statuses=SUBMIT_FAIL_STATUSES,
        )
        assert_detail(order_api, order_id, **_expect(case, "after_query_time"))

    with allure.step("queryTime code=0"):
        query = assert_success(submit_api.query_time(order_id), expected={"code": 0})
        allure.attach(f"queryTime data={query!r}", name="queryTime", attachment_type=allure.attachment_type.TEXT)

    with allure.step("submitAppointment → INTERVIEWING"):
        appointment = {**(case.get("appointment") or {}), "visaOrderId": order_id}
        booked = assert_success(
            submit_api.submit_appointment(appointment),
            expected={"code": 0, "data_type": "bool"},
        )
        assert booked is True
        assert_detail(order_api, order_id, **_expect(case, "after_appointment"))

    with allure.step("轮询预约回调：SUCCESS / WAIT_PAY / ERROR"):
        outcome = wait_until(
            lambda: (
                status
                if (status := _status().get("orderStatus"))
                in {OrderStatus.INTERVIEW_SUCCESS, OrderStatus.WAIT_PAY}
                else None
            ),
            reason=f"预约回调 visaOrderId={order_id}",
            status_reader=_status,
            on_timeout="fail",
            fail_statuses=APPOINTMENT_FAIL_STATUSES,
        )

    if outcome == OrderStatus.WAIT_PAY:
        with allure.step("WAIT_PAY → confirmPaid，再等到成功或失败"):
            assert_success(submit_api.confirm_paid(order_id), expected={"code": 0})
            outcome = wait_until(
                lambda: (
                    status
                    if (status := _status().get("orderStatus")) == OrderStatus.INTERVIEW_SUCCESS
                    else None
                ),
                reason=f"支付后 INTERVIEW_SUCCESS visaOrderId={order_id}",
                status_reader=_status,
                on_timeout="fail",
                fail_statuses=APPOINTMENT_FAIL_STATUSES,
            )

    with allure.step("INTERVIEW_SUCCESS → 下载预约信 PDF"):
        assert outcome == OrderStatus.INTERVIEW_SUCCESS, outcome
        assert_detail(order_api, order_id, order_status=OrderStatus.INTERVIEW_SUCCESS)
        assert_appointment_letter(order_api.download_file(order_id))
