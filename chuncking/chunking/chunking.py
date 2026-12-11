"""Boolean selection and topic-coherent extraction, independent of file formats.

Offsets are half-open Python Unicode code-point offsets into unchanged input.
The declared tokenizer is deliberately NOT presented as Lucene equivalence.
"""
from dataclasses import asdict, dataclass
import fnmatch
import math
import re

TOKENIZER = "unicode-words-apostrophes-lower-v1"
METHOD = "boolean-topic-spans-v4"
WORD = re.compile(r"\w+(?:['’]\w+)*", re.UNICODE)
BOUNDARY = re.compile(r"[.!?;]+(?:[ \t]+|$)|\n+", re.MULTILINE)


def tokens(text):
    return [(m.group().lower(), m.start(), m.end()) for m in WORD.finditer(text)]


class BooleanQuery:
    """Nested AND/OR/NOT, quoted phrases and token wildcards (*, ?).

    Explicit operators and parentheses around mixed AND/OR are required,
    matching the project's input convention. A NOT B means A AND NOT B.
    Field queries, escaping, proximity and regex are intentionally rejected.
    """
    def __init__(self, expression):
        if not isinstance(expression, str) or not expression.strip() or len(expression) > 4096:
            raise ValueError("Query must contain 1–4096 characters")
        self.expression = expression
        lexemes = []
        position = 0
        pattern = re.compile(r'\s*("[^"\\]*"|\(|\)|[^\s()"]+)')
        while position < len(expression):
            if not expression[position:].strip():
                break
            match = pattern.match(expression, position)
            if not match:
                raise ValueError("Malformed query or unsupported escape")
            lexemes.append(match[1]); position = match.end()
        cursor = 0
        self.atoms = []

        def group(depth=0):
            nonlocal cursor
            if depth > 16:
                raise ValueError("Query nesting exceeds 16")

            def operand(negation_depth=0):
                nonlocal cursor
                if negation_depth > 16:
                    raise ValueError("Negation nesting exceeds 16")
                if cursor >= len(lexemes):
                    raise ValueError("Missing operand")
                value = lexemes[cursor]; cursor += 1
                if value == "NOT":
                    return ("NOT", operand(negation_depth + 1))
                if value == "(":
                    node = group(depth + 1)
                    if cursor >= len(lexemes) or lexemes[cursor] != ")":
                        raise ValueError("Unclosed parenthesis")
                    cursor += 1
                    return node
                if value in ("AND", "OR", ")"):
                    raise ValueError("Expected term, phrase or group")
                phrase = value.startswith('"')
                raw = value[1:-1] if phrase else value
                if phrase:
                    if not raw.strip() or any(c in raw for c in '*?\\'):
                        raise ValueError("Empty phrase or unsupported phrase wildcard/escape")
                    normalized = tuple(t[0] for t in tokens(raw))
                    if not normalized:
                        raise ValueError("Phrase contains no tokens")
                else:
                    if not re.fullmatch(r"\w+(?:['’]\w+)*(?:[\w*?]*)", raw) or raw in ("and", "or", "not"):
                        raise ValueError(f"Unsupported atom {value!r}; quote phrases and uppercase operators")
                    normalized = (raw.lower(),)
                atom = (value, normalized, phrase)
                if atom not in self.atoms:
                    self.atoms.append(atom)
                if len(self.atoms) > 128:
                    raise ValueError("Query exceeds 128 distinct atoms")
                return ("ATOM", self.atoms.index(atom))

            nodes = [operand()]
            operator = None
            while cursor < len(lexemes) and lexemes[cursor] != ")":
                op = lexemes[cursor]
                if op == "NOT":
                    op = "AND"
                else:
                    cursor += 1
                if op not in ("AND", "OR"):
                    raise ValueError("Explicit AND/OR/NOT required")
                if operator is not None and operator != op:
                    raise ValueError("Parenthesize mixed AND/OR operators")
                operator = op
                nodes.append(operand())
            return nodes[0] if operator is None else (operator, tuple(nodes))

        self.tree = group()
        if cursor != len(lexemes):
            raise ValueError("Unexpected closing parenthesis")
        self.positive = set()

        def anchored(node, negated=False):
            op, value = node
            if op == "ATOM":
                if not negated:
                    self.positive.add(value)
                return not negated
            if op == "NOT":
                return anchored(value, not negated)
            anchors = [anchored(child, negated) for child in value]
            effective = ("OR" if op == "AND" else "AND") if negated else op
            return (all if effective == "OR" else any)(anchors)

        if not anchored(self.tree):
            raise ValueError("Every selection branch must have positive evidence")

    def occurrences(self, text):
        stream = tokens(text)
        words = [token[0] for token in stream]
        result = []
        for atom, forms, phrase in self.atoms:
            spans = []
            width = len(forms)
            for i in range(len(words) - width + 1):
                matched = tuple(words[i:i+width]) == forms if phrase else fnmatch.fnmatchcase(words[i], forms[0])
                if matched:
                    spans.append((stream[i][1], stream[i+width-1][2]))
            result.append(spans)
        return result

    def evaluate(self, occurrences, start=0, end=None):
        def visit(node):
            op, value = node
            if op == "ATOM":
                return any(a >= start and (end is None or b <= end) for a, b in occurrences[value])
            if op == "NOT":
                return not visit(value)
            values = (visit(child) for child in value)
            return all(values) if op == "AND" else any(values)
        return visit(self.tree)

    def matches(self, text):
        return self.evaluate(self.occurrences(text))

    def evaluate_flattened(self, occurrences, start=0, end=None):
        """OR of all positive atoms, preserving phrases/wildcards and NOT polarity.

        The full query remains mandatory on the parent. An atom from an
        unsuccessful OR branch can still be relevant inside that selected parent.
        """
        return any(a >= start and (end is None or b <= end)
                   for index in self.positive for a, b in occurrences[index])

    def supporting_atoms(self, occurrences):
        """Positive evidence only from branches that support the parent's truth."""
        def truth(node):
            op, value = node
            if op == "ATOM": return bool(occurrences[value])
            if op == "NOT": return not truth(value)
            return (all if op == "AND" else any)(truth(child) for child in value)

        def trace(node, wanted=True):
            if truth(node) != wanted:
                return set()
            op, value = node
            if op == "ATOM": return {value} if wanted else set()
            if op == "NOT": return trace(value, not wanted)
            evidence = set()
            for child in value:
                if truth(child) == wanted:
                    evidence.update(trace(child, wanted))
            return evidence
        return trace(self.tree)


@dataclass(frozen=True)
class ChunkConfig:
    # Four intervening nonrelevant units split a passage, as in the original.
    max_irrelevant_units: int = 3
    context_units: int = 1
    matching_level: str = "flattened_boolean"
    # Backwards-compatible alias for full_boolean; use matching_level in new code.
    require_chunk_query: bool = False
    similarity_threshold: float = 0.45
    junk_phrases: tuple = ()

    def __post_init__(self):
        if self.matching_level not in ("full_boolean", "flattened_boolean"):
            raise ValueError("matching_level must be full_boolean or flattened_boolean")
        if type(self.require_chunk_query) is not bool:
            raise ValueError("require_chunk_query must be a Boolean")
        for name in ("max_irrelevant_units", "context_units"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer")
        if not isinstance(self.similarity_threshold, (int, float)) or not math.isfinite(self.similarity_threshold) or not 0 <= self.similarity_threshold <= 1:
            raise ValueError("similarity_threshold must be between zero and one")
        if not isinstance(self.junk_phrases, (tuple, list)) or any(not isinstance(p, str) or not p.strip() for p in self.junk_phrases):
            raise ValueError("junk_phrases must contain nonempty strings")

    @property
    def effective_matching_level(self):
        return "full_boolean" if self.require_chunk_query else self.matching_level


def text_units(text):
    """Sentence/semicolon/newline units; no punctuation restoration or length cap."""
    spans, start = [], 0
    for boundary in BOUNDARY.finditer(text):
        end = boundary.end()
        if text[start:end].strip():
            spans.append((start, end))
        start = end
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


def chunk_text(text, query, config=None, *, units=None, relevance_scorer=None,
               parent_selected=False):
    """Select full input using Boolean logic, then extract coherent topical spans.

    A scorer takes a list of unit texts and returns one similarity per unit.
    It may expand relevance but cannot admit a Boolean-negative parent.
    Extracted passages may lose one AND operand: local truth is always reported.
    No text rewriting, sentence deduplication, or fixed-length truncation occurs.
    parent_selected=True is an explicit caller assertion of upstream selection;
    export adapters must verify its provenance. Local parent truth is diagnostic.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if type(parent_selected) is not bool:
        raise TypeError("parent_selected must be a Boolean")
    config = config or ChunkConfig()
    query = query if isinstance(query, BooleanQuery) else BooleanQuery(query)
    occurrences = query.occurrences(text)
    parent_match = query.evaluate(occurrences)
    accepted_parent = parent_selected or parent_match
    active_atoms = query.positive if accepted_parent else set()
    result = {"parent_query_matches": parent_match, "parent_selected": accepted_parent,
              "parent_selection_authority": "upstream" if parent_selected else "local",
              "chunks": [], "rejected_chunks": [], "units": [],
              "matching_level": config.effective_matching_level,
              "method": METHOD, "tokenizer": TOKENIZER, "config": asdict(config)}
    if not accepted_parent:
        result["status"] = "parent_query_mismatch"
        return result
    spans = text_units(text) if units is None else list(units)
    previous = 0
    for start, end in spans:
        if not (type(start) is int and type(end) is int and previous <= start < end <= len(text)) or text[previous:start].strip():
            raise ValueError("Units must be ordered, nonoverlapping and cover all nonwhitespace text")
        previous = end
    if text[previous:].strip():
        raise ValueError("Units omit source text")
    values = [text[a:b] for a, b in spans]
    scores = list(relevance_scorer(values)) if relevance_scorer and values else [None] * len(spans)
    if len(scores) != len(spans) or any(s is not None and (not isinstance(s, (int, float)) or not math.isfinite(s) or not -1 <= s <= 1) for s in scores):
        raise ValueError("Scorer must return one finite cosine similarity per unit")
    for i, ((start, end), score) in enumerate(zip(spans, scores)):
        atoms = [query.atoms[j][0] for j in sorted(active_atoms)
                 if any(a < end and b > start for a, b in occurrences[j])]
        junk = any(p.lower() in text[start:end].lower() for p in config.junk_phrases)
        result["units"].append({"index": i, "start": start, "end": end,
            "positive_atoms": atoms, "similarity": score, "junk": junk,
            "relevant": not junk and (bool(atoms) or (score is not None and score >= config.similarity_threshold))})
    # Junk is a hard barrier. Long irrelevant gaps are removed except for the
    # configured context on each side, rather than assigned wholesale to clips.
    blocks, block = [], []
    for unit in result["units"]:
        if unit["junk"]:
            if block: blocks.append(block)
            block = []
        else:
            block.append(unit)
    if block: blocks.append(block)
    ranges = []
    for block in blocks:
        hits = [u["index"] for u in block if u["relevant"]]
        groups = []
        for hit in hits:
            if not groups or hit - groups[-1][-1] - 1 > config.max_irrelevant_units:
                groups.append([hit])
            else:
                groups[-1].append(hit)
        for i, group in enumerate(groups):
            left = max(block[0]["index"], group[0] - config.context_units)
            right = min(block[-1]["index"], group[-1] + config.context_units)
            # Divide context in long gaps without overlapping output spans.
            if i:
                left = max(left, (groups[i-1][-1] + group[0]) // 2 + 1)
            if i + 1 < len(groups):
                right = min(right, (group[-1] + groups[i+1][0]) // 2)
            start_reason = ('source_edge' if left == 0 else
                            'junk_barrier' if left == block[0]['index'] else
                            'irrelevant_gap' if i else 'context_padding_limit')
            end_reason = ('source_edge' if right == len(spans)-1 else
                          'junk_barrier' if right == block[-1]['index'] else
                          'irrelevant_gap' if i+1 < len(groups) else 'context_padding_limit')
            ranges.append((left, right, group[0], group[-1], start_reason, end_reason))
    for first, last, first_hit, last_hit, start_reason, end_reason in ranges:
        start, end = spans[first][0], spans[last][1]
        while start < end and text[start].isspace(): start += 1
        while end > start and text[end-1].isspace(): end -= 1
        evidence = [{"atom": query.atoms[j][0], "start": a, "end": b}
                    for j in sorted(active_atoms) for a, b in occurrences[j] if a >= start and b <= end]
        local_match = query.evaluate(occurrences, start, end)
        flattened_match = query.evaluate_flattened(occurrences, start, end)
        annotations = []
        for unit in result['units'][first:last+1]:
            if max(start, unit['start']) >= min(end, unit['end']):
                continue  # Entirely trimmed whitespace in caller-supplied units.
            lexical = bool(unit['positive_atoms'])
            semantic = unit['similarity'] is not None and unit['similarity'] >= config.similarity_threshold
            role = ('both' if lexical and semantic else 'lexical' if lexical else
                    'semantic' if semantic else 'gap_bridge' if first_hit < unit['index'] < last_hit
                    else 'surrounding_context')
            annotations.append({'unit_index': unit['index'], 'start': max(start, unit['start']),
                                'end': min(end, unit['end']), 'role': role,
                                'positive_atoms': unit['positive_atoms'], 'similarity': unit['similarity']})
        chunk = {"start": start, "end": end, "text": text[start:end],
            "unit_indices": list(range(first, last+1)), "evidence": evidence,
            "unit_annotations": annotations,
            "start_boundary_reason": start_reason, "end_boundary_reason": end_reason,
            "query_matches": local_match,
            "full_boolean_match": local_match, "flattened_boolean_match": flattened_match,
            "token_count": len(tokens(text[start:end])),
            "starts_at_source_edge": start == len(text)-len(text.lstrip()),
            "ends_at_source_edge": end == len(text.rstrip())}
        accepted = local_match if config.effective_matching_level == "full_boolean" else flattened_match
        if accepted:
            result["chunks"].append(chunk)
        else:
            result["rejected_chunks"].append({**chunk, "rejection_reason": "chunk_matching_level"})
    result["status"] = ("extracted" if result["chunks"] else
                        "no_chunks_at_matching_level" if result["rejected_chunks"] else "no_relevant_units")
    return result
