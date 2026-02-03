#!/usr/bin/env python3
"""
Run evaluation experiments against CoreStory chat agent using Langfuse.

Usage:
    python scripts/eval/run_evaluation.py \\
        --dataset my-codebase-qa \\
        --project-id 123 \\
        --name "Baseline v1.0"

    # With authentication
    python scripts/eval/run_evaluation.py \\
        --dataset my-codebase-qa \\
        --project-id 123 \\
        --name "Test Run" \\
        --api-token "your-token"

    # Custom API base
    python scripts/eval/run_evaluation.py \\
        --dataset my-codebase-qa \\
        --project-id 123 \\
        --name "Production Test" \\
        --api-base "https://api.corestory.io"

Environment Variables:
    LANGFUSE_PUBLIC_KEY - Langfuse public key
    LANGFUSE_SECRET_KEY - Langfuse secret key
    LANGFUSE_HOST       - Langfuse host URL
    OPENAI_API_KEY      - For LLM judge evaluator
"""
import argparse
import asyncio
import json
import os
import re
from typing import Optional

import httpx
from langfuse import get_client, Evaluation


# === Configuration ===

API_BASE_URL = os.environ.get("CORESTORY_API_BASE", "http://localhost:8000")
API_TOKEN = os.environ.get("CORESTORY_API_TOKEN")


# === HTTP Client Functions ===

async def create_conversation(
    client: httpx.AsyncClient,
    project_id: int
) -> int:
    """Create a new conversation for evaluation."""
    response = await client.post(
        f"{API_BASE_URL}/api/projects/{project_id}/chat/conversations",
        json={"title": f"Eval Run - {project_id}"}
    )
    response.raise_for_status()
    return response.json()["id"]


async def send_message(
    client: httpx.AsyncClient,
    project_id: int,
    conversation_id: int,
    message: str,
    timeout: float = 180.0
) -> str:
    """Send a message and collect the streamed response."""
    response = await client.post(
        f"{API_BASE_URL}/api/projects/{project_id}/chat/conversations/{conversation_id}/new-message",
        json={"query": message},
        timeout=timeout
    )
    response.raise_for_status()

    # Parse SSE response to extract synthesis tokens
    content = response.text
    tokens = []

    for line in content.split("\n"):
        if line.startswith("data: "):
            try:
                data = json.loads(line[6:])
                if data.get("type") == "synthesis_token":
                    tokens.append(data.get("delta", ""))
                elif data.get("type") == "synthesis_complete":
                    # Some implementations send complete response
                    if "content" in data:
                        return data["content"]
            except json.JSONDecodeError:
                continue

    return "".join(tokens)


def create_task(
    project_id: int,
    api_base: str,
    api_token: Optional[str] = None,
    timeout: float = 180.0
):
    """Create the task function for the Langfuse experiment runner."""

    async def _run_task(question: str) -> str:
        headers = {"Content-Type": "application/json"}
        if api_token:
            headers["Authorization"] = f"Bearer {api_token}"

        async with httpx.AsyncClient(base_url=api_base, headers=headers) as client:
            conversation_id = await create_conversation(client, project_id)
            return await send_message(
                client, project_id, conversation_id, question, timeout
            )

    def task(*, item, **kwargs) -> str:
        """Sync wrapper for async task."""
        return asyncio.run(_run_task(item.input))

    return task


# === Evaluators ===

def llm_judge_evaluator(
    *,
    input: str,
    output: str,
    expected_output: str,
    **kwargs
) -> Evaluation:
    """
    Use an LLM to score the response against ground truth.

    Scores 0-3:
        3: Complete and accurate
        2: Mostly correct with minor gaps
        1: Partially correct, missing key details
        0: Incorrect or unable to answer
    """
    try:
        from openai import OpenAI
    except ImportError:
        return Evaluation(
            name="expert_score",
            value=None,
            comment="OpenAI not installed - skipping LLM judge"
        )

    if not os.environ.get("OPENAI_API_KEY"):
        return Evaluation(
            name="expert_score",
            value=None,
            comment="OPENAI_API_KEY not set - skipping LLM judge"
        )

    client = OpenAI()

    prompt = f"""You are evaluating an AI assistant's answer about a software codebase.

QUESTION:
{input}

GROUND TRUTH ANSWER:
{expected_output}

AI ASSISTANT'S ANSWER:
{output}

Evaluate the AI's answer on a scale of 0-3:
- 3: Complete and accurate, demonstrates deep understanding with correct technical details
- 2: Mostly correct with minor gaps or imprecisions
- 1: Partially correct but missing key details or contains some errors
- 0: Incorrect, irrelevant, or unable to answer

Consider:
- Factual accuracy (file names, function names, data structures, configurations)
- Completeness (covers the key points from ground truth)
- Understanding (shows comprehension beyond keyword matching)

Respond with JSON only:
{{"score": <0-3>, "reasoning": "<brief explanation of your assessment>"}}"""

    try:
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=500
        )

        result = json.loads(response.choices[0].message.content)

        return Evaluation(
            name="expert_score",
            value=result["score"],
            comment=result["reasoning"],
            data_type="NUMERIC"
        )
    except Exception as e:
        return Evaluation(
            name="expert_score",
            value=None,
            comment=f"LLM judge error: {str(e)}"
        )


def keyword_coverage_evaluator(
    *,
    output: str,
    expected_output: str,
    **kwargs
) -> Evaluation:
    """
    Check coverage of key technical terms from ground truth.

    Extracts technical identifiers (CamelCase, snake_case, file paths)
    and checks how many appear in the response.
    """
    # Patterns for technical terms
    patterns = [
        r'\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b',  # CamelCase
        r'\b[a-z]+(?:_[a-z]+)+\b',            # snake_case
        r'\b[A-Z][A-Z0-9_]+\b',               # CONSTANTS
        r'[a-zA-Z0-9_/\\]+\.[a-z]{1,4}\b',    # file paths with extensions
        r'`([^`]+)`',                          # backtick-quoted terms
    ]

    key_terms = set()
    for pattern in patterns:
        matches = re.findall(pattern, expected_output)
        # Handle groups from backtick pattern
        if isinstance(matches, list) and matches and isinstance(matches[0], tuple):
            matches = [m[0] if isinstance(m, tuple) else m for m in matches]
        key_terms.update(matches)

    # Clean up and filter
    key_terms = {
        t.strip('`').lower()
        for t in key_terms
        if len(t) > 2 and not t.startswith('http')
    }

    if not key_terms:
        return Evaluation(
            name="keyword_coverage",
            value=1.0,
            comment="No technical terms to check",
            data_type="NUMERIC"
        )

    output_lower = output.lower()
    found = sum(1 for term in key_terms if term in output_lower)
    coverage = found / len(key_terms)

    return Evaluation(
        name="keyword_coverage",
        value=round(coverage, 3),
        comment=f"Found {found}/{len(key_terms)} key terms",
        data_type="NUMERIC"
    )


def response_completeness_evaluator(
    *,
    output: str,
    expected_output: str,
    **kwargs
) -> Evaluation:
    """
    Check if response length is reasonable compared to expected.

    Flags responses that are too short (likely incomplete)
    or excessively verbose.
    """
    output_words = len(output.split())
    expected_words = len(expected_output.split())

    if expected_words == 0:
        return Evaluation(
            name="completeness",
            value=1.0,
            comment="No expected output to compare"
        )

    ratio = output_words / expected_words

    if ratio < 0.2:
        score = 0.0
        comment = f"Very short response ({output_words} vs {expected_words} expected words)"
    elif ratio < 0.4:
        score = 0.5
        comment = f"Short response ({output_words} vs {expected_words} expected words)"
    elif ratio > 4.0:
        score = 0.5
        comment = f"Very verbose ({output_words} vs {expected_words} expected words)"
    else:
        score = 1.0
        comment = f"Appropriate length ({output_words} words)"

    return Evaluation(
        name="completeness",
        value=score,
        comment=comment,
        data_type="NUMERIC"
    )


def answered_evaluator(*, output: str, **kwargs) -> Evaluation:
    """Check if the agent provided a substantive answer vs declining."""
    decline_phrases = [
        "i don't know",
        "i cannot",
        "i can't",
        "unable to",
        "not sure",
        "no information",
        "cannot find",
        "don't have access",
        "not available",
        "i apologize",
    ]

    output_lower = output.lower()
    declined = any(phrase in output_lower for phrase in decline_phrases)

    # Also check for very short responses
    too_short = len(output.split()) < 10

    if declined or too_short:
        return Evaluation(
            name="answered",
            value=False,
            comment="Agent declined or gave minimal response",
            data_type="BOOLEAN"
        )

    return Evaluation(
        name="answered",
        value=True,
        comment="Agent provided substantive answer",
        data_type="BOOLEAN"
    )


# === Run-Level Evaluators ===

def calculate_total_score(*, item_results, **kwargs) -> Evaluation:
    """Calculate aggregate expert score across all questions."""
    scores = [
        eval.value
        for result in item_results
        for eval in result.evaluations
        if eval.name == "expert_score" and eval.value is not None
    ]

    if not scores:
        return Evaluation(
            name="total_score",
            value=None,
            comment="No expert scores available"
        )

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
    """Calculate average expert score per question."""
    scores = [
        eval.value
        for result in item_results
        for eval in result.evaluations
        if eval.name == "expert_score" and eval.value is not None
    ]

    if not scores:
        return Evaluation(
            name="average_score",
            value=None,
            comment="No expert scores available"
        )

    avg = sum(scores) / len(scores)

    # Rating based on 0-3 scale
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


def answer_rate(*, item_results, **kwargs) -> Evaluation:
    """Calculate percentage of questions that received substantive answers."""
    answered_values = [
        eval.value
        for result in item_results
        for eval in result.evaluations
        if eval.name == "answered" and eval.value is not None
    ]

    if not answered_values:
        return Evaluation(
            name="answer_rate",
            value=None,
            comment="No answer data available"
        )

    rate = sum(1 for v in answered_values if v) / len(answered_values)

    return Evaluation(
        name="answer_rate",
        value=round(rate, 2),
        comment=f"{sum(1 for v in answered_values if v)}/{len(answered_values)} questions answered",
        data_type="NUMERIC"
    )


def category_breakdown(*, item_results, **kwargs) -> Evaluation:
    """Calculate scores by category if metadata includes categories."""
    by_category: dict[str, list[float]] = {}

    for result in item_results:
        category = result.dataset_item.metadata.get("category", "Unknown")
        expert_score = next(
            (e.value for e in result.evaluations if e.name == "expert_score" and e.value is not None),
            None
        )
        if expert_score is not None:
            if category not in by_category:
                by_category[category] = []
            by_category[category].append(expert_score)

    if not by_category:
        return Evaluation(
            name="category_breakdown",
            value=None,
            comment="No category data available"
        )

    breakdown = {
        cat: f"{sum(scores)/len(scores):.2f}/3.0 ({len(scores)} questions)"
        for cat, scores in sorted(by_category.items())
    }

    return Evaluation(
        name="category_breakdown",
        value=None,
        comment=json.dumps(breakdown, indent=2),
        data_type="CATEGORICAL"
    )


# === Main ===

def run_experiment(
    dataset_name: str,
    project_id: int,
    experiment_name: str,
    api_base: str = API_BASE_URL,
    api_token: Optional[str] = None,
    max_concurrency: int = 3,
    timeout: float = 180.0,
    skip_llm_judge: bool = False
) -> None:
    """Run the full evaluation experiment."""
    langfuse = get_client()

    try:
        dataset = langfuse.get_dataset(dataset_name)
    except Exception as e:
        print(f"Error: Could not find dataset '{dataset_name}'")
        print(f"  {e}")
        print("\nAvailable datasets:")
        try:
            datasets = langfuse.get_datasets()
            for ds in datasets.data:
                print(f"  - {ds.name}")
        except Exception:
            print("  (Could not list datasets)")
        return

    items = list(dataset.items)
    print(f"Running experiment '{experiment_name}'")
    print(f"  Dataset: {dataset_name} ({len(items)} items)")
    print(f"  Project ID: {project_id}")
    print(f"  API Base: {api_base}")
    print(f"  Concurrency: {max_concurrency}")
    print()

    # Build evaluator list
    evaluators = [
        keyword_coverage_evaluator,
        response_completeness_evaluator,
        answered_evaluator,
    ]

    if not skip_llm_judge:
        evaluators.insert(0, llm_judge_evaluator)
    else:
        print("  (Skipping LLM judge evaluator)")

    result = dataset.run_experiment(
        name=experiment_name,
        description=f"Evaluation against CoreStory project {project_id}",
        task=create_task(project_id, api_base, api_token, timeout),
        evaluators=evaluators,
        run_evaluators=[
            calculate_total_score,
            calculate_average_score,
            answer_rate,
            category_breakdown,
        ],
        max_concurrency=max_concurrency,
        metadata={
            "project_id": project_id,
            "api_base": api_base,
        }
    )

    print("\n" + "=" * 70)
    print("EXPERIMENT RESULTS")
    print("=" * 70)
    print(result.format())


def main():
    parser = argparse.ArgumentParser(
        description="Run evaluation experiment against CoreStory chat agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    parser.add_argument(
        "--dataset",
        required=True,
        help="Langfuse dataset name"
    )
    parser.add_argument(
        "--project-id",
        type=int,
        required=True,
        help="CoreStory project ID"
    )
    parser.add_argument(
        "--name",
        required=True,
        help="Experiment name (e.g., 'Baseline v1.0')"
    )
    parser.add_argument(
        "--api-token",
        default=API_TOKEN,
        help="API authentication token (or set CORESTORY_API_TOKEN)"
    )
    parser.add_argument(
        "--api-base",
        default=API_BASE_URL,
        help=f"API base URL (default: {API_BASE_URL})"
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=3,
        help="Max concurrent requests (default: 3)"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="Request timeout in seconds (default: 180)"
    )
    parser.add_argument(
        "--skip-llm-judge",
        action="store_true",
        help="Skip LLM judge evaluator (faster, no OpenAI cost)"
    )
    parser.add_argument(
        "--list-datasets",
        action="store_true",
        help="List available datasets and exit"
    )

    args = parser.parse_args()

    if args.list_datasets:
        langfuse = get_client()
        print("Available datasets:")
        try:
            datasets = langfuse.get_datasets()
            for ds in datasets.data:
                print(f"  - {ds.name}: {ds.description or '(no description)'}")
        except Exception as e:
            print(f"Error listing datasets: {e}")
        return

    run_experiment(
        dataset_name=args.dataset,
        project_id=args.project_id,
        experiment_name=args.name,
        api_base=args.api_base,
        api_token=args.api_token,
        max_concurrency=args.concurrency,
        timeout=args.timeout,
        skip_llm_judge=args.skip_llm_judge
    )


if __name__ == "__main__":
    main()
