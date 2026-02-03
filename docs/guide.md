# Langfuse Evaluations Guide

This guide explains how to set up and run evaluations using Langfuse with CoreStory's chat agent. You can use this to benchmark your agent's understanding of any ingested codebase using a golden Q&A dataset.

## Overview

Langfuse provides three key features for evaluations:

1. **Datasets** - Collections of input/expected-output pairs (your golden Q&A)
2. **Experiments** - Automated runs of your agent against a dataset
3. **Scores** - Evaluation metrics attached to each response

```
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│  1. Dataset     │      │  2. Experiment  │      │  3. Scoring     │
│  (Q&A pairs)    │ ───▶ │  (Run through   │ ───▶ │  (Evaluate vs   │
│                 │      │   Chat Agent)   │      │   Ground Truth) │
└─────────────────┘      └─────────────────┘      └─────────────────┘
```

---

## Prerequisites

### 1. Langfuse Configuration

Ensure Langfuse is enabled in your environment:

```bash
# .env
LANGFUSE_ENABLED=true
LANGFUSE_HOST=https://your-langfuse-instance.com  # or http://localhost:3002 for local
LANGFUSE_PUBLIC_KEY=pk-lf-xxxxx
LANGFUSE_SECRET_KEY=sk-lf-xxxxx
```

### 2. Python Dependencies

The `langfuse` package is already included in `pyproject.toml`. For running evaluation scripts standalone:

```bash
pip install langfuse httpx
```

### 3. Ingested Codebase

Your target codebase must be ingested into a CoreStory project before running evaluations. Note the `project_id` after ingestion.

---

## Step 1: Prepare Your Golden Dataset

### Dataset Format

Create a JSON file with your Q&A pairs:

```json
{
  "name": "my-codebase-qa",
  "description": "Golden Q&A dataset for evaluating AI understanding of [codebase name]",
  "metadata": {
    "source": "evaluation-questions.md",
    "codebase": "my-codebase",
    "version": "1.0"
  },
  "items": [
    {
      "input": "What is the main entry point of the application?",
      "expected_output": "The main entry point is `src/main.py` which initializes the FastAPI application and registers all routers.",
      "metadata": {
        "category": "Basic",
        "question_id": 1,
        "max_points": 3
      }
    },
    {
      "input": "How does the authentication system work?",
      "expected_output": "Authentication uses JWT tokens validated by the `auth_middleware` in `app/middleware/auth.py`. Tokens are issued by the `/auth/login` endpoint...",
      "metadata": {
        "category": "Intermediate",
        "question_id": 2,
        "max_points": 3
      }
    }
  ]
}
```

### Converting from Markdown

If your Q&A is in markdown format, use a script like this:

```python
# scripts/convert_qa_to_dataset.py
import re
import json

def parse_qa_markdown(filepath: str) -> list[dict]:
    """Parse Q&A from markdown format."""
    with open(filepath) as f:
        content = f.read()

    # Pattern for markdown Q&A sections
    pattern = r'### Question (\d+):.*?\n\*\*Question:\*\* (.*?)\n\n\*\*Ground Truth Answer:\*\* (.*?)(?=\n---|\n### Question|\Z)'

    items = []
    for match in re.finditer(pattern, content, re.DOTALL):
        question_num, question, answer = match.groups()
        items.append({
            "input": question.strip(),
            "expected_output": answer.strip(),
            "metadata": {
                "question_id": int(question_num),
                "max_points": 3
            }
        })

    return items

if __name__ == "__main__":
    items = parse_qa_markdown("path/to/questions.md")

    dataset = {
        "name": "my-codebase-qa",
        "description": "Golden Q&A dataset",
        "items": items
    }

    with open("dataset.json", "w") as f:
        json.dump(dataset, f, indent=2)
```

---

## Step 2: Load Dataset into Langfuse

```python
# scripts/load_eval_dataset.py
import json
from langfuse import get_client

def load_dataset(dataset_file: str) -> None:
    """Load a Q&A dataset into Langfuse."""
    langfuse = get_client()

    with open(dataset_file) as f:
        data = json.load(f)

    # Create the dataset
    langfuse.create_dataset(
        name=data["name"],
        description=data.get("description", ""),
        metadata=data.get("metadata", {})
    )

    # Add items
    for item in data["items"]:
        langfuse.create_dataset_item(
            dataset_name=data["name"],
            input=item["input"],
            expected_output=item["expected_output"],
            metadata=item.get("metadata", {})
        )

    langfuse.flush()
    print(f"Loaded {len(data['items'])} items into dataset '{data['name']}'")

if __name__ == "__main__":
    import sys
    load_dataset(sys.argv[1] if len(sys.argv) > 1 else "dataset.json")
```

Run it:

```bash
python scripts/load_eval_dataset.py dataset.json
```

---

## Step 3: Create the Experiment Runner

### Option A: Via HTTP API (Recommended for isolation)

```python
# scripts/run_evaluation.py
"""
Run evaluation experiments against CoreStory chat agent.

Usage:
    python scripts/run_evaluation.py \
        --dataset my-codebase-qa \
        --project-id 123 \
        --name "Baseline v1.0"
"""
import argparse
import asyncio
import json
import re
from typing import Optional

import httpx
from langfuse import get_client, Evaluation

# Configuration
API_BASE_URL = "http://localhost:8000"
API_TOKEN = None  # Set via environment or argument


async def create_conversation(client: httpx.AsyncClient, project_id: int) -> int:
    """Create a new conversation for the evaluation."""
    response = await client.post(
        f"{API_BASE_URL}/api/projects/{project_id}/chat/conversations",
        json={"title": "Evaluation Run"}
    )
    response.raise_for_status()
    return response.json()["id"]


async def send_message(
    client: httpx.AsyncClient,
    project_id: int,
    conversation_id: int,
    message: str
) -> str:
    """Send a message and collect the streamed response."""
    response = await client.post(
        f"{API_BASE_URL}/api/projects/{project_id}/chat/conversations/{conversation_id}/new-message",
        json={"query": message},
        timeout=180.0
    )
    response.raise_for_status()

    # Parse SSE response
    content = response.text
    tokens = []

    for line in content.split("\n"):
        if line.startswith("data: "):
            try:
                data = json.loads(line[6:])
                if data.get("type") == "synthesis_token":
                    tokens.append(data.get("delta", ""))
            except json.JSONDecodeError:
                continue

    return "".join(tokens)


def create_task(project_id: int, api_token: Optional[str] = None):
    """Create the task function for the experiment runner."""

    async def _run_task(question: str) -> str:
        headers = {}
        if api_token:
            headers["Authorization"] = f"Bearer {api_token}"

        async with httpx.AsyncClient(headers=headers) as client:
            conversation_id = await create_conversation(client, project_id)
            return await send_message(client, project_id, conversation_id, question)

    def task(*, item, **kwargs) -> str:
        return asyncio.run(_run_task(item.input))

    return task


# --- Evaluators ---

def llm_judge_evaluator(*, input, output, expected_output, **kwargs) -> Evaluation:
    """Use an LLM to score the response against ground truth."""
    from openai import OpenAI

    client = OpenAI()

    prompt = f"""You are evaluating an AI assistant's answer about a codebase.

QUESTION:
{input}

GROUND TRUTH ANSWER:
{expected_output}

AI ASSISTANT'S ANSWER:
{output}

Evaluate the AI's answer on a scale of 0-3:
- 3: Complete and accurate, demonstrates deep understanding with correct details
- 2: Mostly correct with minor gaps or imprecisions
- 1: Partially correct but missing key details
- 0: Incorrect, irrelevant, or unable to answer

Consider:
- Factual accuracy (file names, function names, data structures)
- Completeness (covers all key points from ground truth)
- Understanding (shows comprehension, not just keyword matching)

Respond with JSON only:
{{"score": <0-3>, "reasoning": "<brief explanation>"}}"""

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0.1
    )

    result = json.loads(response.choices[0].message.content)

    return Evaluation(
        name="expert_score",
        value=result["score"],
        comment=result["reasoning"],
        data_type="NUMERIC"
    )


def keyword_coverage_evaluator(*, input, output, expected_output, **kwargs) -> Evaluation:
    """Check coverage of key technical terms from ground truth."""
    # Extract technical terms (CamelCase, snake_case, file paths, etc.)
    patterns = [
        r'\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b',  # CamelCase
        r'\b[a-z]+(?:_[a-z]+)+\b',            # snake_case
        r'[a-zA-Z0-9_/]+\.[a-z]+',            # file paths
        r'`[^`]+`',                            # backtick-quoted terms
    ]

    key_terms = set()
    for pattern in patterns:
        key_terms.update(re.findall(pattern, expected_output))

    # Clean up terms
    key_terms = {t.strip('`').lower() for t in key_terms if len(t) > 2}

    if not key_terms:
        return Evaluation(
            name="keyword_coverage",
            value=1.0,
            comment="No key terms to check"
        )

    output_lower = output.lower()
    found = sum(1 for term in key_terms if term in output_lower)
    coverage = found / len(key_terms)

    return Evaluation(
        name="keyword_coverage",
        value=round(coverage, 2),
        comment=f"Found {found}/{len(key_terms)} key terms",
        data_type="NUMERIC"
    )


def response_length_evaluator(*, output, expected_output, **kwargs) -> Evaluation:
    """Check if response length is reasonable compared to expected."""
    output_len = len(output.split())
    expected_len = len(expected_output.split())

    # Penalize very short responses (less than 25% of expected)
    # or very long responses (more than 300% of expected)
    ratio = output_len / expected_len if expected_len > 0 else 1.0

    if ratio < 0.25:
        score = 0.0
        comment = f"Response too short ({output_len} vs {expected_len} expected words)"
    elif ratio > 3.0:
        score = 0.5
        comment = f"Response very verbose ({output_len} vs {expected_len} expected words)"
    else:
        score = 1.0
        comment = f"Response length appropriate ({output_len} words)"

    return Evaluation(
        name="length_check",
        value=score,
        comment=comment,
        data_type="NUMERIC"
    )


# --- Run-Level Evaluators ---

def calculate_total_score(*, item_results, **kwargs) -> Evaluation:
    """Calculate aggregate score across all questions."""
    scores = [
        eval.value for result in item_results
        for eval in result.evaluations
        if eval.name == "expert_score" and eval.value is not None
    ]

    if not scores:
        return Evaluation(name="total_score", value=None)

    total = sum(scores)
    max_possible = len(scores) * 3
    percentage = (total / max_possible) * 100

    return Evaluation(
        name="total_score",
        value=total,
        comment=f"{total}/{max_possible} points ({percentage:.1f}%)",
        data_type="NUMERIC"
    )


def calculate_average_score(*, item_results, **kwargs) -> Evaluation:
    """Calculate average score per question."""
    scores = [
        eval.value for result in item_results
        for eval in result.evaluations
        if eval.name == "expert_score" and eval.value is not None
    ]

    if not scores:
        return Evaluation(name="average_score", value=None)

    avg = sum(scores) / len(scores)

    rating = (
        "Excellent" if avg >= 2.7 else
        "Good" if avg >= 2.25 else
        "Satisfactory" if avg >= 1.8 else
        "Needs Improvement" if avg >= 1.35 else
        "Insufficient"
    )

    return Evaluation(
        name="average_score",
        value=round(avg, 2),
        comment=f"Average: {avg:.2f}/3.0 - {rating}",
        data_type="NUMERIC"
    )


def category_breakdown(*, item_results, **kwargs) -> Evaluation:
    """Calculate scores by category if metadata includes categories."""
    by_category = {}

    for result in item_results:
        category = result.dataset_item.metadata.get("category", "Unknown")
        expert_score = next(
            (e.value for e in result.evaluations if e.name == "expert_score"),
            None
        )
        if expert_score is not None:
            if category not in by_category:
                by_category[category] = []
            by_category[category].append(expert_score)

    breakdown = {
        cat: f"{sum(scores)/len(scores):.2f}"
        for cat, scores in by_category.items()
    }

    return Evaluation(
        name="category_breakdown",
        value=None,
        comment=json.dumps(breakdown),
        data_type="CATEGORICAL"
    )


# --- Main ---

def run_experiment(
    dataset_name: str,
    project_id: int,
    experiment_name: str,
    api_token: Optional[str] = None,
    max_concurrency: int = 3
):
    """Run the full evaluation experiment."""
    langfuse = get_client()
    dataset = langfuse.get_dataset(dataset_name)

    print(f"Running experiment '{experiment_name}' on dataset '{dataset_name}'")
    print(f"Dataset has {len(list(dataset.items))} items")

    result = dataset.run_experiment(
        name=experiment_name,
        description=f"Evaluation run against project {project_id}",
        task=create_task(project_id, api_token),
        evaluators=[
            llm_judge_evaluator,
            keyword_coverage_evaluator,
            response_length_evaluator,
        ],
        run_evaluators=[
            calculate_total_score,
            calculate_average_score,
            category_breakdown,
        ],
        max_concurrency=max_concurrency,
        metadata={
            "project_id": project_id,
            "api_base": API_BASE_URL,
        }
    )

    print("\n" + "=" * 60)
    print("EXPERIMENT RESULTS")
    print("=" * 60)
    print(result.format())

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run evaluation experiment")
    parser.add_argument("--dataset", required=True, help="Langfuse dataset name")
    parser.add_argument("--project-id", type=int, required=True, help="CoreStory project ID")
    parser.add_argument("--name", required=True, help="Experiment name")
    parser.add_argument("--api-token", help="API authentication token")
    parser.add_argument("--api-base", default="http://localhost:8000", help="API base URL")
    parser.add_argument("--concurrency", type=int, default=3, help="Max concurrent requests")

    args = parser.parse_args()

    API_BASE_URL = args.api_base
    API_TOKEN = args.api_token

    run_experiment(
        dataset_name=args.dataset,
        project_id=args.project_id,
        experiment_name=args.name,
        api_token=args.api_token,
        max_concurrency=args.concurrency
    )
```

### Option B: Direct Agent Invocation (For development)

```python
# scripts/run_evaluation_direct.py
"""
Run evaluation by invoking the OrchestratorAgent directly.
Useful for development and debugging.
"""
import asyncio
import sys
sys.path.insert(0, ".")  # Add project root to path

from langfuse import get_client, Evaluation

from app.agents.orchestrator import OrchestratorAgent
from app.services.agent_utils import get_service_context
from app.vectors.vector_store import VectorStore
from app.core.database import get_db_session


async def run_agent_query(project_id: int, question: str) -> str:
    """Run a single query through the orchestrator agent."""
    async with get_db_session() as db:
        service_context = await get_service_context(project_id, db)
        vector_store = VectorStore(project_id)

        orchestrator = OrchestratorAgent(
            service_context=service_context,
            vector_store=vector_store,
            db=db,
            project_id=project_id,
        )

        collected_tokens = []
        async for event in orchestrator.run(plan=None, query=question):
            if hasattr(event, 'delta'):
                collected_tokens.append(event.delta)

        return "".join(collected_tokens)


def create_direct_task(project_id: int):
    """Create task function for direct agent invocation."""
    def task(*, item, **kwargs) -> str:
        return asyncio.run(run_agent_query(project_id, item.input))
    return task


# Use with the same evaluators from Option A
```

---

## Step 4: Run the Evaluation

```bash
# Load dataset (first time only)
python scripts/load_eval_dataset.py dataset.json

# Run experiment
python scripts/run_evaluation.py \
    --dataset my-codebase-qa \
    --project-id 123 \
    --name "Chat Agent v1.0 Baseline" \
    --concurrency 3
```

---

## Step 5: View Results in Langfuse

After the experiment completes:

1. **Go to Langfuse Dashboard** → **Datasets** → Select your dataset
2. **View Runs** - See all experiment runs with aggregate scores
3. **Compare Runs** - Select multiple runs to compare side-by-side
4. **Drill Down** - Click individual items to see:
   - The question asked
   - Agent's response
   - Expected output
   - All evaluation scores
   - Full trace of agent reasoning

### Key Metrics to Monitor

| Metric | Description | Target |
|--------|-------------|--------|
| `expert_score` | LLM judge 0-3 score | Avg ≥ 2.0 |
| `keyword_coverage` | Technical term overlap | ≥ 0.6 |
| `total_score` | Sum of expert scores | Varies by dataset |
| `average_score` | Mean expert score | ≥ 2.0/3.0 |

---

## Custom Evaluators

### Adding Your Own Evaluators

Evaluators receive these parameters:

```python
def my_evaluator(
    *,
    input: str,           # The question
    output: str,          # Agent's response
    expected_output: str, # Ground truth answer
    metadata: dict,       # Item metadata
    **kwargs
) -> Evaluation:
    # Your evaluation logic
    return Evaluation(
        name="my_metric",
        value=0.85,  # Numeric, boolean, or None
        comment="Explanation of score",
        data_type="NUMERIC"  # NUMERIC, BOOLEAN, or CATEGORICAL
    )
```

### Run-Level Evaluators

For aggregate metrics across all items:

```python
def my_run_evaluator(*, item_results, **kwargs) -> Evaluation:
    # item_results is a list of ItemResult objects
    # Each has: dataset_item, output, evaluations

    all_scores = [
        eval.value
        for result in item_results
        for eval in result.evaluations
        if eval.name == "my_metric"
    ]

    return Evaluation(
        name="aggregate_metric",
        value=sum(all_scores) / len(all_scores),
        comment="Average of my_metric"
    )
```

### Semantic Similarity Evaluator

```python
from sentence_transformers import SentenceTransformer

model = SentenceTransformer('all-MiniLM-L6-v2')

def semantic_similarity_evaluator(*, output, expected_output, **kwargs) -> Evaluation:
    """Compare semantic similarity using embeddings."""
    embeddings = model.encode([output, expected_output])

    # Cosine similarity
    similarity = float(
        embeddings[0] @ embeddings[1] /
        (np.linalg.norm(embeddings[0]) * np.linalg.norm(embeddings[1]))
    )

    return Evaluation(
        name="semantic_similarity",
        value=round(similarity, 3),
        comment=f"Embedding cosine similarity: {similarity:.3f}",
        data_type="NUMERIC"
    )
```

---

## Best Practices

### 1. Dataset Design

- **Diverse difficulty levels** - Include basic, intermediate, and advanced questions
- **Specific answers** - Ground truth should include concrete details (file names, function names)
- **Categorical metadata** - Tag questions by category for breakdown analysis
- **Version control** - Keep datasets in version control with the codebase

### 2. Running Experiments

- **Consistent naming** - Use descriptive names like `"Agent v1.2 - Prompt Update"`
- **Low concurrency** - Start with 2-3 to avoid overwhelming the API
- **Fresh conversations** - Create new conversations per question to avoid context pollution
- **Metadata tracking** - Include model version, prompt version, etc.

### 3. Evaluation Strategy

- **Multiple evaluators** - Use both LLM judge and deterministic checks
- **Temperature 0** - Use low temperature for judge LLM for consistency
- **Human validation** - Periodically review a sample of LLM judge scores

### 4. Iteration Workflow

```
1. Run baseline experiment
2. Identify weak areas (low-scoring categories)
3. Improve agent (prompts, retrieval, etc.)
4. Run new experiment
5. Compare to baseline in Langfuse
6. Repeat
```

---

## Troubleshooting

### Dataset Not Found

```python
# List available datasets
langfuse = get_client()
datasets = langfuse.get_datasets()
for ds in datasets.data:
    print(f"- {ds.name}")
```

### Experiment Timeout

Increase timeout in the HTTP client:

```python
async with httpx.AsyncClient(timeout=300.0) as client:
    ...
```

### LLM Judge Inconsistency

- Lower temperature to 0.0-0.1
- Use a more capable model (GPT-4o over GPT-4o-mini)
- Add examples to the judge prompt (few-shot)

### Missing Traces in Langfuse

Ensure:
- `LANGFUSE_ENABLED=true` in environment
- Traces are flushed: `langfuse.flush()` at end of script
- Session ID is set for conversation grouping

---

## Example: Full Workflow

```bash
# 1. Prepare dataset from markdown Q&A
python scripts/convert_qa_to_dataset.py questions.md > dataset.json

# 2. Load into Langfuse
python scripts/load_eval_dataset.py dataset.json

# 3. Ingest codebase into CoreStory (via UI or API)
# Note the project_id (e.g., 42)

# 4. Run baseline evaluation
python scripts/run_evaluation.py \
    --dataset my-codebase-qa \
    --project-id 42 \
    --name "Baseline - Default Prompts"

# 5. Make improvements to agent...

# 6. Run comparison evaluation
python scripts/run_evaluation.py \
    --dataset my-codebase-qa \
    --project-id 42 \
    --name "v1.1 - Improved Retrieval"

# 7. Compare in Langfuse Dashboard
```

---

## References

- [Langfuse Datasets Documentation](https://langfuse.com/docs/evaluation/experiments/datasets)
- [Langfuse Experiments via SDK](https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk)
- [Langfuse Python SDK Evaluation](https://langfuse.com/docs/observability/sdk/python/evaluation)
- [Langfuse Evaluation Concepts](https://langfuse.com/docs/evaluation/core-concepts)
