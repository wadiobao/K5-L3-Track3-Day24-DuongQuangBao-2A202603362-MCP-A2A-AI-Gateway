from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .resilience import ResilientGateway
from .trace import TraceWriter


def _money(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _base_output(
    case_id: str,
    issue: str,
    status: str,
    confidence: float,
    cause: str,
    refs: list[str],
    responsible: list[dict[str, Any]],
    refund_lines: list[dict[str, Any]],
    actions: list[str],
    entities: dict[str, list[str]],
    conflicts: list[dict[str, Any]],
) -> dict[str, Any]:
    recommended = sum((_money(line["amount_brl"]) for line in refund_lines), Decimal("0.00"))
    entities = {name: list(dict.fromkeys(values)) for name, values in entities.items()}
    return {
        "schema_version": "day24-l3a-output-v2",
        "case_id": case_id,
        "assessment": {
            "primary_issue": issue,
            "case_status": status,
            "confidence": round(confidence, 2),
        },
        "affected_entities": entities,
        "root_cause_analysis": {
            "ranked_causes": [{"cause_code": cause, "rank": 1}],
            "responsible_parties": responsible,
        },
        "evidence_refs": list(dict.fromkeys(refs)),
        "data_conflicts": conflicts,
        "financial_resolution": {
            "currency": "BRL",
            "recommended_refund_brl": float(recommended),
            "refund_lines": refund_lines,
        },
        "resolution_actions": actions,
    }


async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
) -> dict[str, Any]:
    cid = case["case_id"]
    order_id = case["referenced_order_ids"][0] if case["referenced_order_ids"] else None
    message = str(case.get("customer_message", "")).lower()
    refs: list[str] = []
    order_ids: list[str] = []
    item_ids: list[str] = []
    seller_ids: list[str] = []
    payment_refs: list[str] = []
    shipment_ids: list[str] = []
    conflicts: list[dict[str, Any]] = []

    def assign(agent: str, code: str) -> None:
        trace.emit(
            case_id=cid,
            event_type="task_assigned",
            actor="coordinator",
            target=agent,
            decision_code=code,
        )

    def consumed(agent: str, tool: str, evidence: dict[str, Any]) -> None:
        ref = evidence["evidence_ref"]
        if ref not in refs:
            refs.append(ref)
        trace.emit(
            case_id=cid,
            event_type="tool_result_consumed",
            actor=agent,
            tool_name=tool,
            evidence_refs=[ref],
        )

    def handoff(agent: str, code: str) -> None:
        trace.emit(
            case_id=cid, event_type="handoff", actor=agent, target="coordinator", decision_code=code
        )

    def line(reason: str, amount: Decimal, entity_id: str | None) -> dict[str, Any]:
        amount = _money(amount)
        return {
            "reason_code": reason,
            "amount_brl": float(amount),
            "entity_id": entity_id,
        }

    entities = {
        "order_ids": order_ids,
        "item_ids": item_ids,
        "seller_ids": seller_ids,
        "payment_references": payment_refs,
        "shipment_ids": shipment_ids,
    }

    def insufficient(cause: str) -> dict[str, Any]:
        return _base_output(
            cid,
            "insufficient_evidence",
            "needs_investigation",
            0.2,
            cause,
            refs,
            [{"party_type": "unknown", "party_id": None}],
            [],
            ["ESCALATE_TO_MANUAL_REVIEW"],
            entities,
            conflicts,
        )

    if not order_id:
        assign("order-agent", "LOOKUP_ORDER")
        output = insufficient("ORDER_ID_MISSING")
        trace.emit(
            case_id=cid,
            event_type="verification_completed",
            actor="verifier",
            decision_code="PASS_INSUFFICIENT_EVIDENCE",
        )
        return output

    assign("order-agent", "LOOKUP_ORDER")
    order_ev = await gateway.call("get_order", case_id=cid, order_id=order_id)
    consumed("order-agent", "get_order", order_ev)
    order = order_ev["data"]
    if not order.get("found", True):
        order_ids.append(order_id)
        handoff("order-agent", "ORDER_NOT_FOUND")
        output = insufficient("ORDER_NOT_FOUND")
        trace.emit(
            case_id=cid,
            event_type="verification_completed",
            actor="verifier",
            decision_code="PASS_INSUFFICIENT_EVIDENCE",
            evidence_refs=refs,
        )
        return output
    order_ids.append(order_id)

    items_ev = await gateway.call("get_order_items", case_id=cid, order_id=order_id)
    consumed("order-agent", "get_order_items", items_ev)
    items = items_ev["data"].get("items", [])
    for item in items:
        if item.get("item_id"):
            item_ids.append(str(item["item_id"]))
        if item.get("seller_id"):
            seller_ids.append(str(item["seller_id"]))
    handoff("order-agent", "ORDER_FOUND")

    assign("payment-agent", "CHECK_PAYMENTS")
    payments_ev = await gateway.call("get_payments", case_id=cid, order_id=order_id)
    consumed("payment-agent", "get_payments", payments_ev)
    payments = payments_ev["data"].get("payments", [])
    for payment in payments:
        if payment.get("payment_reference"):
            payment_refs.append(str(payment["payment_reference"]))
    handoff("payment-agent", "PAYMENTS_CHECKED")

    shipment: dict[str, Any] = {}
    if order.get("order_status") == "delivered" or "late" in message or "arrived" in message:
        assign("shipment-agent", "CHECK_SHIPMENT")
        shipment_ev = await gateway.call("get_shipment", case_id=cid, order_id=order_id)
        consumed("shipment-agent", "get_shipment", shipment_ev)
        shipment = shipment_ev["data"]
        if shipment.get("shipment_id"):
            shipment_ids.append(str(shipment["shipment_id"]))
        handoff("shipment-agent", "SHIPMENT_CHECKED")

    refunds: list[dict[str, Any]] = []
    if order.get("order_status") == "canceled" or "refund" in message:
        assign("refund-agent", "CHECK_REFUNDS")
        refunds_ev = await gateway.call("get_refunds", case_id=cid, order_id=order_id)
        consumed("refund-agent", "get_refunds", refunds_ev)
        refunds = refunds_ev["data"].get("refunds", [])
        handoff("refund-agent", "REFUNDS_CHECKED")

    captured = [p for p in payments if str(p.get("status", "")).lower() == "captured"]
    captured_total = sum((_money(p.get("payment_value")) for p in captured), Decimal("0.00"))
    goods_total = sum((_money(i.get("price")) for i in items), Decimal("0.00"))
    freight_total = sum((_money(i.get("freight_value")) for i in items), Decimal("0.00"))

    if shipment:
        pairs = (
            (
                "delivered_at",
                order.get("order_delivered_customer_date"),
                shipment.get("delivered_at"),
            ),
            (
                "estimated_delivery_date",
                order.get("order_estimated_delivery_date"),
                shipment.get("estimated_delivery_date"),
            ),
        )
        for field_name, order_value, shipment_value in pairs:
            if order_value and shipment_value and str(order_value) != str(shipment_value):
                assign("policy-agent", "RESOLVE_DATA_SOURCE")
                policy_ev = await gateway.call("get_policy", case_id=cid, topic="data_sources")
                consumed("policy-agent", "get_policy", policy_ev)
                handoff("policy-agent", "DATA_SOURCE_POLICY_APPLIED")
                conflicts.append(
                    {
                        "field": field_name,
                        "sources": ["order", "shipment"],
                        "selected_source": "shipment",
                        "resolution_code": "SHIPMENT_TRACKING_AUTHORITATIVE",
                    }
                )
                break

    issue = "insufficient_evidence"
    status = "needs_investigation"
    confidence = 0.2
    cause = "INSUFFICIENT_EVIDENCE"
    responsible = [{"party_type": "unknown", "party_id": None}]
    refund_lines: list[dict[str, Any]] = []
    actions = ["ESCALATE_TO_MANUAL_REVIEW"]
    policy_topic: str | None = None

    refund_statuses = [str(r.get("status", "")).lower() for r in refunds]
    if refunds and "failed" in refund_statuses:
        failed = next(r for r in refunds if str(r.get("status", "")).lower() == "failed")
        issue, status, confidence = "refund_failed", "action_required", 0.95
        cause = "REFUND_FAILED_BY_PAYMENT_PROVIDER"
        responsible = [{"party_type": "payment_provider", "party_id": None}]
        refund_lines = [
            line("REISSUE_REFUND", _money(failed.get("amount")), failed.get("refund_id"))
        ]
        actions, policy_topic = ["REISSUE_REFUND", "NOTIFY_CUSTOMER"], "refund_sla"
    elif refunds and "pending" in refund_statuses:
        issue, status, confidence = "refund_pending", "no_action", 0.95
        cause = "REFUND_PROCESSING_WITHIN_SLA"
        responsible = [{"party_type": "payment_provider", "party_id": None}]
        actions, policy_topic = ["WAIT_FOR_REFUND_SLA", "NOTIFY_CUSTOMER"], "refund_sla"
    else:
        order_status = str(order.get("order_status", "")).lower()
        if order_status == "canceled" and captured_total > 0:
            issue, status, confidence = "canceled_order_paid", "action_required", 0.98
            cause = "CANCELED_ORDER_STILL_CAPTURED"
            responsible = [{"party_type": "platform", "party_id": None}]
            refund_lines = [line("CANCELED_ORDER_CAPTURE", captured_total, order_id)]
            actions, policy_topic = ["REFUND_CAPTURED_AMOUNT", "NOTIFY_CUSTOMER"], "refund"
        elif order_status == "unavailable" or (not items and captured_total > 0):
            issue, status, confidence = "unavailable_order_paid", "action_required", 0.97
            cause = "UNAVAILABLE_ITEM_STILL_CAPTURED"
            responsible = [{"party_type": "seller", "party_id": None}]
            refund_lines = [line("UNAVAILABLE_ITEM_CAPTURE", captured_total, order_id)]
            actions, policy_topic = ["REFUND_CAPTURED_AMOUNT", "NOTIFY_CUSTOMER"], "refund"
        elif captured and (
            len(captured) >= 2
            or "charged more" in message
            or "does not match" in message
            or "amount taken" in message
            or "wrong with the payment" in message
        ):
            groups: dict[tuple[Any, Decimal], list[dict[str, Any]]] = {}
            for payment in captured:
                key = (payment.get("authorization_id"), _money(payment.get("payment_value")))
                groups.setdefault(key, []).append(payment)
            duplicate_groups = [group for group in groups.values() if len(group) >= 2]
            if duplicate_groups:
                issue, status, confidence = "duplicate_charge", "action_required", 0.99
                cause = "DUPLICATE_CAPTURE"
                responsible = [{"party_type": "payment_provider", "party_id": None}]
                for group in duplicate_groups:
                    amount = _money(group[0].get("payment_value"))
                    for extra in group[1:]:
                        refund_lines.append(
                            line("DUPLICATE_CAPTURE", amount, extra.get("payment_reference"))
                        )
                actions, policy_topic = ["REFUND_DUPLICATE_CAPTURE", "NOTIFY_CUSTOMER"], "payments"
            else:
                expected = goods_total + freight_total
                if captured_total > expected:
                    issue, status, confidence = "payment_mismatch", "action_required", 0.98
                    cause = "CAPTURE_EXCEEDS_ORDER_TOTAL"
                    responsible = [{"party_type": "payment_provider", "party_id": None}]
                    refund_lines = [line("OVERCHARGE", captured_total - expected, order_id)]
                    actions, policy_topic = ["REFUND_OVERCHARGE", "NOTIFY_CUSTOMER"], "payments"
                elif len(captured) >= 2 and captured_total == expected:
                    issue, status, confidence = "valid_split_payment", "no_action", 0.96
                    cause = "VALID_SPLIT_PAYMENT"
                    responsible = [{"party_type": "customer", "party_id": None}]
                    actions, policy_topic = ["NO_ACTION"], "payments"
                else:
                    issue, status, confidence = "payment_mismatch", "action_required", 0.75
                    cause = "CAPTURE_TOTAL_DOES_NOT_MATCH_ORDER_TOTAL"
                    responsible = [{"party_type": "payment_provider", "party_id": None}]
                    refund_lines = [line("PAYMENT_DIFFERENCE", expected - captured_total, order_id)]
                    actions, policy_topic = ["ESCALATE_TO_MANUAL_REVIEW"], "payments"
        elif shipment and shipment.get("found", True):
            delivered = _parse_datetime(shipment.get("delivered_at"))
            estimated = _parse_datetime(shipment.get("estimated_delivery_date"))
            if delivered and estimated and delivered.date() > estimated.date():
                handed = _parse_datetime(shipment.get("handed_to_carrier_at"))
                limits = [_parse_datetime(i.get("shipping_limit_date")) for i in items]
                limits = [limit for limit in limits if limit is not None]
                latest_limit = max(limits) if limits else None
                seller_late = bool(handed and latest_limit and handed > latest_limit)
                if seller_late:
                    issue, status, confidence = "late_delivery_seller", "action_required", 0.97
                    cause = "SELLER_HANDED_ORDER_AFTER_SHIPPING_LIMIT"
                    responsible = [
                        {"party_type": "seller", "party_id": seller_id} for seller_id in seller_ids
                    ] or [{"party_type": "seller", "party_id": None}]
                else:
                    issue, status, confidence = "late_delivery_logistics", "action_required", 0.97
                    cause = "LOGISTICS_DELAYED_AFTER_ON_TIME_HANDOFF"
                    responsible = [
                        {"party_type": "logistics_provider", "party_id": shipment.get("carrier_id")}
                    ]
                refund_lines = (
                    [line("LATE_DELIVERY_FREIGHT", freight_total, order_id)]
                    if freight_total > 0
                    else []
                )
                actions, policy_topic = ["REFUND_SHIPPING_FEE", "NOTIFY_CUSTOMER"], "late_delivery"
            elif "never received" in message or "never heard" in message:
                if delivered:
                    issue, status, confidence = "unsupported_claim", "no_action", 0.96
                    cause = "CLAIM_CONTRADICTED_BY_DELIVERY_EVIDENCE"
                    responsible = [{"party_type": "customer", "party_id": None}]
                    actions, policy_topic = ["NO_ACTION"], "late_delivery"
                else:
                    issue, status, confidence = "insufficient_evidence", "needs_investigation", 0.4
                    cause = "DELIVERY_STATUS_UNCONFIRMED"
                    actions = ["ESCALATE_TO_MANUAL_REVIEW"]
            elif (
                ("late" in message or "week" in message or "shipping" in message)
                and delivered
                and estimated
                and delivered.date() <= estimated.date()
            ):
                issue, status, confidence = "unsupported_claim", "no_action", 0.96
                cause = "CLAIM_CONTRADICTED_BY_DELIVERY_EVIDENCE"
                responsible = [{"party_type": "customer", "party_id": None}]
                actions, policy_topic = ["NO_ACTION"], "late_delivery"
        elif (
            ("never received" in message or "never heard" in message)
            and shipment
            and shipment.get("found", True)
            and shipment.get("delivered_at")
        ):
            issue, status, confidence = "unsupported_claim", "no_action", 0.96
            cause = "CLAIM_CONTRADICTED_BY_DELIVERY_EVIDENCE"
            responsible = [{"party_type": "customer", "party_id": None}]
            actions, policy_topic = ["NO_ACTION"], "late_delivery"

    if policy_topic:
        assign("policy-agent", "APPLY_POLICY")
        policy_ev = await gateway.call("get_policy", case_id=cid, topic=policy_topic)
        consumed("policy-agent", "get_policy", policy_ev)
        handoff("policy-agent", "POLICY_APPLIED")

    if status == "no_action" or issue == "insufficient_evidence":
        refund_lines = []

    output = _base_output(
        cid,
        issue,
        status,
        confidence,
        cause,
        refs,
        responsible,
        refund_lines,
        actions,
        entities,
        conflicts,
    )

    lines_total = sum((_money(line["amount_brl"]) for line in refund_lines), Decimal("0.00"))
    recommended = _money(output["financial_resolution"]["recommended_refund_brl"])
    verifier_ok = recommended == lines_total
    if status == "no_action" and refund_lines:
        verifier_ok = False
    if issue == "insufficient_evidence" and confidence >= 0.5:
        verifier_ok = False
    if not refs:
        verifier_ok = False
    trace.emit(
        case_id=cid,
        event_type="verification_completed",
        actor="verifier",
        decision_code="PASS" if verifier_ok else "DOWNGRADED_INSUFFICIENT_EVIDENCE",
        evidence_refs=refs,
    )
    if not verifier_ok:
        output = insufficient("VERIFIER_INVARIANT_FAILED")
        trace.emit(
            case_id=cid,
            event_type="verification_completed",
            actor="verifier",
            decision_code="DOWNGRADED_INSUFFICIENT_EVIDENCE",
            evidence_refs=refs,
        )
    return output
