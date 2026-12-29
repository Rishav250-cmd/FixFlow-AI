
import json
from pathlib import Path

# Find the evaluation dataset
BASE_DIR = Path(__file__).resolve().parent
TEST_FILE = BASE_DIR / "test_complaints.json"


def predict_category(description):
    text = description.lower()

    if any(word in text for word in ["water", "tap", "pipe", "drain", "flush", "shower"]):
        return "Plumbing"

    elif any(word in text for word in ["light", "fan", "electricity", "socket", "switchboard", "short circuit"]):
        return "Electrical"

    elif any(word in text for word in ["wifi", "internet", "network", "computer", "portal"]):
        return "Network and IT"

    elif any(word in text for word in ["clean", "garbage", "swept", "dirty", "smell", "bins"]):
        return "Housekeeping"

    elif any(word in text for word in ["wall", "floor", "tiles", "staircase", "railing", "window", "hinge"]):
        return "Civil"

    return "Unknown"


def evaluate():
    with open(TEST_FILE, "r", encoding="utf-8") as file:
        complaints = json.load(file)

    correct = 0

    for complaint in complaints:
        predicted = predict_category(complaint["description"])
        expected = complaint["expected_category"]

        if predicted == expected:
            correct += 1

        print(f"Complaint {complaint['id']}:")
        print(f"Expected: {expected}")
        print(f"Predicted: {predicted}")
        print("-" * 40)

    total = len(complaints)
    accuracy = (correct / total) * 100

    print(f"\nCorrect predictions: {correct}/{total}")
    print(f"Accuracy: {accuracy:.2f}%")

    if correct >= 25:
        print("Target achieved!")
    else:
        print("Target not achieved yet.")


if __name__ == "__main__":
    evaluate()
