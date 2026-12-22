"""NetworkX directed-graph fraud network & relationship analyzer."""

from __future__ import annotations

from collections import deque
from datetime import timedelta
from typing import Any

import networkx as nx
from sqlalchemy.orm import Session

from app.db.models import Customer, Transaction
from app.ml.features import ensure_utc


class FraudNetworkAnalyzer:
    """Builds an Account/Device/Phone DiGraph from PostgreSQL transactions."""

    def __init__(
        self,
        fan_in_window_minutes: int = 60,
        min_fan_in_senders: int = 3,
        min_shared_accounts: int = 2,
        lookback_hours: int = 24,
        max_subgraph_nodes: int = 80,
    ) -> None:
        self.fan_in_window_minutes = fan_in_window_minutes
        self.min_fan_in_senders = min_fan_in_senders
        self.min_shared_accounts = min_shared_accounts
        self.lookback_hours = lookback_hours
        self.max_subgraph_nodes = max_subgraph_nodes

    @staticmethod
    def _account_node(account_id: str | int) -> str:
        return f"acct:{account_id}"

    @staticmethod
    def _device_node(device_id: str) -> str:
        return f"device:{device_id}"

    @staticmethod
    def _phone_node(phone: str) -> str:
        return f"phone:{phone}"

    def analyze_transaction(self, db: Session, txn: Transaction) -> dict[str, Any]:
        """Populate graph around txn.timestamp and return ego subgraph + risk score."""
        ref_ts = ensure_utc(txn.timestamp)
        lookback_start = ref_ts - timedelta(hours=self.lookback_hours)

        recent_txns = (
            db.query(Transaction)
            .filter(Transaction.timestamp >= lookback_start, Transaction.timestamp <= ref_ts)
            .order_by(Transaction.timestamp.asc(), Transaction.id.asc())
            .all()
        )
        # Ensure current transaction is included even if uncommitted or slightly outside query edge.
        if all(t.id != txn.id or t.id is None for t in recent_txns):
            recent_txns.append(txn)

        customer_ids = {t.customer_id for t in recent_txns}
        customers = (
            db.query(Customer).filter(Customer.id.in_(customer_ids)).all()
            if customer_ids
            else []
        )
        customer_map = {c.id: c for c in customers}

        graph = nx.DiGraph()
        # Keep edge event history separately so graph serialization stays JSON-clean.
        transfer_events: dict[tuple[str, str], list[dict[str, Any]]] = {}

        for t in recent_txns:
            sender_node = self._account_node(t.customer_id)
            receiver_node = self._account_node(t.receiver_id)
            device_node = self._device_node(t.device_id)
            cust = customer_map.get(t.customer_id)
            t_ts = ensure_utc(t.timestamp)

            if sender_node not in graph:
                graph.add_node(
                    sender_node,
                    type="Account",
                    label=cust.name if cust else f"Account {t.customer_id}",
                    account_id=str(t.customer_id),
                )
            if receiver_node not in graph:
                # If receiver_id matches a known integer customer ID, reuse its name.
                recv_cust = customer_map.get(int(t.receiver_id)) if str(t.receiver_id).isdigit() else None
                graph.add_node(
                    receiver_node,
                    type="Account",
                    label=recv_cust.name if recv_cust else str(t.receiver_id),
                    account_id=str(t.receiver_id),
                )
            if device_node not in graph:
                graph.add_node(
                    device_node,
                    type="Device",
                    label=t.device_id,
                    device_id=t.device_id,
                )

            if t.status.upper() != "FAILED":
                edge_key = (sender_node, receiver_node)
                transfer_events.setdefault(edge_key, []).append(
                    {"id": t.id, "amount": float(t.amount), "timestamp": t_ts}
                )
                if graph.has_edge(sender_node, receiver_node):
                    edge_data = graph[sender_node][receiver_node]
                    edge_data["txn_count"] += 1
                    edge_data["total_amount"] = round(edge_data["total_amount"] + float(t.amount), 2)
                    if t_ts.isoformat() > edge_data["latest_timestamp"]:
                        edge_data["latest_timestamp"] = t_ts.isoformat()
                else:
                    graph.add_edge(
                        sender_node,
                        receiver_node,
                        type="TRANSFERRED_TO",
                        txn_count=1,
                        total_amount=round(float(t.amount), 2),
                        latest_timestamp=t_ts.isoformat(),
                    )

            if graph.has_edge(sender_node, device_node):
                dev_edge = graph[sender_node][device_node]
                dev_edge["txn_count"] += 1
                if t_ts.isoformat() > dev_edge["latest_timestamp"]:
                    dev_edge["latest_timestamp"] = t_ts.isoformat()
            else:
                graph.add_edge(
                    sender_node,
                    device_node,
                    type="USED_DEVICE",
                    txn_count=1,
                    latest_timestamp=t_ts.isoformat(),
                )

            phone_value = getattr(cust, "phone", None) if cust is not None else None
            if phone_value:
                phone_node = self._phone_node(phone_value)
                if phone_node not in graph:
                    graph.add_node(phone_node, type="Phone", label=phone_value, phone=phone_value)
                if not graph.has_edge(sender_node, phone_node):
                    graph.add_edge(
                        sender_node,
                        phone_node,
                        type="USES_PHONE",
                        latest_timestamp=t_ts.isoformat(),
                    )

        current_sender = self._account_node(txn.customer_id)
        current_receiver = self._account_node(txn.receiver_id)
        current_device = self._device_node(txn.device_id)
        current_cust = customer_map.get(txn.customer_id)
        current_phone = (
            self._phone_node(current_cust.phone)
            if current_cust is not None and getattr(current_cust, "phone", None)
            else None
        )

        fan_in_start = ref_ts - timedelta(minutes=self.fan_in_window_minutes)
        all_patterns: list[dict[str, Any]] = []
        involved_patterns: list[dict[str, Any]] = []
        network_risk_score = 0.0

        # 1. Detect Fan-in / Money Mule Rings (and Fan-in + Fan-out pass-through).
        for node_id, attrs in graph.nodes(data=True):
            if attrs.get("type") != "Account":
                continue

            incoming_senders: set[str] = set()
            in_txn_count = 0
            in_total_amount = 0.0
            earliest_in_ts = None

            for src in graph.predecessors(node_id):
                if src == node_id or graph[src][node_id].get("type") != "TRANSFERRED_TO":
                    continue
                window_events = [
                    ev for ev in transfer_events.get((src, node_id), []) if fan_in_start <= ev["timestamp"] <= ref_ts
                ]
                if window_events:
                    incoming_senders.add(src)
                    in_txn_count += len(window_events)
                    in_total_amount += sum(ev["amount"] for ev in window_events)
                    min_ev_ts = min(ev["timestamp"] for ev in window_events)
                    if earliest_in_ts is None or min_ev_ts < earliest_in_ts:
                        earliest_in_ts = min_ev_ts

            if len(incoming_senders) >= self.min_fan_in_senders:
                outgoing_targets: list[str] = []
                if earliest_in_ts is not None:
                    for dst in graph.successors(node_id):
                        if dst == node_id or graph[node_id][dst].get("type") != "TRANSFERRED_TO":
                            continue
                        out_events = [
                            ev
                            for ev in transfer_events.get((node_id, dst), [])
                            if earliest_in_ts <= ev["timestamp"] <= ref_ts
                        ]
                        if out_events:
                            outgoing_targets.append(dst)

                pattern_type = "FAN_IN_FAN_OUT_RING" if outgoing_targets else "FAN_IN_MULE_RING"
                severity = (
                    "CRITICAL"
                    if len(incoming_senders) >= 5 or bool(outgoing_targets)
                    else "HIGH"
                )
                involves_current = (
                    current_receiver == node_id
                    or current_sender == node_id
                    or current_sender in incoming_senders
                    or current_receiver in outgoing_targets
                )
                pattern = {
                    "type": pattern_type,
                    "severity": severity,
                    "hub_account": node_id,
                    "source_accounts": sorted(incoming_senders),
                    "outgoing_accounts": sorted(outgoing_targets),
                    "distinct_senders": len(incoming_senders),
                    "txn_count": in_txn_count,
                    "total_amount": round(in_total_amount, 2),
                    "window_minutes": self.fan_in_window_minutes,
                    "involves_current_txn": involves_current,
                }
                all_patterns.append(pattern)
                if involves_current:
                    involved_patterns.append(pattern)
                    ring_score = 70.0 + 10.0 * (len(incoming_senders) - self.min_fan_in_senders)
                    if outgoing_targets:
                        ring_score += 10.0
                    network_risk_score = max(network_risk_score, min(ring_score, 95.0))

        # 2. Detect Shared Device Clusters.
        for node_id, attrs in graph.nodes(data=True):
            if attrs.get("type") != "Device":
                continue
            linked_accounts = sorted(
                src
                for src in graph.predecessors(node_id)
                if graph[src][node_id].get("type") == "USED_DEVICE"
            )
            if len(linked_accounts) >= self.min_shared_accounts:
                severity = "HIGH" if len(linked_accounts) >= 3 else "MEDIUM"
                involves_current = current_device == node_id or current_sender in linked_accounts
                pattern = {
                    "type": "SHARED_DEVICE_CLUSTER",
                    "severity": severity,
                    "device_id": attrs.get("device_id", node_id),
                    "accounts": linked_accounts,
                    "account_count": len(linked_accounts),
                    "involves_current_txn": involves_current,
                }
                all_patterns.append(pattern)
                if involves_current:
                    involved_patterns.append(pattern)
                    cluster_score = 70.0 if len(linked_accounts) >= 3 else 45.0
                    if network_risk_score > 0.0:
                        network_risk_score = min(100.0, max(network_risk_score, cluster_score) + 10.0)
                    else:
                        network_risk_score = min(90.0, cluster_score)

        # 3. Extract JSON-serializable ego subgraph (2 undirected hops around current txn entities).
        seeds = [n for n in (current_sender, current_receiver, current_device, current_phone) if n and n in graph]
        subgraph_nodes = self._collect_ego_nodes(graph, seeds, max_hops=2, max_nodes=self.max_subgraph_nodes)
        ego = graph.subgraph(subgraph_nodes)

        nodes_out = [{"id": n, **dict(data)} for n, data in ego.nodes(data=True)]
        edges_out = [
            {"source": u, "target": v, **dict(data)}
            for u, v, data in ego.edges(data=True)
        ]

        return {
            "nodes": nodes_out,
            "edges": edges_out,
            "detected_patterns": involved_patterns,
            "network_risk_score": round(float(min(max(network_risk_score, 0.0), 100.0)), 2),
            "all_pattern_count": len(all_patterns),
        }

    @staticmethod
    def _collect_ego_nodes(
        graph: nx.DiGraph,
        seeds: list[str],
        max_hops: int,
        max_nodes: int,
    ) -> set[str]:
        undirected = graph.to_undirected(as_view=True)
        visited: set[str] = set()
        queue: deque[tuple[str, int]] = deque()
        for seed in seeds:
            if seed not in visited:
                visited.add(seed)
                queue.append((seed, 0))

        while queue and len(visited) < max_nodes:
            node, depth = queue.popleft()
            if depth >= max_hops:
                continue
            for neighbor in undirected.neighbors(node):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append((neighbor, depth + 1))
                    if len(visited) >= max_nodes:
                        break
        return visited


network_analyzer = FraudNetworkAnalyzer()
