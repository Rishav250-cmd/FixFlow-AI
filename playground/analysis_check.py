"""Check the Complaint Analysis agent on 30 sample complaints with the real Gemini model.

Run from the repository root:
    python -m playground.analysis_check
    python -m playground.analysis_check 1 15     # only samples 1 to 15

The free Gemini API allows only a few requests per day for some models, so use the second
form to split the check over two days, or set GEMINI_MODEL to a model with a higher limit.
All 30 take about three minutes.
It uses the Gemini API key from .env. It does not need a server or a database.
"""

import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

from backend.agents.analysis import MIN_CONFIDENCE, classify
from backend.agents.llm import gemini_model


SAMPLES = Path(__file__).resolve().parents[1] / "data" / "evaluation" / "analysis_samples.json"
TARGET = 25
SECONDS_APART = 5  # the free API also limits requests per minute


async def main():
    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
    if len(sys.argv) == 3:
        samples = samples[int(sys.argv[1]) - 1:int(sys.argv[2])]
    model = gemini_model()

    async def check(position, sample):
        await asyncio.sleep(position * SECONDS_APART)
        try:
            return await classify({"description": sample["description"]}, model)
        except Exception as error:  # one failed call must not hide the other answers
            return error

    answers = await asyncio.gather(*(check(*item) for item in enumerate(samples)))
    right, total = Counter(), Counter()
    emergencies_right = unsure = unanswered = 0
    for sample, answer in zip(samples, answers):
        total[sample["language"]] += 1
        if answer is None or isinstance(answer, Exception):
            unanswered += 1
            print(f"{sample['sample_id']} NO ANSWER: {type(answer).__name__} {str(answer)[:150]}")
            continue
        category_ok = answer.category == sample["category"]
        emergency_ok = answer.is_emergency == sample["is_emergency"]
        right[sample["language"]] += category_ok
        emergencies_right += emergency_ok
        unsure += answer.confidence < MIN_CONFIDENCE
        print(f"{sample['sample_id']} {'ok   ' if category_ok and emergency_ok else 'WRONG'} "
              f"{answer.category}, {answer.severity}, emergency={answer.is_emergency}, "
              f"{answer.confidence:.2f}: {answer.summary}")
        if not category_ok or not emergency_ok:
            print(f"    expected {sample['category']}, emergency={sample['is_emergency']}: {sample['description']}")

    print(f"\nModel: {model.model}")
    print(f"Category correct: {right.total()} of {len(samples)} (target: {TARGET} of 30)")
    for language in total:
        print(f"  {language}: {right[language]} of {total[language]}")
    print(f"Emergency flag correct: {emergencies_right} of {len(samples)}")
    print(f"Sent to admin review for low confidence: {unsure}")
    print(f"No answer: {unanswered}")


if __name__ == "__main__":
    asyncio.run(main())
