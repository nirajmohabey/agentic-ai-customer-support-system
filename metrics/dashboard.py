"""Metrics dashboard for visualizing agent performance."""
from typing import Dict, List, Optional
from datetime import datetime
from metrics.latency import LatencyTracker


class MetricsDashboard:
    """Dashboard for displaying agent metrics."""
    
    def __init__(self, latency_tracker: LatencyTracker):
        """Initialize metrics dashboard."""
        self.latency_tracker = latency_tracker
        self.confidence_history: List[float] = []
        self.tool_usage: Dict[str, int] = {}
        self.escalation_count = 0
        self.total_queries = 0
    
    def record_query(self, confidence: Optional[float] = None, tool_used: Optional[str] = None, escalated: bool = False):
        """Record a query for metrics."""
        self.total_queries += 1
        
        if escalated:
            self.escalation_count += 1
        
        if confidence is not None:
            self.confidence_history.append(confidence)
            # Keep only last 1000 entries
            if len(self.confidence_history) > 1000:
                self.confidence_history = self.confidence_history[-1000:]
        
        if tool_used:
            self.tool_usage[tool_used] = self.tool_usage.get(tool_used, 0) + 1
    
    def get_summary(self) -> Dict[str, any]:
        """Get summary of metrics."""
        import statistics
        
        avg_confidence = (
            statistics.mean(self.confidence_history)
            if self.confidence_history
            else 0.0
        )
        
        escalation_rate = (
            (self.escalation_count / self.total_queries) * 100
            if self.total_queries > 0
            else 0.0
        )
        
        latency_stats = self.latency_tracker.get_stats("total")
        
        return {
            "total_queries": self.total_queries,
            "escalation_count": self.escalation_count,
            "escalation_rate": escalation_rate,
            "average_confidence": avg_confidence,
            "tool_usage": self.tool_usage.copy(),
            "average_latency": latency_stats.get("mean", 0.0),
            "p95_latency": latency_stats.get("p95", 0.0)
        }
    
    def get_tool_stats(self) -> Dict[str, Dict[str, float]]:
        """Get statistics for each tool."""
        return self.latency_tracker.get_all_stats()
    
    def reset(self):
        """Reset all metrics."""
        self.confidence_history.clear()
        self.tool_usage.clear()
        self.escalation_count = 0
        self.total_queries = 0
        self.latency_tracker.reset()

