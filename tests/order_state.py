"""订单状态常量与详情预言机。

状态值以业务状态机为准，断言用详情里的 orderStatus，不用 HTTP 200。
"""

from __future__ import annotations

from typing import Any

import pytest

from api.spain_order import SpainOrderApi
from core.assertor import assert_success


class OrderStatus:
    WAIT_FILL = "WAIT_FILL"
    WAIT_SUBMIT = "WAIT_SUBMIT"
    APPLYING = "APPLYING"
    EVISA_SUBMIT_ERROR = "EVISA_SUBMIT_ERROR"
    WAIT_INTERVIEW = "WAIT_INTERVIEW"
    INTERVIEWING = "INTERVIEWING"
    WAIT_PAY = "WAIT_PAY"
    INTERVIEW_SUCCESS = "INTERVIEW_SUCCESS"
    INTERVIEW_ERROR = "INTERVIEW_ERROR"


SUBMIT_FAIL_STATUSES = frozenset({OrderStatus.EVISA_SUBMIT_ERROR})
APPOINTMENT_FAIL_STATUSES = frozenset({OrderStatus.INTERVIEW_ERROR})


def read_detail(order_api: SpainOrderApi, visa_order_id: int) -> dict[str, Any]:
    """读取订单详情 data；失败则把断言抛给调用方。"""
    data = assert_success(
        order_api.get_order_detail(visa_order_id),
        expected={"code": 0, "data_type": "dict"},
    )
    assert isinstance(data, dict)
    return data


def assert_detail(
    order_api: SpainOrderApi,
    visa_order_id: int,
    *,
    order_status: str | None = None,
    hosted: int | None = None,
    apply_num: int | None = None,
) -> dict[str, Any]:
    """按状态机断言详情。hosted 按 0/1 比较，兼容布尔。"""
    data = read_detail(order_api, visa_order_id)
    assert data.get("visaOrderId") == visa_order_id, data
    if order_status is not None:
        actual = data.get("orderStatus")
        assert actual == order_status, (
            f"orderStatus 期望 {order_status}，实际 {actual}，visaOrderId={visa_order_id}"
        )
    if hosted is not None:
        actual_hosted = data.get("hosted")
        assert int(bool(actual_hosted) if isinstance(actual_hosted, bool) else (actual_hosted or 0)) == int(
            hosted
        ), f"hosted 期望 {hosted}，实际 {actual_hosted}，visaOrderId={visa_order_id}"
    if apply_num is not None:
        assert data.get("applyNum") == apply_num, (
            f"applyNum 期望 {apply_num}，实际 {data.get('applyNum')}，visaOrderId={visa_order_id}"
        )
    return data


def assert_appointment_letter(body: dict[str, Any]) -> None:
    """INTERVIEW_SUCCESS 后必须能下到 PDF；400 / 非 PDF 记产品失败。"""
    if body.get("code") == 400:
        pytest.fail(
            f"预约成功态仍无预约信: code={body.get('code')} msg={body.get('msg')}"
        )
    raw = body.get("raw_text") or ""
    if not str(raw).startswith("%PDF"):
        pytest.fail(f"预约信不是 PDF: msg={body.get('msg')!r} keys={list(body)}")
