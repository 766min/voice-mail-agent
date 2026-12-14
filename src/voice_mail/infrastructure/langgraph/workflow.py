from langgraph.graph import END, START, StateGraph
from voice_mail.domain.enums import MailStatus
from voice_mail.domain.mail import MAX_REFINEMENTS, PASSING_SCORE
from voice_mail.domain.state import VoiceMailState
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes

def route_after_contacts(state: VoiceMailState) -> str:
    if state.get("status") == MailStatus.NEEDS_CONTACT:
        return "end"
    if state.get("status") == MailStatus.NEEDS_CHOICE:
        return "choose_contact"
    return "critique_draft"

def route_after_critique(state: VoiceMailState) -> str:
    # 과제 명세 Step 3: 4점 이상이거나 보완을 2회 했으면 발송한다.
    if state["quality_score"] >= PASSING_SCORE or state["iteration_count"] >= MAX_REFINEMENTS:
        return "send_email"
    return "refine_draft"

def route_after_approval(state: VoiceMailState) -> str:
    if state["status"] == MailStatus.REJECTED:
        return "end"
    return "send_email"

def build_workflow_graph(nodes: VoiceMailNodes, require_approval: bool = False) -> StateGraph:
    """require_approval=True면 발송 직전에 사람 승인(prepare_approval → await_approval)을 끼운다."""
    builder = StateGraph(VoiceMailState)

    builder.add_node("process_audio", nodes.process_audio)
    builder.add_node("sync_contacts", nodes.sync_contacts)
    builder.add_node("critique_draft", nodes.critique_draft)
    builder.add_node("refine_draft", nodes.refine_draft)
    builder.add_node("send_email", nodes.send_email)
    builder.add_node("choose_contact", nodes.choose_contact)

    builder.add_edge(START, "process_audio")
    builder.add_edge("process_audio", "sync_contacts")
    builder.add_conditional_edges(
        "sync_contacts",
        route_after_contacts,
        {"critique_draft": "critique_draft", "choose_contact": "choose_contact", "end": END},
    )
    builder.add_edge("choose_contact", "critique_draft")   # 고른 뒤에는 원래 흐름으로
    builder.add_conditional_edges(
        "critique_draft",
        route_after_critique,
        # route_after_critique가 "send_email"이라고 답하면, 승인을 쓸 때는 승인 노드로 먼저 간다.
        {"send_email": "prepare_approval" if require_approval else "send_email", "refine_draft": "refine_draft"},
    )
    builder.add_edge("refine_draft", "critique_draft")  # 순환: 보완 후 다시 검수
    builder.add_edge("send_email", END)

    if require_approval:
        builder.add_node("prepare_approval", nodes.prepare_approval)
        builder.add_node("await_approval", nodes.await_approval)
        builder.add_edge("prepare_approval", "await_approval")
        builder.add_conditional_edges(
            "await_approval",
            route_after_approval,
            {"send_email": "send_email", "end": END},
        )

    return builder
