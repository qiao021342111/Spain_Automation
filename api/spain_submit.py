"""西班牙预约提交侧接口封装（/spain/submit）。"""

from __future__ import annotations

from typing import Any

from api import paths
from core.client import ApiClient


class SpainSubmitApi:
    def __init__(self, client: ApiClient) -> None:
        self._client = client

    def find_have_time_querying(self, visa_order_id: int) -> dict[str, Any]:
        """是否有进行中的获取时间任务。QA 曾返回 HTTP 404。"""
        return self._client.post(
            paths.SUBMIT_FIND_TIME_QUERYING,
            params={"visaOrderId": visa_order_id},
        )

    def submit(self, visa_order_id: int | None = None) -> dict[str, Any]:
        """提交订单。需已保存申请人（如 WAIT_SUBMIT）才可能成功。"""
        params = {"visaOrderId": visa_order_id} if visa_order_id is not None else None
        return self._client.post(paths.SUBMIT, params=params)

    def query_time(self, visa_order_id: int) -> dict[str, Any]:
        """获取最新可约时间；依赖订单状态与爬虫结果。"""
        return self._client.post(paths.SUBMIT_QUERY_TIME, params={"visaOrderId": visa_order_id})

    def submit_appointment(self, payload: dict[str, Any]) -> dict[str, Any]:
        """选时段预约。body 含 visaOrderId、appointmentDate、hosted、payType 等。"""
        return self._client.post(paths.SUBMIT_APPOINTMENT, json_body=payload)

    def close_hosted(self, visa_order_id: int) -> dict[str, Any]:
        """关闭托管（仅托管预约中可用）。"""
        return self._client.post(paths.SUBMIT_CLOSE_HOSTED, params={"visaOrderId": visa_order_id})

    def confirm_paid(self, visa_order_id: int) -> dict[str, Any]:
        """确认付款 / 再查一次，建支付查单任务。"""
        return self._client.post(paths.SUBMIT_CONFIRM_PAID, params={"visaOrderId": visa_order_id})

    def get_last_sync_appointment_task(self, visa_order_id: int) -> dict[str, Any]:
        """最近一次支付查单任务，供前端轮询。"""
        return self._client.post(
            paths.SUBMIT_LAST_SYNC_TASK,
            params={"visaOrderId": visa_order_id},
        )

    def update_hosted_times(self, payload: dict[str, Any]) -> dict[str, Any]:
        """托管刷号中修改期望时段；待付款不可调。"""
        return self._client.post(paths.SUBMIT_UPDATE_HOSTED_TIMES, json_body=payload)
