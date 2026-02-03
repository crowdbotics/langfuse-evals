#!/usr/bin/env python3
"""
Load a Q&A evaluation dataset into Langfuse.

Usage:
    python scripts/eval/load_dataset.py dataset.json
    python scripts/eval/load_dataset.py --from-markdown questions.md --name "my-qa-dataset"

Dataset JSON format:
{
    "name": "my-codebase-qa",
    "description": "Q&A dataset for evaluating codebase understanding",
    "metadata": {"source": "questions.md"},
    "items": [
        {
            "input": "What is the main entry point?",
            "expected_output": "The main entry point is main.py...",
            "metadata": {"category": "Basic", "question_id": 1}
        }
    ]
}
"""
import argparse
import json
import re
import sys
from pathlib import Path

from langfuse import get_client


def parse_markdown_qa(filepath: str) -> list[dict]:
    """
    Parse Q&A pairs from markdown format.

    Expected format:
        ### Question N: Title
        **Question:** The actual question?

        **Ground Truth Answer:** The expected answer...

        ---
    """
    with open(filepath) as f:
        content = f.read()

    # Pattern for markdown Q&A sections
    pattern = r'### Question (\d+)[:\s]*(.*?)\n\*\*Question:\*\* (.*?)\n\n\*\*Ground Truth Answer:\*\* (.*?)(?=\n---|\n### Question|\Z)'

    items = []
    for match in re.finditer(pattern, content, re.DOTALL):
        question_num, title, question, answer = match.groups()
        items.append({
            "input": question.strip(),
            "expected_output": answer.strip(),
            "metadata": {
                "question_id": int(question_num),
                "title": title.strip() if title.strip() else None,
                "max_points": 3
            }
        })

    if not items:
        # Try alternate format without "Question:" prefix
        alt_pattern = r'### (?:Question\s+)?(\d+)[.:\s]*(.*?)\n+(.*?)\n\n\*\*(?:Ground Truth |Expected )?Answer:\*\* (.*?)(?=\n---|\n### |\Z)'
        for match in re.finditer(alt_pattern, content, re.DOTALL):
            question_num, title, question, answer = match.groups()
            items.append({
                "input": question.strip(),
                "expected_output": answer.strip(),
                "metadata": {
                    "question_id": int(question_num),
                    "title": title.strip() if title.strip() else None,
                    "max_points": 3
                }
            })

    return items


def load_dataset_from_json(filepath: str) -> dict:
    """Load dataset from JSON file."""
    with open(filepath) as f:
        return json.load(f)


def load_dataset_to_langfuse(data: dict, overwrite: bool = False) -> None:
    """Load dataset into Langfuse."""
    langfuse = get_client()

    dataset_name = data["name"]

    # Check if dataset exists
    try:
        existing = langfuse.get_dataset(dataset_name)
        if existing and not overwrite:
            print(f"Dataset '{dataset_name}' already exists. Use --overwrite to replace.")
            sys.exit(1)
        elif existing and overwrite:
            print(f"Overwriting existing dataset '{dataset_name}'...")
            # Note: Langfuse doesn't have delete, items will be added
    except Exception:
        pass  # Dataset doesn't exist, continue

    # Create the dataset
    langfuse.create_dataset(
        name=dataset_name,
        description=data.get("description", ""),
        metadata=data.get("metadata", {})
    )

    # Add items
    for i, item in enumerate(data["items"], 1):
        langfuse.create_dataset_item(
            dataset_name=dataset_name,
            input=item["input"],
            expected_output=item["expected_output"],
            metadata=item.get("metadata", {})
        )
        print(f"  Added item {i}/{len(data['items'])}: {item['input'][:50]}...")

    langfuse.flush()
    print(f"\nLoaded {len(data['items'])} items into dataset '{dataset_name}'")


def main():
    parser = argparse.ArgumentParser(
        description="Load Q&A evaluation dataset into Langfuse",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    parser.add_argument(
        "file",
        nargs="?",
        help="JSON dataset file to load"
    )
    parser.add_argument(
        "--from-markdown",
        metavar="FILE",
        help="Parse Q&A from markdown file instead of JSON"
    )
    parser.add_argument(
        "--name",
        help="Dataset name (required with --from-markdown)"
    )
    parser.add_argument(
        "--description",
        default="",
        help="Dataset description"
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite if dataset exists"
    )
    parser.add_argument(
        "--output-json",
        metavar="FILE",
        help="Save parsed dataset to JSON file (useful with --from-markdown)"
    )

    args = parser.parse_args()

    if args.from_markdown:
        if not args.name:
            parser.error("--name is required when using --from-markdown")

        print(f"Parsing Q&A from markdown: {args.from_markdown}")
        items = parse_markdown_qa(args.from_markdown)

        if not items:
            print("No Q&A pairs found in markdown file.")
            print("Expected format:")
            print("  ### Question 1: Title")
            print("  **Question:** Your question here?")
            print("")
            print("  **Ground Truth Answer:** Expected answer...")
            print("  ---")
            sys.exit(1)

        print(f"Found {len(items)} Q&A pairs")

        data = {
            "name": args.name,
            "description": args.description or f"Q&A dataset from {Path(args.from_markdown).name}",
            "metadata": {"source": args.from_markdown},
            "items": items
        }

        if args.output_json:
            with open(args.output_json, "w") as f:
                json.dump(data, f, indent=2)
            print(f"Saved dataset to {args.output_json}")

    elif args.file:
        print(f"Loading dataset from: {args.file}")
        data = load_dataset_from_json(args.file)
    else:
        parser.error("Either a JSON file or --from-markdown is required")

    load_dataset_to_langfuse(data, overwrite=args.overwrite)


if __name__ == "__main__":
    main()
