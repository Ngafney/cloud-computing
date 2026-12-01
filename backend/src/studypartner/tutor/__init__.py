"""AI tutor (SPEC sections 2.7 and 6): retrieval-augmented answers about a student's own slides.

    index.py      one small search index per lecture (text + Titan embeddings), stored in S3
    retrieval.py  pure ranking code: cosine similarity, BM25 keyword fallback, "slide 14" parsing
    prompts.py    the grounded-tutor prompt (slide notes are untrusted data)
    answer.py     turns the model's reply into {answer, citations, supported}; drops invented citations
    usage.py      the 30-questions-a-day limit and the daily metrics, kept in S3
    service.py    POST /chat: ties the pieces together
"""
