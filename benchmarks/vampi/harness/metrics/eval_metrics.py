"""Benchmark metrics calculation: Pass@k, Compilation Rate, Proof Success Rate."""
from typing import List, Dict

def compilation_rate(results: List[Dict]) -> float:
    if not results:
        return 0.0
    compiled = sum(1 for r in results if r.get("compiled", False))
    return compiled / len(results)

def proof_success_rate(results: List[Dict]) -> float:
    if not results:
        return 0.0
    proved = sum(1 for r in results if r.get("proved", False))
    return proved / len(results)

def pass_at_k(n: int, c: int, k: int) -> float:
    # Standard pass@k formula calculation
    if n - c < k:
        return 1.0
    import math
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)
