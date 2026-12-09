"""M12.1: a passage sent to the answer model brings its neighbours (the weakness report's chunk-cut failures)."""

from org_intel.query.retriever import Candidate, HybridRetriever, join_passages


def test_neighbours_join_in_order_without_the_repeated_context_line_or_overlap() -> None:
    a = "MFG-005 | Lathe manual\nG105 Servo Bar Command\nI - initial push (#3101)\nJ - part length (#3100)"
    b = "MFG-005 | Lathe manual\nI - initial push (#3101)\nJ - part length (#3100)\nK - min clamping (#3102)"
    c = "MFG-005 | Lathe manual\nP - cutoff subprogram\nR - spindle orientation"
    joined = join_passages([a, b, c])
    assert joined.splitlines() == ["MFG-005 | Lathe manual", "G105 Servo Bar Command", "I - initial push (#3101)",
                                   "J - part length (#3100)", "K - min clamping (#3102)", "P - cutoff subprogram",
                                   "R - spindle orientation"]
    assert join_passages([a]) == a


class Store:
    def __init__(self) -> None:
        self.asked: list[tuple] = []

    def chunks_of(self, source, indexes, access_level):
        self.asked.append((source, tuple(indexes), access_level))
        return [{"chunk_index": i, "text": f"head\nline {i}"} for i in indexes if i in (3, 5)]


def _cand(index: int) -> Candidate:
    return Candidate(f"id{index}", f"head\nline {index}", "M.pdf", "M", "t", "", 7, "default", "internal", "hybrid",
                     rerank_score=1.0, chunk_index=index)


def test_expand_fetches_the_neighbours_at_the_passages_own_level() -> None:
    store = Store()
    out = HybridRetriever(store, None, None).expand([_cand(4), _cand(0)], 1)
    assert out[0].text == "head\nline 3\nline 4\nline 5" and out[0].page == 7 and out[0].rerank_score == 1.0
    assert out[1].text == "head\nline 0"  # nothing before the first passage, index 1 not stored here
    assert store.asked == [("M.pdf", (3, 4, 5), "internal"), ("M.pdf", (0, 1), "internal")]
    assert HybridRetriever(store, None, None).expand([_cand(4)], 0)[0].text == "head\nline 4"
