"use client";

import React, { useMemo } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { RunDetailResponse } from "@/lib/types";

interface BrutalNodeData extends Record<string, unknown> {
  index: string;
  label: string;
  status: string;
  subtitle: string;
  selected: boolean;
}

function BrutalGraphNode({ data }: NodeProps<Node<BrutalNodeData>>) {
  const isWaiting = data.status === "WAITING_APPROVAL";
  const isDone = data.status === "COMPLETED" || data.status === "APPROVED" || data.status === "DRY_RUN_BYPASS";
  const isFailed = data.status === "FAILED" || data.status === "CANCELLED";

  const bgClass = isWaiting
    ? "bg-black text-[#FF4D00]"
    : isDone
      ? "bg-white text-black"
      : isFailed
        ? "bg-black text-white"
        : "bg-[#FF4D00] text-black";

  return (
    <div
      className={`min-w-[200px] border-2 border-black p-4 font-brutal-mono ${bgClass} ${
        data.selected ? "outline outline-4 outline-black" : ""
      }`}
    >
      <Handle type="target" position={Position.Top} className="!bg-black !w-2.5 !h-2.5 !rounded-none" />
      <div className="flex items-center justify-between text-[10px] font-bold uppercase mb-1">
        <span>{data.index}</span>
        <span>{data.status}</span>
      </div>
      <div className="font-brutal-display text-xl">{data.label}</div>
      <div className="text-[10px] mt-1 opacity-80">{data.subtitle}</div>
      <Handle type="source" position={Position.Bottom} className="!bg-black !w-2.5 !h-2.5 !rounded-none" />
    </div>
  );
}

const nodeTypes = { brutalNode: BrutalGraphNode };

export function RunTraceFlow({
  run,
  selectedRole,
  onSelectRole,
}: {
  run: RunDetailResponse;
  selectedRole: string;
  onSelectRole: (role: string) => void;
}) {
  const { nodes, edges } = useMemo(() => {
    const stepFor = (role: string) => run.steps.find((s) => s.agent_role === role);
    const planner = stepFor("planner");
    const executor = stepFor("executor");
    const verifier = stepFor("verifier");
    const notifier = stepFor("notifier");

    const hitlStatus =
      run.status === "WAITING_APPROVAL"
        ? "WAITING_APPROVAL"
        : run.status === "CANCELLED"
          ? "CANCELLED"
          : notifier
            ? "APPROVED"
            : run.dry_run && run.status === "COMPLETED"
              ? "DRY_RUN_BYPASS"
              : "PENDING";

    const builtNodes: Node<BrutalNodeData>[] = [
      {
        id: "planner",
        type: "brutalNode",
        position: { x: 140, y: 20 },
        data: {
          index: "01",
          label: "PLANNER",
          status: planner ? planner.status.toUpperCase() : "PENDING",
          subtitle: planner ? `${planner.latency_ms}ms · ${planner.model_used || ""}` : "Read-only planning",
          selected: selectedRole === "planner",
        },
      },
      {
        id: "executor",
        type: "brutalNode",
        position: { x: 140, y: 150 },
        data: {
          index: "02",
          label: "EXECUTOR",
          status: executor ? executor.status.toUpperCase() : "PENDING",
          subtitle: executor ? `${executor.latency_ms}ms · ${executor.tool_calls.length} tools` : "Typed Tool Gateway",
          selected: selectedRole === "executor",
        },
      },
      {
        id: "verifier",
        type: "brutalNode",
        position: { x: 140, y: 280 },
        data: {
          index: "03",
          label: "VERIFIER",
          status: verifier ? verifier.status.toUpperCase() : "PENDING",
          subtitle: verifier ? `${verifier.latency_ms}ms · Policy Critic` : "Schema & policy gate",
          selected: selectedRole === "verifier",
        },
      },
      {
        id: "hitl_gate",
        type: "brutalNode",
        position: { x: 140, y: 410 },
        data: {
          index: "04",
          label: "HITL GATE",
          status: hitlStatus,
          subtitle: run.pending_approval ? `HASH ${run.pending_approval.payload_hash.slice(0, 10)}...` : "TOCTOU checkpoint",
          selected: selectedRole === "hitl_gate",
        },
      },
      {
        id: "notifier",
        type: "brutalNode",
        position: { x: 140, y: 540 },
        data: {
          index: "05",
          label: "NOTIFIER",
          status: notifier ? notifier.status.toUpperCase() : run.status === "CANCELLED" ? "CANCELLED" : "PENDING",
          subtitle: notifier ? `${notifier.latency_ms}ms · Dispatched` : "Slack / Jira delivery",
          selected: selectedRole === "notifier",
        },
      },
    ];

    const edgeStyle = { stroke: "#000000", strokeWidth: 2 };
    const markerEnd = { type: MarkerType.ArrowClosed, color: "#000000" };

    const builtEdges: Edge[] = [
      { id: "e1", source: "planner", target: "executor", style: edgeStyle, markerEnd },
      { id: "e2", source: "executor", target: "verifier", style: edgeStyle, markerEnd },
      { id: "e3", source: "verifier", target: "hitl_gate", style: edgeStyle, markerEnd },
      { id: "e4", source: "hitl_gate", target: "notifier", style: edgeStyle, markerEnd },
    ];

    return { nodes: builtNodes, edges: builtEdges };
  }, [run, selectedRole]);

  return (
    <div className="w-full h-[660px] bg-[#FF4D00] border-2 border-black">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodeClick={(_e, node) => onSelectRole(node.id)}
        fitView
        proOptions={{ hideAttribution: true }}
      >
        <Background color="#000000" gap={24} size={1} />
        <Controls />
      </ReactFlow>
    </div>
  );
}
