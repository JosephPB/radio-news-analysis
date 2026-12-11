"""Validate the supported raw dialect; OpenSearch remains the query evaluator."""
from dataclasses import dataclass
import re


@dataclass
class Token:
    kind: str
    text: str


def lex(text):
    tokens, index = [], 0
    while index < len(text):
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char in "()":
            tokens.append(Token(char,char)); index += 1; continue
        if char == '"':
            start = index; index += 1
            value = ""
            while index < len(text) and text[index] != '"':
                if text[index] == "\\":
                    index += 1
                    if index >= len(text):raise ValueError("Dangling phrase escape")
                elif text[index] in "*?":
                    raise ValueError("Wildcards inside phrases are unsupported")
                value += text[index]; index += 1
            if index >= len(text):raise ValueError("Unclosed quote")
            if not value.strip():raise ValueError("Empty phrase")
            tokens.append(Token("ATOM",text[start:index+1]));index += 1;continue
        value, escaped = "", False
        while index < len(text) and not text[index].isspace() and text[index] not in '()"':
            char = text[index]
            if char == "\\":
                if index+1 == len(text):raise ValueError("Dangling escape")
                value += text[index:index+2];index += 2;escaped = True;continue
            if char in ":/[]{}~^+-!&|<>=":
                raise ValueError(f"Unsupported unescaped query syntax {char!r}")
            value += char;index += 1
        if not value:raise ValueError("Expected a term")
        tokens.append(Token(value if not escaped and value in ("AND","OR","NOT") else "ATOM",value))
    return tokens


def validate_query(text, policy):
    limits = policy["limits"]
    if not text.strip() or len(text) > limits["max_query_characters"]:
        raise ValueError("Query is empty or exceeds the character limit")
    tokens = lex(text)
    position, leaves = 0, []
    def group(depth=0):
        nonlocal position
        if depth > limits["max_nesting"]:raise ValueError("Query nesting limit exceeded")
        children, operators = [], set()
        def atom():
            nonlocal position
            negative = position < len(tokens) and tokens[position].kind == "NOT"
            if negative:position += 1
            if position >= len(tokens):raise ValueError("Missing operand")
            token=tokens[position];position += 1
            if token.kind == "(":
                node=group(depth+1)
                if position>=len(tokens) or tokens[position].kind!=")":raise ValueError("Unclosed parenthesis")
                position += 1
            elif token.kind == "ATOM":
                leaves.append(token.text)
                node=("ATOM",token.text)
            else:raise ValueError("Expected term, phrase, or parenthesized expression")
            return ("NOT",node) if negative else node
        children.append(atom())
        while position<len(tokens) and tokens[position].kind!=")":
            token=tokens[position];position += 1
            operator = token.kind
            if operator == "NOT":
                # Lucene's explicit exclusion shorthand: A NOT B == A AND NOT B
                # under the configured AND default. Keep raw query unchanged.
                position -= 1
                operator = "AND"
            if operator not in ("AND","OR"):raise ValueError("Explicit AND/OR/NOT required between operands")
            operators.add(operator)
            if len(operators)>1:raise ValueError("Parenthesize mixed AND/OR operators")
            children.append(atom())
        if len(children)==1:return children[0]
        return (next(iter(operators)),children)
    tree=group()
    if position != len(tokens):raise ValueError("Unexpected closing parenthesis")
    if len(leaves)>limits["max_boolean_leaves"]:raise ValueError("Boolean leaf limit exceeded")
    def anchored(node):
        op,value=node
        if op=="ATOM":return True
        if op=="NOT":
            anchored(value)  # validate OR branches inside exclusions, too
            return False
        anchors=[anchored(x) for x in value]
        if op=="OR" and not all(anchors):raise ValueError("Every OR branch needs a positive expression")
        return any(anchors)
    if not anchored(tree):raise ValueError("Negative-only queries are unsupported")
    wildcards=[]
    for value in leaves:
        if value.startswith('"'):continue
        # Escaped reserved syntax is literal, never interpreted as wildcard preflight.
        if "\\" in value:
            if "*" in value or "?" in value:raise ValueError("Escaped wildcard atoms require a future dialect extension")
            continue
        if "*" in value or "?" in value:
            if not re.fullmatch(r"[A-Za-z0-9*?]+",value):raise ValueError("Wildcard normalization is currently validated for ASCII letters/digits only")
            leading=re.split(r"[*?]",value,1)[0]
            if len(leading)<limits["min_wildcard_literal_prefix"] or sum(value.count(x) for x in "*?")>limits["max_wildcards_per_term"]:
                raise ValueError("Wildcard prefix/operator limit exceeded")
            wildcards.append(value.lower())
    return wildcards


def guard_expansions(client,index,patterns,limit):
    for pattern in set(patterns):
        result=client.request("POST",f"/{index}/_validate/query?rewrite=true&all_shards=true",
            {"query":{"wildcard":{"content":{"value":pattern,"rewrite":"scoring_boolean"}}}},retry=True)
        if result.get("_shards",{}).get("failed",0) or not result.get("valid"):
            raise ValueError("Engine rejected wildcard expansion; it may exceed the Boolean clause limit")
        terms=set()
        for item in result.get("explanations",[]):
            explanation=item.get("explanation","")
            if "*" in explanation or "?" in explanation:
                raise ValueError("Engine did not expose a bounded wildcard rewrite")
            found=re.findall(r"content:([^\s()]+)",explanation)
            if not found and "MatchNoDocsQuery" not in explanation and explanation not in ("", "()"):
                raise ValueError("Cannot establish wildcard expansion cost")
            terms.update(found)
            if len(terms)>limit:raise ValueError("Wildcard vocabulary expansion limit exceeded")
        if not result.get("explanations"):raise ValueError("No shard expansion evidence returned")
