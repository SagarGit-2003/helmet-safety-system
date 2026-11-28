import glob
import json
from cv_engine.detector import HelmetDetectorService

def run_batch_test():
    detector = HelmetDetectorService()
    test_images = glob.glob('helmet_dataset/test/images/*.jpg')[10:16]

    print(f"\n--- RUNNING BATCH TEST ON {len(test_images)} IMAGES ---\n")

    for img_path in test_images:
        res = detector.detect_violations(img_path)
        print(f"Image: {img_path}")
        print(f"Violations Detected: {res['has_violation']}")
        print(f"Extracted Plate:     {res['detected_plate_number']}")
        print("-" * 50)

if __name__ == "__main__":
    run_batch_test()