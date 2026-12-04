"""个人订单手动预约闭环：TC_FLOW_001。

阶段1（可进 smoke）：建单 → 填申请人 → submit 到 APPLYING，写 pending。
阶段2（phase2 / slow_poll）：等到 WAIT_INTERVIEW → queryTime → 选时预约 →
回调分叉（成功 / 待支付 / 失败）→ 预约信 PDF。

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
from tests.order_cleanup import OrderCleanup
from tests.order_factory import OrderStateFactory, select_pending, wait_until, write_pending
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
@pytest.mark.parametrize("case", parametrized_cases("spain_flow/flow_001.yaml"))
def test_flow_001_phase1(
    case: dict[str, Any],
    order_api: SpainOrderApi,
    order_factory: OrderStateFactory,
    order_cleanup: OrderCleanup,
    settings,
) -> None:
    """阶段1：WAIT_FILL → WAIT_SUBMIT → APPLYING，并把单号留给阶段2。"""
    allure.dynamic.title(case["title"] + "（阶段1）")
    setup = case.get("setup") or {}

    with allure.step("createOrder → WAIT_FILL"):
        prepared = order_factory.create_saved(
            create_order=setup.get("create_order"),
            save_order={},
        )
        assert_detail(order_api, prepared.visa_order_id, **_expect(case, "after_create"))

    with allure.step("saveOrder → 仍为 WAIT_FILL"):
        save_order = setup.get("save_order") or {}
        saved = assert_success(
            order_api.save_order({**save_order, "visaOrderId": prepared.visa_order_id}),
            expected={"code": 0, "data_type": "bool"},
        )
        assert saved is True
        assert_detail(order_api, prepared.visa_order_id, **_expect(case, "after_save"))

    with allure.step("createApplyInfo + saveApply → WAIT_SUBMIT"):
        order_factory.add_applicant(prepared)
        assert_detail(order_api, prepared.visa_order_id, **_expect(case, "after_apply"))

    with allure.step("submit → APPLYING"):
        order_factory.submit_order(prepared)
        assert_detail(order_api, prepared.visa_order_id, **_expect(case, "after_submit"))

    if setup.get("write_pending"):
        order_cleanup.keep(prepared.visa_order_id)
        write_pending(
            prepared,
            target=setup.get("pending_target", "READY_FOR_FLOW_001"),
            cleanup=True,
            extra={
                "flow": setup.get("flow", case["case_id"]),
                "appointment": case.get("appointment") or {},
            },
            env_name=settings.env_name,
        )


@pytest.mark.flow
@pytest.mark.phase2
@pytest.mark.slow_poll
@pytest.mark.submit
@pytest.mark.parametrize("case", parametrized_cases("spain_flow/flow_001.yaml"))
def test_flow_001_phase2(
    case: dict[str, Any],
    order_api: SpainOrderApi,
    submit_api: SpainSubmitApi,
    order_cleanup: OrderCleanup,
) -> None:
    """阶段2：WAIT_INTERVIEW → 选时 → 回调分叉 → 预约信。超时/失败态记红。"""
    allure.dynamic.title(case["title"] + "（阶段2）")
    setup = case.get("setup") or {}
    pending = select_pending(
        target=setup.get("pending_target", "READY_FOR_FLOW_001"),
        flow=setup.get("flow", case["case_id"]),
    )
    order_id = int(pending["visa_order_id"])
    allure.attach(
        f"source={pending.get('source')}\nvisaOrderId={order_id}\npending={pending}",
        name="阶段2订单来源",
        attachment_type=allure.attachment_type.TEXT,
    )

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
        query = assert_success(
            submit_api.query_time(order_id),
            expected={"code": 0},
        )
        allure.attach(f"queryTime data={query!r}", name="queryTime", attachment_type=allure.attachment_type.TEXT)

    with allure.step("submitAppointment → INTERVIEWING"):
        appointment = {
            **(pending.get("appointment") or case.get("appointment") or {}),
            "visaOrderId": order_id,
        }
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
        assert_detail(
            order_api,
            order_id,
            order_status=OrderStatus.INTERVIEW_SUCCESS,
        )
        assert_appointment_letter(order_api.download_file(order_id))

    if pending.get("cleanup") and pending.get("source", "created") == "created":
        for apply_id in pending.get("apply_ids") or []:
            order_cleanup.register_apply(order_id, int(apply_id))
        order_cleanup.register_order(order_id)
