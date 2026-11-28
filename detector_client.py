import os
import requests

API_URL = "http://127.0.0.1:8000/api/report-offence/"

def report_helmet_violation(plate_number: str, image_path: str):
    """
    Simulates an Edge AI camera detecting a rider without a helmet,
    cropping the plate/vehicle image, and posting it to the Django API.
    """
    if not os.path.exists(image_path):
        print(f"Error: Sample image file '{image_path}' not found.")
        return

    payload = {'plate_number': plate_number}
    
    with open(image_path, 'rb') as img_file:
        files = {'proof_image': img_file}
        print(f"Sending violation report for vehicle [{plate_number}] to Django API...")
        
        try:
            response = requests.post(API_URL, data=payload, files=files)
            
            if response.status_code == 201:
                print("\n Violation Logged Successfully!")
                print("API Response Payload:", response.json())
            else:
                print(f"\n Error ({response.status_code}):", response.text)
                
        except requests.exceptions.ConnectionError:
            print("\n Error: Could not connect to Django server. Ensure 'python manage.py runserver' is active.")

if __name__ == "__main__":
    # Test simulation parameters
    TEST_PLATE = "MH12AB1234"
    TEST_IMAGE = "sample_image.jpg"  # Ensure a file named sample.jpg exists in the same folder

    report_helmet_violation(TEST_PLATE, TEST_IMAGE)