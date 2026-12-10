"""Optional semantic relevance; imported only when explicitly configured."""
import re


def minilm_scorer(topic_words, *, revision, model_name="sentence-transformers/all-MiniLM-L6-v2"):
    if not topic_words or any(not isinstance(t, str) or not t.strip() for t in topic_words):
        raise ValueError("Semantic relevance requires nonempty topic words")
    if not re.fullmatch(r"[0-9a-f]{40}", revision or ""):
        raise ValueError("Pin the embedding model to a 40-character commit revision")
    from sentence_transformers import SentenceTransformer, util
    model = SentenceTransformer(model_name, revision=revision, device="cpu")
    topics = model.encode(topic_words, convert_to_tensor=True)

    def score(texts):
        values = []
        for offset in range(0, len(texts), 64):
            embeddings = model.encode(texts[offset:offset+64], convert_to_tensor=True,
                                      show_progress_bar=False)
            values.extend(float(x) for x in util.cos_sim(embeddings, topics).max(dim=1).values.tolist())
        return values
    return score
