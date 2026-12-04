"""阶段2用例：依赖爬虫/异步状态，需先跑阶段1写出 pending。

标记 phase2 / slow_poll；命令：
  .venv/bin/pytest tests/test_spain_submit_phase2.py -m phase2 --env=test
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
from tests.order_factory import find_order, load_pending, wait_until


def _pending_order(case: dict[str, Any]) -> dict[str, Any]:
    """从 pending 取单；没有符合条件的单则 skip。"""
    target = (case.get("setup") or {}).get("pending_target")
    orders = load_pending()
    if not orders:
        pytest.skip("pending 为空：请先跑阶段1（含 TC_SUBMIT_102 write_pending）")
    if target:
        matched = [item for item in orders if item.get("target") == target]
        if not matched:
            pytest.skip(f"pending 中没有 target={target} 的订单")
        return matched[0]
    return orders[0]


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
    """读 pending → 轮询 queryTime 到 code=0 → 断言；超时 skip。"""
    allure.dynamic.title(case["title"])
    pending = _pending_order(case)
    order_id = int(pending["visa_order_id"])
    source = pending.get("source", "created")
    allure.attach(
        f"source={source}\nvisaOrderId={order_id}\npending={pending}",
        name="阶段2订单来源",
        attachment_type=allure.attachment_type.TEXT,
    )

    def _status() -> dict[str, Any]:
        # 仅用于轮询日志，展示当前订单状态
        detail = order_api.get_order_detail(order_id)
        body = detail if isinstance(detail, dict) else {}
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        return {
            "detail_code": body.get("code"),
            "orderStatus": data.get("orderStatus"),
        }

    def _ready() -> dict[str, Any] | None:
        response = submit_api.query_time(order_id)
        if response.get("code") == 0:
            return response
        return None

    response = wait_until(
        _ready,
        reason=f"queryTime code=0 visaOrderId={order_id} source={source}",
        status_reader=_status,
    )
    data = assert_success(response, expected=case.get("expected"))
    allure.attach(
        f"queryTime 成功 data={data!r}",
        name="阶段2结果",
        attachment_type=allure.attachment_type.TEXT,
    )

    # 自建且标记 cleanup 的单，本阶段测完再删
    if pending.get("cleanup") and source == "created":
        for apply_id in pending.get("apply_ids") or []:
            order_cleanup.register_apply(order_id, int(apply_id))
        order_cleanup.register_order(order_id)


@pytest.mark.phase2
@pytest.mark.submit
def test_find_hosted_order_for_phase2(order_api: SpainOrderApi) -> None:
    """C 级探测：能否捞到托管现成单；没有则 skip，不造长链路。"""
    allure.dynamic.title("阶段2-捞托管现成单")
    prepared = find_order(order_api, hosted=1, page_size=50)
    if prepared is None:
        pytest.skip("QA 无 hosted=1 的现成单，C 级托管用例暂不可跑")
    allure.attach(
        f"source=reused visaOrderId={prepared.visa_order_id} orderStatus={prepared.order_status}",
        name="阶段2订单来源",
        attachment_type=allure.attachment_type.TEXT,
    )
    assert prepared.source == "reused"
    assert prepared.visa_order_id > 0
