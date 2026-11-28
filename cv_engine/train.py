import os
import shutil
import torch
from ultralytics import YOLO

def main():
    print(f"CUDA Available: {torch.cuda.is_available()}")
    if torch.cuda.is_available():
        print(f"Training on GPU: {torch.cuda.get_device_name(0)}")

    # Resolve paths relative to project root
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dataset_yaml = os.path.join(base_dir, 'helmet_dataset', 'data.yaml')
    cv_engine_dir = os.path.dirname(os.path.abspath(__file__))

    # Load YOLOv8 base model
    model = YOLO('yolov8n.pt')

    # Train model using RTX 3050 GPU
    results = model.train(
        data=dataset_yaml,
        epochs=50,
        imgsz=640,
        batch=16,
        workers=4,
        device=0,
        half=True,  # FP16 acceleration for RTX series
        project=os.path.join(cv_engine_dir, 'runs'),
        name='helmet_plate'
    )

    # Copy best weights directly into cv_engine/best.pt
    generated_best = os.path.join(cv_engine_dir, 'runs', 'helmet_plate', 'weights', 'best.pt')
    target_best = os.path.join(cv_engine_dir, 'best.pt')

    if os.path.exists(generated_best):
        shutil.copy(generated_best, target_best)
        print(f"\n[SUCCESS] Model training complete!")
        print(f"[MODEL READY] Trained weights saved to: {target_best}")

if __name__ == '__main__':
    main()