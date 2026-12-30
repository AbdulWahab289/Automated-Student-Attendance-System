"""Rebuild the face model from dataset_sface. The web app does this itself after registration."""
from collections import Counter

from face_engine import get_engine

if __name__ == "__main__":
    labels = get_engine().train()
    for student, count in sorted(Counter(labels).items()):
        print(f"{student}: {count} photos")
    print(f"Model saved: {len(labels)} photos, {len(set(labels))} students.")
