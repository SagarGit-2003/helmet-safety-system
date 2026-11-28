import os
import glob
import json
from cv_engine.detector import HelmetDetectorService

def find_sample_image():
    """Searches for the first valid image in the helmet_dataset directory."""
    patterns = [
        'helmet_dataset/test/images/*.jpg',
        'helmet_dataset/test/images/*.png',
        'helmet_dataset/test/*.jpg',
        'helmet_dataset/test/*.png',
        'helmet_dataset/valid/images/*.jpg'
    ]
    for pattern in patterns:
        matches = glob.glob(pattern)
        if matches:
            return matches[0]
    return None

def run_test():
    # 1. Dynamically locate an existing test image
    test_image_path = find_sample_image()
    
    if not test_image_path:
        print("[ERROR] No sample images found inside helmet_dataset/test/ or helmet_dataset/valid/")
        return

    print(f"[TEST] Found sample image: {test_image_path}")

    # 2. Initialize detector engine
    detector = HelmetDetectorService()

    # 3. Run detection pipeline
    result = detector.detect_violations(test_image_path, conf_threshold=0.45)

    # 4. Output results
    print("\n--- DETECTION RESULTS ---")
    print(json.dumps(result, indent=4))

if __name__ == "__main__":
    run_test()