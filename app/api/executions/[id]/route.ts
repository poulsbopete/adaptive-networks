import { NextResponse } from "next/server";
import { executionDeepLink, getWorkflowExecution, isExecutionWaitingForHitl } from "@/lib/elastic";

export async function GET(
  _request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const detail = await getWorkflowExecution(params.id);
    return NextResponse.json({
      id: detail.id,
      workflowId: detail.workflowId,
      status: detail.status,
      startedAt: detail.startedAt,
      finishedAt: detail.finishedAt,
      currentNodeId: detail.currentNodeId,
      error: detail.error,
      workflowName: detail.workflowDefinition?.name,
      stepExecutions: detail.stepExecutions ?? [],
      kibanaUrl: executionDeepLink(
        detail.id,
        detail.workflowId,
        detail.spaceId ?? "default"
      ),
      waitingForHuman: isExecutionWaitingForHitl(detail),
    });
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Execution not found" },
      { status: 500 }
    );
  }
}
