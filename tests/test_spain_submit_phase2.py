"""阶段2用例：依赖爬虫/异步状态，需先跑阶段1写出 pending。

标记 phase2 / slow_poll；命令：
  .venv/bin/pytest tests/test_spain_submit_phase2.py tests/test_spain_flow.py -m phase2 --env=test

轮询超时或 EVISA_SUBMIT_ERROR 记失败。pending 为空才 SETUP skip。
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
from tests.order_factory import find_order, select_pending, wait_until
from tests.order_state import SUBMIT_FAIL_STATUSES, OrderStatus, assert_detail, read_detail


@pytest.mark.phase2
@pytest.mark.slow_poll
@pytest.mark.submit
@pytest.mark.parametrize("case", parametrized_cases("spain_submit/query_time_phase2.yaml"))
def test_query_time_phase2(
    case: dict[str, Any],
    order_api: SpainOrderApi,
    submit_api: SpainSubmitApi,
    order_cleanup: OrderCleanup,
) -> None:
    """读 TC_SUBMIT_102 pending → 等到 WAIT_INTERVIEW → queryTime code=0。"""
    allure.dynamic.title(case["title"])
    setup = case.get("setup") or {}
    pending = select_pending(target=setup.get("pending_target"))
    order_id = int(pending["visa_order_id"])
    source = pending.get("source", "created")
    allure.attach(
        f"source={source}\nvisaOrderId={order_id}\npending={pending}",
        name="阶段2订单来源",
        attachment_type=allure.attachment_type.TEXT,
    )

    def _status() -> dict[str, Any]:
        try:
            data = read_detail(order_api, order_id)
        except AssertionError as exc:
            return {"orderStatus": None, "error": str(exc)}
        return {
            "detail_code": 0,
            "orderStatus": data.get("orderStatus"),
        }

    wait_until(
        lambda: (
            OrderStatus.WAIT_INTERVIEW
            if _status().get("orderStatus") == OrderStatus.WAIT_INTERVIEW
            else None
        ),
        reason=f"WAIT_INTERVIEW visaOrderId={order_id} source={source}",
        status_reader=_status,
        on_timeout="fail",
        fail_statuses=SUBMIT_FAIL_STATUSES,
    )

    expected = dict(case.get("expected") or {})
    expect_status = expected.pop("orderStatus", OrderStatus.WAIT_INTERVIEW)
    response = submit_api.query_time(order_id)
    data = assert_success(response, expected=expected)
    assert_detail(order_api, order_id, order_status=expect_status)
    allure.attach(
        f"queryTime 成功 data={data!r}",
        name="阶段2结果",
        attachment_type=allure.attachment_type.TEXT,
    )

    if pending.get("cleanup") and source == "created":
        for apply_id in pending.get("apply_ids") or []:
            order_cleanup.register_apply(order_id, int(apply_id))
        order_cleanup.register_order(order_id)


@pytest.mark.phase2
@pytest.mark.submit
def test_find_hosted_order_for_phase2(order_api: SpainOrderApi) -> None:
    """C 级探测：能否捞到托管现成单；没有则 SETUP skip，不造长链路。"""
    allure.dynamic.title("阶段2-捞托管现成单")
    prepared = find_order(order_api, hosted=1, page_size=50)
    if prepared is None:
        pytest.skip("SETUP：QA 无 hosted=1 的现成单，关托管成功态暂不在本轮")
    allure.attach(
        f"source=reused visaOrderId={prepared.visa_order_id} orderStatus={prepared.order_status}",
        name="阶段2订单来源",
        attachment_type=allure.attachment_type.TEXT,
    )
    assert prepared.source == "reused"
    assert prepared.visa_order_id > 0
