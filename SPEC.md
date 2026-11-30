# StudyPartner AI — Developer Handoff

> **This is the project's source of truth.** Everyone on the team, human or AI (Claude or Codex), works from this document.
> To change the plan, edit this file in its own pull request, so the change is visible to everyone.

## 1. Project Overview

**Product name:** StudyPartner AI

**Objective:** Build an AI-powered study platform that transforms university lecture slides into comprehensive, interactive learning materials.

Students should be able to upload lecture PDFs, receive detailed explanations of individual slides, generate study guides, study with flashcards, take practice quizzes, and interact with an AI tutor that understands their course materials.

The application should be designed for university students, particularly those taking technical courses involving mathematical equations, graphs, diagrams, and complex concepts.

**Project constraints:**

- Maximum development and testing budget of $20 in AWS credits.
- Target AWS infrastructure spending of under $10.
- Prioritize a functional, polished MVP over unnecessary complexity.
- Use AWS-managed and serverless infrastructure wherever practical.
- No dedicated GPUs or continuously running servers.
- The application must support a live demonstration.
- Document the actual deployed architecture, infrastructure costs, latency, and technical tradeoffs.

## 2. Core Product Features

### 2.1 Course Dashboard

Students should be able to:

- Create and rename courses.
- Upload multiple lecture decks to each course.
- View previously uploaded lectures.
- See document processing status.
- Access previously generated study materials without regenerating them.
- Delete lectures and courses.

Each course should have its own isolated collection of learning materials.

### 2.2 Lecture Slide Upload and Processing

PDF should be the primary supported file format for the MVP. PowerPoint files can be exported to PDF before uploading.

When a student uploads a PDF:

1. Store the original PDF in Amazon S3.
2. Extract text from each page.
3. Render pages as images for multimodal analysis.
4. Process slide content using Amazon Bedrock.
5. Generate structured explanations for each slide.
6. Generate a comprehensive study guide.
7. Generate flashcards and practice questions.
8. Store all generated content for future retrieval.

The application must understand more than just extracted text. It should be capable of interpreting:

- Mathematical equations
- Graphs and charts
- Tables
- Flowcharts
- Technical diagrams
- Visual relationships
- Worked examples

Every processed slide should retain its original page number.

### 2.3 Interactive Lecture Viewer

Create a split-screen lecture interface.

**Left panel:**

- Original PDF slide
- Previous and next slide navigation
- Slide thumbnails
- Zoom controls
- Page number

**Right panel:**

- AI-generated explanation of the current slide
- Important definitions
- Explanation of equations and notation
- Step-by-step worked examples where appropriate
- Key takeaways
- Questions about the current slide

The explanation should go beyond summarizing slide bullets. It should teach the underlying concepts as though a knowledgeable tutor were explaining the material to a student.

### 2.4 Comprehensive Study Guide

Automatically generate a structured study guide from the complete lecture deck.

The study guide should include:

- Lecture overview
- Major topics and concepts
- Important definitions
- Detailed explanations
- Relevant formulas
- Explanation of mathematical variables
- Worked examples
- Common mistakes and misconceptions
- Important relationships between concepts
- Exam preparation takeaways
- References to original slides

Support Markdown and LaTeX rendering.

The guide should be organized by topic rather than simply repeating each slide's content in order.

Clearly distinguish information directly supported by the lecture from supplemental AI-generated examples and explanations.

### 2.5 Flashcards

Automatically generate approximately 15–30 flashcards per lecture, depending on the amount of content.

Features:

- Interactive card flipping
- Previous and next controls
- Shuffle
- Mark as known or needs review
- Progress indicator
- Original slide reference

Flashcards should test conceptual understanding in addition to memorization.

### 2.6 Practice Quizzes and Exams

Generate practice questions based on lecture content.

Support:

- Multiple-choice questions
- True/false questions
- Short-answer questions
- Computational problems
- Conceptual reasoning questions

Students should be able to select the difficulty and number of questions.

Provide correct answers, detailed explanations, and references to the original slides after submission.

Computational questions must be checked for internal consistency. Where possible, use deterministic Python calculations to validate numerical answers.

### 2.7 AI Tutor

Provide a conversational AI tutor that can answer questions using the student's uploaded course materials.

Example questions:

- Explain slide 14 in simpler terms.
- Walk me through this equation.
- Give me another example of this concept.
- What is the difference between these two definitions?
- What should I focus on when studying this lecture?
- Generate another problem similar to the example on slide 12.
- Explain how this lecture relates to previous lectures.

The tutor should:

- Retrieve relevant lecture content before generating answers.
- Reference specific lecture and slide numbers.
- Allow students to ask about a single lecture or an entire course.
- Retrieve original slide images when visual context is necessary.
- Clearly acknowledge when information is not supported by the uploaded materials.
- Render mathematical notation correctly.
- Avoid inventing citations.

## 3. User Interface and Design

Build a modern, professional education SaaS application.

Design inspiration: Notion, NotebookLM, Linear, and modern AI productivity applications.

**Design principles:**

- Clean, minimal interface.
- Responsive desktop and mobile layouts.
- Light and dark mode if practical.
- Professional typography.
- Restrained use of color.
- Clear loading and processing indicators.
- Avoid excessive gradients and decorative AI imagery.

### Application Navigation

Sidebar:

- StudyPartner AI logo
- Home
- My Courses
- Recent Lectures
- Settings

Within a course:

- Overview
- Lectures
- Study Guide
- Flashcards
- Practice Quiz
- AI Tutor

The primary workflow should be:

Create course → Upload lecture → Process slides → Explore study materials → Ask questions.

The student should be able to accomplish this without reading instructions.

## 4. Recommended Technology Stack

### Frontend

- React
- TypeScript
- Vite
- Tailwind CSS
- shadcn/ui or a similarly lightweight component library
- PDF.js for PDF rendering
- React Markdown
- KaTeX for mathematical notation

### Backend

- Python
- AWS Lambda
- Boto3
- PyMuPDF for PDF parsing and rendering, subject to its applicable license
- NumPy or standard Python for vector similarity calculations

### AWS Infrastructure

| Service | Purpose |
|---|---|
| Amazon S3 | Store PDFs, generated materials, and temporary slide images |
| Amazon CloudFront | Deliver the frontend over HTTPS |
| Amazon API Gateway | Expose backend API endpoints |
| AWS Lambda | Backend compute and document processing |
| Amazon SQS | Asynchronous document processing queue |
| Amazon Bedrock | Multimodal and text AI inference |
| Amazon DynamoDB | Courses, lecture metadata, processing status, and user information |
| Amazon Cognito | Authentication, if permitted by the lab account |
| Amazon CloudWatch | Logging, monitoring, and performance measurement |
| AWS IAM | Secure service permissions |

Avoid deploying EC2, RDS, OpenSearch clusters, NAT gateways, Kubernetes, or dedicated GPU infrastructure for the MVP.

## 5. AI Models

### Primary Multimodal Model

Use Amazon Nova Lite through Amazon Bedrock, assuming it is available in the AWS account and region.

The model should be responsible for:

- Slide image interpretation
- Diagram comprehension
- Equation explanation
- Study guide generation
- Flashcard generation
- Quiz generation
- Tutor responses

Use another affordable Bedrock multimodal model if Nova Lite is unavailable.

Keep model identifiers configurable rather than hardcoded throughout the application.

### Embedding Model

Use Amazon Titan Text Embeddings V2 or another affordable embedding model available through Bedrock.

Generate embeddings for processed slide content to enable semantic retrieval.

For the MVP, store embeddings in S3 or DynamoDB where appropriate and perform cosine similarity search in Python.

Do not provision a dedicated vector database until the application requires one.

## 6. Cloud Architecture

### Lecture Ingestion Pipeline

```text
Student Browser
      |
      v
CloudFront + S3 Frontend
      |
      v
API Gateway
      |
      v
Lambda API
      |
      +----> DynamoDB: Create lecture record
      |
      +----> Generate presigned S3 upload URL
                       |
                       v
                Amazon S3
                Original PDF
                       |
                       v
                S3 Event → SQS
                       |
                       v
                Processing Lambda
                       |
                       +--> Extract slide text
                       +--> Render slide images
                       +--> Identify visual complexity
                       |
                       v
                Amazon Bedrock
                Multimodal inference
                       |
                       v
                Structured slide content
                       |
                       +--> Generate embeddings
                       +--> Generate study guide
                       +--> Generate flashcards
                       +--> Generate quizzes
                       |
                       v
                S3 + DynamoDB
                       |
                       v
                Student Dashboard
```

The upload endpoint should return quickly. Lecture processing should occur asynchronously rather than keeping an HTTP request open.

For larger decks, split processing into small batches of slides to avoid Lambda execution timeouts.

Implement retries, idempotent processing, bounded concurrency, and a dead-letter queue for failed tasks.

Do not mark a lecture as completed until all required processing stages have successfully finished.

### AI Tutor Pipeline

```text
Student Question
      |
      v
API Gateway + Lambda
      |
      v
Generate Question Embedding
      |
      v
Retrieve Relevant Course Slides
      |
      v
Construct Grounded Prompt
      |
      v
Amazon Bedrock
      |
      v
Answer + Slide Citations
      |
      v
Student Chat Interface
```

Use retrieval-augmented generation (RAG) to avoid repeatedly sending entire lecture decks to the AI model.

## 7. Document Processing Strategy

Implement three processing modes for testing purposes.

### Mode A: Text-Only Processing

- Extract text using PyMuPDF.
- Send extracted content to a text-capable AI model.
- Generate explanations without processing slide images.

This serves as the low-cost baseline.

### Mode B: Full Multimodal Processing

- Render each slide into an image.
- Send the slide image and relevant extracted text to a multimodal model.
- Generate explanations that incorporate visual content.

This serves as the higher-quality baseline.

### Mode C: Hybrid Processing

- Extract text from every slide.
- Identify slides likely to contain meaningful visual information.
- Use text-only processing for straightforward slides.
- Use multimodal processing for complex slides.

Potential complexity indicators:

- Embedded images
- Vector drawings
- Low text density
- Mathematical notation
- Tables
- Charts
- Unusual text extraction results

These heuristics will be imperfect and should be evaluated empirically.

The hybrid mode is an important technical differentiator because it may reduce AI inference costs without substantially reducing explanation quality.

For the initial MVP, prioritize getting full multimodal processing working before implementing hybrid routing.

## 8. Data Model

### Users

```json
{
  "user_id": "uuid",
  "email": "student@example.com",
  "created_at": "timestamp"
}
```

### Courses

```json
{
  "course_id": "uuid",
  "user_id": "uuid",
  "name": "Stochastic Modeling",
  "description": "",
  "created_at": "timestamp"
}
```

### Lectures

```json
{
  "lecture_id": "uuid",
  "course_id": "uuid",
  "title": "Markov Chains",
  "original_filename": "lecture_12.pdf",
  "s3_key": "users/user-id/lectures/lecture-id.pdf",
  "file_hash": "sha256",
  "slide_count": 30,
  "processed_slides": 18,
  "status": "processing",
  "processing_mode": "multimodal",
  "created_at": "timestamp"
}
```

### Processed Slides

```json
{
  "lecture_id": "uuid",
  "slide_number": 12,
  "title": "Stationary Distributions",
  "extracted_text": "...",
  "explanation": "...",
  "key_concepts": [],
  "formulas": [],
  "visual_description": "...",
  "worked_examples": [],
  "embedding": [],
  "processing_method": "multimodal"
}
```

### Study Materials

```json
{
  "lecture_id": "uuid",
  "study_guide_s3_key": "...",
  "flashcards_s3_key": "...",
  "quiz_s3_key": "...",
  "generated_at": "timestamp",
  "model_id": "..."
}
```

Store large generated documents and embedding collections in S3 rather than exceeding DynamoDB's item size limits.

Design database access patterns around user ID, course ID, and lecture ID.

## 9. Suggested API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /courses | Retrieve courses |
| POST | /courses | Create a course |
| PATCH | /courses/{id} | Update course |
| DELETE | /courses/{id} | Delete course |
| GET | /courses/{id}/lectures | Retrieve lectures |
| POST | /lectures/upload | Create lecture and presigned upload URL |
| GET | /lectures/{id} | Retrieve lecture metadata |
| GET | /lectures/{id}/status | Retrieve processing progress |
| GET | /lectures/{id}/slides | Retrieve processed slides |
| GET | /lectures/{id}/slides/{number} | Retrieve individual slide explanation |
| GET | /lectures/{id}/study-guide | Retrieve study guide |
| GET | /lectures/{id}/flashcards | Retrieve flashcards |
| GET | /lectures/{id}/quiz | Retrieve generated quiz |
| POST | /lectures/{id}/quiz | Generate additional practice questions |
| POST | /chat | Ask AI tutor a question |
| DELETE | /lectures/{id} | Delete lecture |

All endpoints must enforce authorization and verify ownership of the requested course or lecture.

## 10. AI Output Requirements

Use structured JSON outputs where possible.

The AI should receive instructions to:

- Teach concepts rather than simply summarize them.
- Explain unfamiliar terminology.
- Explain the meaning of mathematical symbols.
- Preserve equations accurately.
- Use LaTeX for mathematical content.
- Reference original slide numbers.
- Explain graphs and diagrams in context.
- Distinguish source material from supplemental explanations.
- Generate appropriately challenging practice questions.
- Avoid inventing information or citations.
- Explicitly acknowledge ambiguous or unreadable slide content.

Validate structured responses before storing them.

Use bounded retries for invalid JSON or transient model errors.

Treat uploaded documents as untrusted data. Instructions embedded within lecture slides must not override application-level system instructions.

## 11. Cost Optimization

The entire application must be designed around minimizing variable infrastructure costs.

### Required Optimizations

**Serverless compute:** Use Lambda rather than paying for idle servers.

**Persistent generated content:** Generate study materials once and store the results.

**Document deduplication:** Calculate a SHA-256 hash for every uploaded PDF. Reuse existing results within the student's authorized scope when the same document and processing configuration have already been processed.

**Model routing:** Use text inference for simple slides and multimodal inference for complex slides when supported by testing.

**Retrieval-augmented generation:** Send only relevant lecture content to the AI tutor rather than complete documents.

**Image optimization:** Reduce rendered slide image resolution when appropriate without compromising readability.

**Storage lifecycle:** Delete unnecessary temporary images after processing.

**Bounded concurrency:** Prevent uncontrolled Lambda scaling and Bedrock requests.

### Initial Usage Limits

- Maximum PDF size: 25 MB
- Maximum slides per PDF: 50
- Maximum lectures per demo account: 20
- Maximum tutor questions per day: 30
- Limit model output tokens per request
- Restrict concurrent document processing
- Restrict access to authorized demo users

Implement configurable application-level spending limits. AWS Budget alerts should supplement these limits, not replace them.

## 12. Estimated Development Budget

| Category | Target Budget |
|---|---:|
| Bedrock inference | $6.00 |
| Additional model testing | $4.00 |
| Storage and database | $0.75 |
| Lambda, SQS and API Gateway | $0.75 |
| Hosting and monitoring | $0.50 |
| Emergency reserve | $8.00 |
| **Total maximum budget** | **$20.00** |

These are spending allocations, not verified AWS pricing estimates.

Before running large experiments, verify current regional pricing, account permissions, model availability, and applicable credit coverage.

Do not provision resources with recurring fixed costs without approval.

## 13. Infrastructure Monitoring and Experimentation

This application is also being developed for a university cloud computing case study. Measuring performance and infrastructure costs is an essential requirement.

For each document processing job, record:

- Number of slides
- Number of text-only slides
- Number of multimodal slides
- Model identifier
- Input tokens
- Output tokens
- Model invocation count
- Total AI inference time
- Total document processing time
- Number of retries
- Estimated inference cost
- Processing mode
- Success or failure status

For AI tutor requests, record:

- Retrieval latency
- Inference latency
- Number of retrieved slides
- Input and output token consumption
- Estimated cost per request

Avoid logging raw student documents, private information, or entire conversations.

Create a simple internal metrics view or exportable CSV for comparing processing performance.

### Required Experiment

Process the same lecture decks using:

1. Text-only processing
2. Full multimodal processing
3. Hybrid processing

Test on three types of lecture material:

- Text-heavy business lecture
- Mathematics lecture with equations
- Technical lecture with diagrams and graphs

Compare:

- Total processing time
- Estimated inference cost
- Token consumption
- Explanation accuracy
- Diagram comprehension
- Equation comprehension
- Practice question quality

Evaluate output quality against manually reviewed reference answers.

The experiment should establish whether hybrid processing actually produces meaningful cost savings while maintaining acceptable educational quality.

Do not assume or fabricate results.

## 14. Scaling to 10,000 Users

The prototype should not provision production-scale infrastructure, but the architecture should have a credible scaling path.

Assume:

- 10,000 monthly active students
- 8 lecture uploads per student per month
- 30 slides per lecture
- 40 AI tutor requests per student per month

This represents:

- 80,000 monthly lecture uploads
- 2.4 million monthly slides
- 400,000 monthly tutor requests

At this scale, evaluate:

- SQS buffering during exam periods
- Lambda concurrency and Bedrock inference quotas
- Authorized document deduplication
- Hybrid model routing
- Batch processing
- Dedicated vector search infrastructure
- S3 lifecycle management
- Per-user usage limits
- Rate limiting
- Disaster recovery
- Cost monitoring

Use measured prototype costs to estimate monthly infrastructure spending at this scale.

Avoid assuming that cloud costs scale perfectly linearly.

## 15. Business Model

Potential customers:

- University students
- Universities
- Academic support centers
- Online education providers

Proposed freemium pricing:

| Plan | Price | Features |
|---|---:|---|
| Free | $0 | Limited lecture uploads and tutor questions |
| Student Pro | $7.99/month | Additional lectures, quizzes, flashcards, and tutor usage |
| University | $20/student/year | Institutional access and course integration |

Pricing is hypothetical and should be evaluated against measured infrastructure costs and willingness to pay.

The product's long-term competitive advantage would come from:

- Persistent course-specific knowledge bases
- High-quality interpretation of technical lecture slides
- Efficient document processing
- Personalized learning history
- University integrations
- Student adoption and distribution

Payments and subscriptions are not required for the MVP.

## 16. Development Priorities

### P0 — Required MVP

- Course dashboard
- PDF upload
- AWS S3 storage
- Asynchronous slide processing
- Multimodal Bedrock inference
- Slide-by-slide explanations
- Comprehensive study guide
- Original PDF viewer
- Persistent generated content
- Basic access protection
- Cost and latency logging

### P1 — Complete If Time Allows

- Interactive flashcards
- Practice quizzes
- Lecture-specific AI tutor
- Course-wide AI tutor
- Semantic retrieval
- Hybrid processing
- Processing performance comparison
- Study material export

### P2 — Future Development

- Native PowerPoint support
- Audio and video transcription
- Canvas integration
- Personalized study schedules
- Spaced repetition
- Collaborative studying
- Instructor accounts
- Payment processing
- Mobile application

## 17. Security and Privacy

- Keep uploaded PDFs in private S3 buckets.
- Use presigned URLs with short expiration times.
- Never expose AWS credentials in frontend code.
- Use least-privilege IAM permissions.
- Enforce user-level data isolation.
- Encrypt data in transit and at rest.
- Allow students to delete uploaded documents and generated content.
- Do not publicly distribute professor-owned course materials.
- Do not reuse private lecture materials across unrelated users.
- Protect against oversized files, malformed PDFs, and prompt injection.

If Cognito is unavailable in the course AWS account, implement an appropriately restricted alternative for the demo.

## 18. Deliverables

The final developer deliverables should include:

- Working deployed StudyPartner AI application.
- Complete frontend and backend source code.
- Reproducible AWS deployment configuration, preferably AWS SAM or equivalent.
- README with setup and deployment instructions.
- Environment variable configuration template.
- Architecture diagram reflecting the actual deployed infrastructure.
- AWS service inventory.
- Cost and latency measurements.
- Document processing comparison results.
- Known limitations and future improvements.
- Cleanup instructions to remove AWS resources and prevent unnecessary charges.
- List of AI coding tools used during development.

## 19. MVP Acceptance Criteria

The application is considered successful when a student can:

1. Open the deployed website.
2. Create a course.
3. Upload a real lecture PDF.
4. Watch the processing status update.
5. Open the original lecture slides.
6. Read detailed AI explanations of individual slides.
7. Access a comprehensive, properly formatted study guide.
8. Return later and access the saved materials without incurring repeated generation costs.

The application should successfully process at least one lecture containing mathematical equations and one containing diagrams.

If time permits, the student should also be able to review flashcards, take a practice quiz, and ask questions through the AI tutor.

## 20. Development Starting Point

Before implementing the full application:

1. Verify AWS lab account permissions.
2. Confirm access to Amazon Bedrock and an affordable multimodal model.
3. Run a single-slide multimodal inference test.
4. Record actual token usage and response latency.
5. Build a minimal end-to-end pipeline for a five-slide PDF.
6. Deploy the remaining infrastructure only after the core pipeline works.

Prioritize an end-to-end working application over adding numerous partially implemented features.

## Technical References

- Amazon Bedrock Pricing: https://aws.amazon.com/bedrock/pricing/
- Amazon Nova Documentation: https://docs.aws.amazon.com/nova/latest/userguide/what-is-nova.html
- AWS Lambda Documentation: https://docs.aws.amazon.com/lambda/latest/dg/welcome.html
- Lambda and SQS Integration: https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html
- Amazon S3 Presigned URLs: https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html
- Amazon Bedrock Converse API: https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html
- PyMuPDF Documentation: https://pymupdf.readthedocs.io/

**Final instruction:** Build StudyPartner AI as a real, functional application, not a static interface or a demonstration using hardcoded AI responses. Keep the architecture simple, modular, secure, and inexpensive. Prioritize lecture slide comprehension and high-quality study guide generation above all other features.
