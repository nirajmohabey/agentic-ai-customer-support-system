"""Latency tracking for agent operations."""
from typing import Dict, List, Optional
from collections import defaultdict
from datetime import datetime
import statistics


class LatencyTracker:
    """Track latency metrics for tools and operations."""
    
    def __init__(self):
        """Initialize latency tracker."""
        self._latencies: Dict[str, List[float]] = defaultdict(list)
        self._timestamps: Dict[str, List[datetime]] = defaultdict(list)
    
    def record(self, operation: str, latency: float):
        """Record latency for an operation."""
        self._latencies[operation].append(latency)
        self._timestamps[operation].append(datetime.now())
        
        # Keep only last 1000 entries per operation
        if len(self._latencies[operation]) > 1000:
            self._latencies[operation] = self._latencies[operation][-1000:]
            self._timestamps[operation] = self._timestamps[operation][-1000:]
    
    def get_stats(self, operation: str) -> Dict[str, float]:
        """Get statistics for an operation."""
        latencies = self._latencies.get(operation, [])
        
        if not latencies:
            return {
                "count": 0,
                "mean": 0.0,
                "median": 0.0,
                "min": 0.0,
                "max": 0.0,
                "p95": 0.0
            }
        
        return {
            "count": len(latencies),
            "mean": statistics.mean(latencies),
            "median": statistics.median(latencies),
            "min": min(latencies),
            "max": max(latencies),
            "p95": statistics.quantiles(latencies, n=20)[18] if len(latencies) > 1 else latencies[0]
        }
    
    def get_all_stats(self) -> Dict[str, Dict[str, float]]:
        """Get statistics for all operations."""
        return {
            operation: self.get_stats(operation)
            for operation in self._latencies.keys()
        }
    
    def get_recent_latencies(self, operation: str, limit: int = 10) -> List[float]:
        """Get recent latencies for an operation."""
        return self._latencies.get(operation, [])[-limit:]
    
    def reset(self, operation: Optional[str] = None):
        """Reset latency tracking."""
        if operation:
            self._latencies[operation] = []
            self._timestamps[operation] = []
        else:
            self._latencies.clear()
            self._timestamps.clear()

