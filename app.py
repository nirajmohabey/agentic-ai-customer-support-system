"""Streamlit frontend for Agentic AI Customer Support System."""
import streamlit as st
import requests
import uuid
from datetime import datetime
import os

# Page configuration
st.set_page_config(
    page_title="Agentic AI Customer Support",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)

# API configuration
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")

# Initialize session state
if "session_id" not in st.session_state:
    st.session_state.session_id = None
if "conversation_history" not in st.session_state:
    st.session_state.conversation_history = []
if "metrics" not in st.session_state:
    st.session_state.metrics = None


def reset_session():
    st.session_state.session_id = None
    st.session_state.conversation_history = []
    st.session_state.ticket_key = str(uuid.uuid4())


def headers():
    return {"Authorization": "Bearer " + st.session_state.customer_token}


def send_query(query: str, session_id: str = None) -> dict:
    """Send query to API."""
    try:
        if not session_id:
            created = requests.post(f"{API_BASE_URL}/sessions", headers=headers(), timeout=10)
            created.raise_for_status()
            session_id = created.json()["session_id"]
        response = requests.post(
            f"{API_BASE_URL}/chat",
            headers=headers(),
            json={"query": query, "session_id": session_id},
            timeout=30
        )
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        return {
            "error": f"Error connecting to API: {str(e)}",
            "response": "Check your access token and start a new session if the previous one expired.",
            "session_id": session_id or "",
            "escalated": False
        }


def get_metrics() -> dict:
    """Get metrics from API."""
    try:
        response = requests.get(f"{API_BASE_URL}/metrics", timeout=10)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException:
        return None


# Sidebar
with st.sidebar:
    st.title("🤖 Agentic AI Support")
    st.markdown("---")
    
    st.text_input("Customer access token", type="password", key="customer_token", on_change=reset_session)
    with st.form("support_ticket"):
        issue = st.text_area("Describe your issue", max_chars=1024)
        if st.form_submit_button("Submit ticket") and issue.strip():
            key = st.session_state.setdefault("ticket_key", str(uuid.uuid4()))
            try:
                ticket = requests.post(
                    f"{API_BASE_URL}/tickets", json={"query": issue},
                    headers={**headers(), "Idempotency-Key": key}, timeout=10,
                )
                ticket.raise_for_status()
                st.success("Submitted " + ticket.json()["ticket_id"])
                st.session_state.ticket_key = str(uuid.uuid4())
            except requests.exceptions.RequestException:
                st.error("Ticket submission could not be confirmed. Check your token and retry.")

    # Session info
    if st.session_state.session_id:
        st.info(f"**Session ID:**\n`{st.session_state.session_id[:8]}...`")
        
        if st.button("🔄 New Session"):
            try:
                requests.delete(f"{API_BASE_URL}/sessions/{st.session_state.session_id}", headers=headers(), timeout=5)
            except requests.exceptions.RequestException:
                pass
            reset_session()
            st.rerun()
    
    st.markdown("---")
    
    # Metrics
    if st.button("📊 Refresh Metrics"):
        st.session_state.metrics = get_metrics()
    
    if st.session_state.metrics:
        st.subheader("Performance Metrics")
        
        summary = st.session_state.metrics.get("summary", {})
        
        col1, col2 = st.columns(2)
        with col1:
            st.metric("Total Queries", summary.get("total_queries", 0))
            st.metric("Escalation Rate", f"{summary.get('escalation_rate', 0):.1f}%")
        
        with col2:
            avg_conf = summary.get("average_confidence", 0.0)
            st.metric("Avg Confidence", f"{avg_conf:.1%}" if avg_conf else "N/A")
            avg_latency = summary.get("average_latency", 0.0)
            st.metric("Avg Latency", f"{avg_latency:.2f}s" if avg_latency else "N/A")
        
        # Tool usage
        tool_usage = summary.get("tool_usage", {})
        if tool_usage:
            st.subheader("Tool Usage")
            for tool, count in sorted(tool_usage.items(), key=lambda x: x[1], reverse=True):
                st.text(f"• {tool}: {count}")
    
    st.markdown("---")
    
    # Info
    st.info("""
    **Pipeline:**
    - Router (rules) → tool → memory → response formatter
    - FAQ retrieval · Account/order lookup · Policy/tickets/escalation
    """)


# Main content
st.title("🤖 Agentic AI Customer Support System")
st.markdown("An autonomous AI agent that intelligently selects tools to handle customer support.")

# Display conversation history
if st.session_state.conversation_history:
    st.markdown("### Conversation History")
    
    for i, msg in enumerate(st.session_state.conversation_history):
        role = msg["role"]
        content = msg["content"]
        metadata = msg.get("metadata", {})
        
        if role == "user":
            with st.chat_message("user"):
                st.write(content)
        else:
            with st.chat_message("assistant"):
                st.write(content)
                
                # Show metadata if available
                if metadata:
                    with st.expander("📊 Response Details"):
                        if "tool_used" in metadata:
                            st.write(f"**Tool Used:** {metadata['tool_used']}")
                        if "confidence" in metadata:
                            conf = metadata["confidence"]
                            st.write(f"**Confidence:** {conf:.1%}" if conf else "**Confidence:** N/A")
                        if "escalated" in metadata:
                            st.write(f"**Escalated:** {'Yes' if metadata['escalated'] else 'No'}")

# Chat input
if not st.session_state.customer_token:
    st.info("Enter your customer access token in the sidebar to begin.")
    st.stop()

query = st.chat_input("Ask a question...", max_chars=1024)

if query:
    # Add user message to history
    st.session_state.conversation_history.append({
        "role": "user",
        "content": query,
        "timestamp": datetime.now().isoformat()
    })
    
    # Show user message
    with st.chat_message("user"):
        st.write(query)
    
    # Process query
    with st.chat_message("assistant"):
        with st.spinner("Processing..."):
            result = send_query(query, st.session_state.session_id)
            
            # Update session ID
            if result.get("session_id"):
                st.session_state.session_id = result["session_id"]
            
            # Get response
            if "error" in result:
                st.error(result["error"])
                response_content = result.get("response", "Error occurred.")
            else:
                response_content = result.get("response", "No response received.")
                st.write(response_content)
                
                # Show details
                with st.expander("📊 Response Details"):
                    if result.get("confidence") is not None:
                        conf = result["confidence"]
                        st.write(f"**Confidence:** {conf:.1%}")
                    if result.get("tool_used"):
                        st.write(f"**Tool Used:** {result['tool_used']}")
                    if result.get("escalated"):
                        st.warning("Use the sidebar to submit a ticket for human support.")
                    if result.get("latency"):
                        st.write(f"**Response Time:** {result['latency']:.2f}s")
                    if result.get("iteration_count"):
                        st.write(f"**Iterations:** {result['iteration_count']}")
            
            # Add assistant message to history
            st.session_state.conversation_history.append({
                "role": "assistant",
                "content": response_content,
                "timestamp": datetime.now().isoformat(),
                "metadata": {
                    "confidence": result.get("confidence"),
                    "tool_used": result.get("tool_used"),
                    "escalated": result.get("escalated", False),
                    "latency": result.get("latency"),
                    "iteration_count": result.get("iteration_count", 0)
                }
            })
    
    st.session_state.conversation_history = st.session_state.conversation_history[-16:]
    st.rerun()

# Example queries
if not st.session_state.conversation_history:
    st.markdown("---")
    st.subheader("💡 Example Queries")
    
    example_queries = [
        "What is your return policy?",
        "Check order status for ORD000001",
        "I need help with my account john.doe@example.com",
        "How long does shipping take?",
        "Create a ticket for a defective product"
    ]
    
    cols = st.columns(2)
    for i, example in enumerate(example_queries):
        with cols[i % 2]:
            if st.button(f"📌 {example}", key=f"example_{i}"):
                st.session_state.example_query = example
                st.rerun()
    
    if "example_query" in st.session_state:
        query = st.session_state.example_query
        del st.session_state.example_query
        
        # Process example query
        with st.spinner("Processing example query..."):
            result = send_query(query, st.session_state.session_id)
            
            if result.get("session_id"):
                st.session_state.session_id = result["session_id"]
            
            response_content = result.get("response", "No response received.")
            
            st.session_state.conversation_history.append({
                "role": "user",
                "content": query,
                "timestamp": datetime.now().isoformat()
            })
            
            st.session_state.conversation_history.append({
                "role": "assistant",
                "content": response_content,
                "timestamp": datetime.now().isoformat(),
                "metadata": {
                    "confidence": result.get("confidence"),
                    "tool_used": result.get("tool_used"),
                    "escalated": result.get("escalated", False)
                }
            })
            
            st.rerun()

# Footer
st.markdown("---")
st.caption("FastAPI decision pipeline + optional Streamlit | explicit router → tools → response")

