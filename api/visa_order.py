"""大订单公共接口封装（非 /spain/order 路径）。"""

from __future__ import annotations

from typing import Any

from api import paths
from core.client import ApiClient


class VisaOrderApi:
    def __init__(self, client: ApiClient) -> None:
        self._client = client

    def delete_order(self, visa_order_id: int) -> dict[str, Any]:
        """删除订单。查询参数名是 id，传入 createOrder 返回的签证订单号。"""
        return self._client.post(paths.VISA_ORDER_DELETE, params={"id": visa_order_id})
