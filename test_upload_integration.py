import sys
import time

import httpx

auth_base_url = "http://auth-service:8000"
ar_base_url = "http://ar-service:8001/api/v1"


def main() -> None:
    print("Starting Integration Test Script...")

    # 1. Login
    login_url = f"{auth_base_url}/auth/login"
    login_data = {"email": "admin@paisavasool.com", "password": "ChangeMe123!"}

    print(f"Logging in to: {login_url}")
    with httpx.Client() as client:
        r = client.post(login_url, json=login_data)
        if r.status_code != 200:
            print(f"Login failed! Status: {r.status_code}, Response: {r.text}")
            sys.exit(1)

        print("Login succeeded!")
        access_token = r.cookies.get("access_token")
        if not access_token:
            # Try parsing from response if not in cookies directly
            print(
                "access_token cookie not found in response cookies! Trying headers or payload."
            )
            print(f"Cookies: {r.cookies.items()}")
            sys.exit(1)

        headers = {"Authorization": f"Bearer {access_token}"}

        # Verify /auth/me works
        me_r = client.get(f"{auth_base_url}/auth/me", headers=headers)
        print(f"Current user profile: {me_r.json()}")

        # 2. Upload Single PDF
        pdf_path = "/app/test_invoice.pdf"
        print(f"Uploading PDF: {pdf_path}")
        with open(pdf_path, "rb") as f:
            files = {"file": ("test_invoice.pdf", f, "application/pdf")}
            upload_r = client.post(
                f"{ar_base_url}/invoice-upload/pdf", files=files, headers=headers
            )

        if upload_r.status_code != 200:
            print(
                f"PDF Upload failed! Status: {upload_r.status_code}, Response: {upload_r.text}"
            )
            sys.exit(1)

        upload_data = upload_r.json()
        print(f"PDF Upload response: {upload_data}")
        batch_id = upload_data["batch_id"]

        # 3. Poll batch status
        status_url = f"{ar_base_url}/invoice-upload/batches/{batch_id}/status"
        print(f"Polling status for batch {batch_id} at {status_url}...")
        for i in range(15):
            status_r = client.get(status_url, headers=headers)
            if status_r.status_code != 200:
                print(f"Status poll failed! Status: {status_r.status_code}")
                break
            batch = status_r.json()
            print(
                f"Poll {i + 1}: status = {batch['status']}, processed = {batch['processed_files']}/{batch['total_files']}, succeeded = {batch['success_count']}, failed = {batch['failed_count']}"
            )
            if batch["status"] in ["COMPLETED", "PARTIAL_SUCCESS", "FAILED"]:
                break
            time.sleep(2)

        # 4. Fetch batch invoices
        invoices_url = f"{ar_base_url}/invoice-upload/batches/{batch_id}/invoices"
        invoices_r = client.get(invoices_url, headers=headers)
        print(f"Batch Invoices response: {invoices_r.json()}")

        # 5. Upload ZIP
        zip_path = "/app/test_bulk.zip"
        print(f"Uploading ZIP: {zip_path}")
        with open(zip_path, "rb") as f:
            files = {"file": ("test_bulk.zip", f, "application/zip")}
            upload_zip_r = client.post(
                f"{ar_base_url}/invoice-upload/zip", files=files, headers=headers
            )

        if upload_zip_r.status_code != 200:
            print(
                f"ZIP Upload failed! Status: {upload_zip_r.status_code}, Response: {upload_zip_r.text}"
            )
            sys.exit(1)

        upload_zip_data = upload_zip_r.json()
        print(f"ZIP Upload response: {upload_zip_data}")
        batch_id_zip = upload_zip_data["batch_id"]

        # 6. Poll batch status for ZIP
        status_url_zip = f"{ar_base_url}/invoice-upload/batches/{batch_id_zip}/status"
        print(f"Polling status for batch {batch_id_zip}...")
        for i in range(15):
            status_r = client.get(status_url_zip, headers=headers)
            if status_r.status_code != 200:
                print(f"Status poll failed! Status: {status_r.status_code}")
                break
            batch = status_r.json()
            print(
                f"Poll {i + 1}: status = {batch['status']}, processed = {batch['processed_files']}/{batch['total_files']}, succeeded = {batch['success_count']}, failed = {batch['failed_count']}"
            )
            if batch["status"] in ["COMPLETED", "PARTIAL_SUCCESS", "FAILED"]:
                break
            time.sleep(2)

        # 7. Fetch batch invoices for ZIP
        invoices_url_zip = (
            f"{ar_base_url}/invoice-upload/batches/{batch_id_zip}/invoices"
        )
        invoices_r_zip = client.get(invoices_url_zip, headers=headers)
        print(f"Batch Invoices response for ZIP: {invoices_r_zip.json()}")


if __name__ == "__main__":
    main()
