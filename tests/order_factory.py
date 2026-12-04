"""两阶段测试的订单前置工具。

阶段1：OrderStateFactory 用公开接口造到目标态；需要给阶段2用的单写入 pending。
阶段2：load_pending 取单号 → wait_until 等爬虫/异步就绪 → 再调业务接口。
现成单：find_order 从 listOrder 筛选，测完不删除。
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pytest

from api.spain_order import SpainOrderApi
from api.spain_submit import SpainSubmitApi
from common.data_driver import load_yaml_cases
from core.assertor import assert_success
from tests.order_cleanup import OrderCleanup

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# 阶段1 → 阶段2 的订单交接文件（reports/ 已 gitignore）
PENDING_FILE = PROJECT_ROOT / "reports" / "pending_orders.json"
APPLY_TEMPLATE = load_yaml_cases("spain_order/save_apply.yaml")[0]["request"]
DEFAULT_SAVE_ORDER = load_yaml_cases("spain_submit/submit.yaml")[0]["setup"]["save_order"]

# 爬虫回调约 5 分钟；可用环境变量覆盖，便于本地短超时冒烟
POLL_TIMEOUT_SEC = int(os.environ.get("PHASE2_POLL_TIMEOUT_SEC", "480"))
POLL_INTERVAL_SEC = int(os.environ.get("PHASE2_POLL_INTERVAL_SEC", "15"))

_PASSPORT_SEQ = 0


def _passport() -> str:
    """生成用例内唯一护照号，避免重复冲突。"""
    global _PASSPORT_SEQ
    _PASSPORT_SEQ += 1
    return f"E{int(time.time()) % 1000000:06d}{_PASSPORT_SEQ % 100:02d}"


def _logger() -> logging.Logger:
    return logging.getLogger("api_test")


@dataclass
class PreparedOrder:
    """工厂或捞单得到的订单快照。"""

    visa_order_id: int
    apply_ids: list[int] = field(default_factory=list)
    # created=本次新建；reused=listOrder 捞的现成单
    source: str = "created"
    order_status: str | None = None
    # 工厂推送进度：WAIT_FILL / WAIT_SUBMIT / APPLYING
    phase1_status: str | None = None


class OrderStateFactory:
    """按 target 组装公开接口链路，不等爬虫。

    支持：WAIT_FILL → WAIT_SUBMIT → AFTER_SUBMIT（submit 后业务态为 APPLYING）
    新建单会登记到 order_cleanup（阶段2要用时再 keep）。
    """

    def __init__(
        self,
        order_api: SpainOrderApi,
        submit_api: SpainSubmitApi,
        cleanup: OrderCleanup | None = None,
    ) -> None:
        self._order_api = order_api
        self._submit_api = submit_api
        self._cleanup = cleanup
        self._log = _logger()

    def create_saved(
        self,
        *,
        create_order: dict[str, Any] | None = None,
        save_order: dict[str, Any] | None = None,
    ) -> PreparedOrder:
        """建单并可选 saveOrder，停在 WAIT_FILL。"""
        create_order = create_order or {
            "consulateCity": "Shanghai",
            "appointmentType": "Individual",
            "applyNum": 1,
        }
        if save_order is None:
            save_order = dict(DEFAULT_SAVE_ORDER)

        order_id = self._create_order(create_order)
        prepared = PreparedOrder(
            visa_order_id=order_id,
            source="created",
            phase1_status="WAIT_FILL",
        )
        self._log.info("状态工厂 建单成功 source=created visaOrderId=%s", order_id)
        if self._cleanup is not None:
            self._cleanup.register_order(order_id)

        if save_order:
            saved = assert_success(
                self._order_api.save_order({**save_order, "visaOrderId": order_id}),
                expected={"code": 0, "data_type": "bool"},
            )
            assert saved is True
        prepared.order_status = self._read_status(order_id)
        return prepared

    def add_applicant(self, prepared: PreparedOrder, **overrides: Any) -> PreparedOrder:
        """createApplyInfo + saveApply，人数齐后应到 WAIT_SUBMIT。"""
        apply_id = self._new_apply(prepared.visa_order_id, **overrides)
        prepared.apply_ids.append(apply_id)
        prepared.phase1_status = "WAIT_SUBMIT"
        if self._cleanup is not None:
            self._cleanup.register_apply(prepared.visa_order_id, apply_id)
        prepared.order_status = self._read_status(prepared.visa_order_id)
        self._log.info(
            "状态工厂 到达 WAIT_SUBMIT visaOrderId=%s applyIds=%s orderStatus=%s",
            prepared.visa_order_id,
            prepared.apply_ids,
            prepared.order_status,
        )
        return prepared

    def submit_order(self, prepared: PreparedOrder) -> PreparedOrder:
        """submit 成功后业务状态应为 APPLYING。"""
        submitted = assert_success(
            self._submit_api.submit(prepared.visa_order_id),
            expected={"code": 0, "data_type": "bool"},
        )
        assert submitted is True
        prepared.phase1_status = "APPLYING"
        prepared.order_status = self._read_status(prepared.visa_order_id)
        self._log.info(
            "状态工厂 到达 APPLYING visaOrderId=%s orderStatus=%s",
            prepared.visa_order_id,
            prepared.order_status,
        )
        return prepared

    def prepare(
        self,
        target: str,
        *,
        create_order: dict[str, Any] | None = None,
        save_order: dict[str, Any] | None = None,
        apply_overrides: dict[str, Any] | None = None,
    ) -> PreparedOrder:
        """推到目标态并返回 PreparedOrder。save_order 默认用 submit 异常态模板。"""
        target = target.upper()
        prepared = self.create_saved(create_order=create_order, save_order=save_order)
        if target == "WAIT_FILL":
            return prepared

        self.add_applicant(prepared, **(apply_overrides or {}))
        if target == "WAIT_SUBMIT":
            return prepared

        if target == "AFTER_SUBMIT":
            return self.submit_order(prepared)

        raise ValueError(f"不支持的目标状态: {target}")

    def _create_order(self, setup: dict[str, Any]) -> int:
        response = self._order_api.create_order(
            consulate_city=setup.get("consulateCity", "Shanghai"),
            appointment_type=setup.get("appointmentType", "Individual"),
            apply_num=setup.get("applyNum", 1),
        )
        order_id = assert_success(response, expected={"code": 0, "data_type": "int"})
        assert isinstance(order_id, int)
        return order_id

    def _new_apply(self, order_id: int, **overrides: Any) -> int:
        """createApplyInfo 拿申请人 id，再 saveApply 填表。"""
        create_resp = self._order_api.create_apply_info(order_id)
        apply_id = assert_success(create_resp, expected={"code": 0, "data_type": "int"})
        assert isinstance(apply_id, int)
        passport_num = overrides.pop("passportNum", None) or _passport()
        payload = {
            **APPLY_TEMPLATE,
            "visaOrderApplyId": apply_id,
            "passportNum": passport_num,
            **overrides,
        }
        saved_id = assert_success(
            self._order_api.save_apply(payload),
            expected={"code": 0, "data_type": "int"},
        )
        assert isinstance(saved_id, int)
        return saved_id

    def _read_status(self, order_id: int) -> str | None:
        try:
            data = assert_success(
                self._order_api.get_order_detail(order_id),
                expected={"code": 0, "data_type": "dict"},
            )
        except AssertionError:
            return None
        if isinstance(data, dict):
            status = data.get("orderStatus")
            return str(status) if status is not None else None
        return None


def find_order(
    order_api: SpainOrderApi,
    *,
    order_status_list: list[str] | None = None,
    hosted: int | bool | None = None,
    page_num: int = 1,
    page_size: int = 50,
) -> PreparedOrder | None:
    """按状态/托管标记从列表捞第一笔现成单；找不到返回 None（调用方一般 skip）。"""
    payload: dict[str, Any] = {
        "pageNum": page_num,
        "pageSize": page_size,
        "desc": True,
    }
    if order_status_list:
        payload["orderStatusList"] = order_status_list
    if hosted is not None:
        payload["hosted"] = int(hosted) if isinstance(hosted, bool) else hosted

    data = assert_success(order_api.list_order(payload), expected={"code": 0, "data_type": "dict"})
    records = data.get("records") or []
    for record in records:
        if order_status_list and record.get("orderStatus") not in order_status_list:
            continue
        if hosted is not None:
            wanted = int(hosted) if isinstance(hosted, bool) else hosted
            if record.get("hosted") != wanted:
                continue
        order_id = record.get("visaOrderId")
        if not order_id:
            continue
        prepared = PreparedOrder(
            visa_order_id=int(order_id),
            source="reused",
            order_status=record.get("orderStatus"),
        )
        _logger().info(
            "捞现成单成功 source=reused visaOrderId=%s orderStatus=%s hosted=%s",
            prepared.visa_order_id,
            prepared.order_status,
            record.get("hosted"),
        )
        return prepared

    _logger().info(
        "捞现成单失败 filters=%s",
        {"orderStatusList": order_status_list, "hosted": hosted},
    )
    return None


def write_pending(
    prepared: PreparedOrder,
    *,
    target: str,
    cleanup: bool = True,
    extra: dict[str, Any] | None = None,
    env_name: str = "test",
) -> None:
    """阶段1落盘：按 visa_order_id 合并写入，避免后跑的用例覆盖先跑的 pending。"""
    PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
    existing_env = env_name
    orders: list[dict[str, Any]] = []
    if PENDING_FILE.exists():
        try:
            previous = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
            existing_env = str(previous.get("env") or env_name)
            orders = list(previous.get("orders") or [])
        except (json.JSONDecodeError, OSError):
            orders = []

    new_item = {
        "visa_order_id": prepared.visa_order_id,
        "apply_ids": prepared.apply_ids,
        "source": prepared.source,
        "phase1_status": prepared.phase1_status,
        "order_status": prepared.order_status,
        "target": target,
        "cleanup": cleanup,
        **(extra or {}),
    }
    orders = [item for item in orders if item.get("visa_order_id") != prepared.visa_order_id]
    orders.append(new_item)
    payload = {
        "env": existing_env,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "orders": orders,
    }
    PENDING_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _logger().info(
        "写入 pending source=%s visaOrderId=%s target=%s file=%s",
        prepared.source,
        prepared.visa_order_id,
        target,
        PENDING_FILE,
    )


def load_pending() -> list[dict[str, Any]]:
    """阶段2读取 pending；文件不存在返回空列表。"""
    if not PENDING_FILE.exists():
        _logger().info("pending 文件不存在: %s", PENDING_FILE)
        return []
    data = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
    orders = data.get("orders") or []
    _logger().info("读取 pending 共 %s 笔: %s", len(orders), PENDING_FILE)
    return orders


def select_pending(*, target: str | None = None, flow: str | None = None) -> dict[str, Any]:
    """阶段2取 pending。文件空或筛不到记 SETUP skip，不是产品失败。"""
    orders = load_pending()
    if not orders:
        pytest.skip("SETUP：pending 为空，请先跑阶段1（TC_FLOW_001 或 TC_SUBMIT_102）")
    matched = orders
    if target:
        matched = [item for item in matched if item.get("target") == target]
    if flow:
        matched = [item for item in matched if item.get("flow") == flow]
    if not matched:
        pytest.skip(f"SETUP：pending 中没有 target={target!r} flow={flow!r}")
    return matched[0]


def _status_from_reader(current: Any) -> str | None:
    if isinstance(current, dict):
        value = current.get("orderStatus")
        return str(value) if value is not None else None
    if isinstance(current, str):
        return current
    return None


def wait_until(
    checker: Callable[[], Any],
    *,
    timeout_sec: int = POLL_TIMEOUT_SEC,
    interval_sec: int = POLL_INTERVAL_SEC,
    reason: str,
    status_reader: Callable[[], Any] | None = None,
    on_timeout: str = "fail",
    fail_statuses: frozenset[str] | set[str] | None = None,
) -> Any:
    """轮询直到 checker 返回真值。

    on_timeout=fail：已提交但仍等不到下一状态，记失败（爬虫/官网没回来）。
    on_timeout=skip：仅当调用方明确把「没前置」当 SETUP 时使用。
    fail_statuses：详情一旦进入这些失败态立刻 pytest.fail，不等超时。
    """
    if on_timeout not in {"fail", "skip"}:
        raise ValueError(f"on_timeout 只能是 fail 或 skip，实际 {on_timeout}")

    log = _logger()
    started = time.monotonic()
    attempt = 0
    log.info(
        "阶段2 开始轮询 reason=%s timeout=%ss interval=%ss on_timeout=%s",
        reason,
        timeout_sec,
        interval_sec,
        on_timeout,
    )
    last_status: str | None = None
    while True:
        attempt += 1
        elapsed = time.monotonic() - started
        current = status_reader() if status_reader else None
        last_status = _status_from_reader(current)
        if fail_statuses and last_status in fail_statuses:
            pytest.fail(f"订单进入失败态 {last_status}: {reason} current={current!r}")
        result = checker()
        log.info(
            "阶段2 轮询 第%s次 elapsed=%.1fs current=%s result=%s reason=%s",
            attempt,
            elapsed,
            current,
            result,
            reason,
        )
        if result:
            log.info("阶段2 轮询成功 第%s次 reason=%s result=%s", attempt, reason, result)
            return result
        if elapsed >= timeout_sec:
            message = (
                f"轮询超时（{timeout_sec}s）仍未就绪: {reason}；最后状态={last_status} current={current!r}"
            )
            log.info("阶段2 轮询超时 on_timeout=%s attempts=%s %s", on_timeout, attempt, message)
            if on_timeout == "skip":
                pytest.skip(message)
            pytest.fail(message)
        time.sleep(interval_sec)
