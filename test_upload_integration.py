import sys

import httpx

auth_base_url = "http://auth-service:8000"
ar_base_url = "http://ar-service:8001/api/v1"


def main():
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

        admin_headers = {"Authorization": f"Bearer {access_token}"}

        # Verify /auth/me works for admin
        me_r = client.get(f"{auth_base_url}/auth/me", headers=admin_headers)
        print(f"Admin user profile: {me_r.json()}")

        # Create unique finance manager and associate for the test run
        import time

        timestamp = int(time.time())

        manager_email = f"manager_{timestamp}@paisavasool.com"
        print(f"Creating finance manager user: {manager_email}")
        create_manager_payload = {
            "first_name": "Test",
            "last_name": "Manager",
            "email": manager_email,
            "password": "ChangeMe123!",
            "role": "FINANCE_MANAGER",
            "manager_id": None,
        }
        create_manager_r = client.post(
            f"{auth_base_url}/users", json=create_manager_payload, headers=admin_headers
        )
        if create_manager_r.status_code not in (200, 201):
            print(
                f"Failed to create manager user! Status: {create_manager_r.status_code}, Response: {create_manager_r.text}"
            )
            sys.exit(1)
        manager = create_manager_r.json()

        associate_email = f"associate_{timestamp}@paisavasool.com"
        print(f"Creating finance associate user: {associate_email}")
        create_associate_payload = {
            "first_name": "Test",
            "last_name": "Associate",
            "email": associate_email,
            "password": "ChangeMe123!",
            "role": "FINANCE_ASSOCIATE",
            "manager_id": manager["id"],
        }
        create_associate_r = client.post(
            f"{auth_base_url}/users",
            json=create_associate_payload,
            headers=admin_headers,
        )
        if create_associate_r.status_code not in (200, 201):
            print(
                f"Failed to create associate user! Status: {create_associate_r.status_code}, Response: {create_associate_r.text}"
            )
            sys.exit(1)

        # Log in as the Finance Associate
        associate_login_data = {"email": associate_email, "password": "ChangeMe123!"}
        print(f"Logging in as Finance Associate: {associate_email}")
        assoc_r = client.post(login_url, json=associate_login_data)
        if assoc_r.status_code != 200:
            print(
                f"Associate login failed! Status: {assoc_r.status_code}, Response: {assoc_r.text}"
            )
            sys.exit(1)

        assoc_access_token = assoc_r.cookies.get("access_token")
        if not assoc_access_token:
            print("access_token cookie not found in associate response cookies!")
            sys.exit(1)

        headers = {"Authorization": f"Bearer {assoc_access_token}"}

        # Verify associate profile works
        me_assoc_r = client.get(f"{auth_base_url}/auth/me", headers=headers)
        print(f"Finance Associate user profile: {me_assoc_r.json()}")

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
