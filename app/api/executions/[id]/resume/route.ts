import { NextResponse } from "next/server";
import {
  assertDemoAuth,
  canResumeHitlApproval,
  getWorkflowExecution,
  resumeWorkflowExecution,
} from "@/lib/elastic";

export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    assertDemoAuth(request);
    const { id: executionId } = await params;
    const body = (await request.json()) as {
      approved?: boolean;
      notes?: string;
      justification?: string;
    };

    if (typeof body.approved !== "boolean") {
      return NextResponse.json({ error: "approved must be a boolean" }, { status: 400 });
    }

    const detail = await getWorkflowExecution(executionId);

    if (!canResumeHitlApproval(detail)) {
      return NextResponse.json(
        { error: "Execution is not waiting for human approval at hitl_approval" },
        { status: 409 }
      );
    }

    const input = {
      approved: body.approved,
      notes: body.notes?.trim() || undefined,
      justification:
        body.justification?.trim() ||
        (body.approved
          ? "Approved via Adaptive Networks demo UI"
          : "Rejected via Adaptive Networks demo UI"),
    };

    const result = await resumeWorkflowExecution(executionId, input);

    return NextResponse.json({
      ok: true,
      approved: input.approved,
      executionId: result.executionId,
      message: result.message,
    });
  } catch (error) {
    const status =
      error instanceof Error && error.message === "Unauthorized"
        ? 401
        : error instanceof Error && error.message.includes("(409)")
          ? 409
          : 500;
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Resume failed" },
      { status }
    );
  }
}
