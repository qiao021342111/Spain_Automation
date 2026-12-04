"""需要等爬虫/异步回调的提交用例。

自建订单后在同一进程里轮询，CI 一次 pytest 即可，不读 pending 文件。
默认跟全量一起跑；要跳过长等待用：pytest -m "not slow_poll"
"""

from __future__ import annotations

from typing import Any

import allure
import pytest

from api.spain_order import SpainOrderApi
from api.spain_submit import SpainSubmitApi
from common.data_driver import parametrized_cases
from core.assertor import assert_success
from tests.order_factory import OrderStateFactory, find_order, wait_until
from tests.order_state import SUBMIT_FAIL_STATUSES, OrderStatus, assert_detail, read_detail


@pytest.mark.slow_poll
@pytest.mark.phase2
@pytest.mark.submit
@pytest.mark.parametrize("case", parametrized_cases("spain_submit/query_time_phase2.yaml"))
def test_query_time_after_submit(
    case: dict[str, Any],
    order_api: SpainOrderApi,
    submit_api: SpainSubmitApi,
    order_factory: OrderStateFactory,
) -> None:
    """自建到 APPLYING → 等到 WAIT_INTERVIEW → queryTime code=0。"""
    allure.dynamic.title(case["title"])
    setup = case.get("setup") or {}
    prepared = order_factory.prepare(
        setup.get("target", "AFTER_SUBMIT"),
        create_order=setup.get("create_order"),
        save_order=setup.get("save_order"),
    )
    order_id = prepared.visa_order_id
    assert_detail(order_api, order_id, order_status=OrderStatus.APPLYING)

    def _status() -> dict[str, Any]:
        try:
            data = read_detail(order_api, order_id)
        except AssertionError as exc:
            return {"orderStatus": None, "error": str(exc)}
        return {"orderStatus": data.get("orderStatus")}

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

    expected = dict(case.get("expected") or {})
    expect_status = expected.pop("orderStatus", OrderStatus.WAIT_INTERVIEW)
    response = submit_api.query_time(order_id)
    data = assert_success(response, expected=expected)
    assert_detail(order_api, order_id, order_status=expect_status)
    allure.attach(
        f"queryTime 成功 data={data!r}",
        name="queryTime",
        attachment_type=allure.attachment_type.TEXT,
    )


@pytest.mark.submit
def test_find_hosted_order(order_api: SpainOrderApi) -> None:
    """探测能否捞到托管现成单；没有则 SETUP skip，不造长链路。"""
    allure.dynamic.title("捞托管现成单")
    prepared = find_order(order_api, hosted=1, page_size=50)
    if prepared is None:
        pytest.skip("SETUP：QA 无 hosted=1 的现成单，关托管成功态暂不在本轮")
    allure.attach(
        f"source=reused visaOrderId={prepared.visa_order_id} orderStatus={prepared.order_status}",
        name="订单来源",
        attachment_type=allure.attachment_type.TEXT,
    )
    assert prepared.source == "reused"
    assert prepared.visa_order_id > 0
