"""Study tools built on top of a processed lecture: flashcards and practice quizzes.

    settings.py   limits and token budgets (environment variables)
    content.py    which slides to learn from, and the notes sent to the model
    prompts.py    system prompts and message builders
    validate.py   model reply -> validated cards / questions
    safe_eval.py  safe arithmetic evaluator that re-computes numeric answers
    generate.py   the bounded model loops
    quiz.py       grading and the public views of a quiz
    store.py      S3 keys and documents
    jobs.py       processing-function side (asynchronous generation)
    routes.py     API side (endpoints in docs/API.md)
"""
