import streamlit as st
import requests
import pandas as pd
from io import BytesIO
from datetime import datetime

# ------------------------------
# FETCH EXISTING POSTMAN COLLECTION
# ------------------------------
def fetch_existing_collection(api_key, collection_id):
    url = f"https://api.getpostman.com/collections/{collection_id}"

    headers = {
        "X-Api-Key": api_key
    }

    response = requests.get(url, headers=headers)

    if response.status_code != 200:
        raise Exception(f"Unable to fetch collection: {response.text}")

    return response.json()["collection"]


# ------------------------------
# SAFE SCRIPT UPDATE LOGIC
# ------------------------------
def update_only_script_section(api_key, collection_id, script_type):
    collection = fetch_existing_collection(api_key, collection_id)

    updated_apis = []

    def update_items(items):
        for item in items:

            # Recursive folder support
            if "item" in item:
                update_items(item["item"])

            # Update only API requests
            if "request" in item:
                api_name = item.get("name", "Unnamed API")

                existing_events = item.get("event", [])

                # Keep non-script events safe
                filtered_events = [
                    e for e in existing_events
                    if e.get("listen") not in ["prerequest", "test"]
                ]

                # Pre-request script
                if script_type in ["Pre Request", "Both"]:
                    filtered_events.append({
                        "listen": "prerequest",
                        "script": {
                            "type": "text/javascript",
                            "exec": [
                                f'// Pre-request script for {api_name}',
                                'pm.environment.set("requestId", Date.now());',
                                'pm.environment.set("timestamp", new Date().toISOString());'
                            ]
                        }
                    })

                # Post-response script
                if script_type in ["Post Response", "Both"]:
                    filtered_events.append({
                        "listen": "test",
                        "script": {
                            "type": "text/javascript",
                            "exec": [
                                f'pm.test("{api_name} status code is 200", function () {{',
                                '    pm.response.to.have.status(200);',
                                '});',
                                '',
                                'pm.test("Response time less than 2 sec", function () {',
                                '    pm.expect(pm.response.responseTime).to.be.below(2000);',
                                '});'
                            ]
                        }
                    })

                item["event"] = filtered_events
                updated_apis.append(api_name)

    update_items(collection["item"])

    url = f"https://api.getpostman.com/collections/{collection_id}"

    headers = {
        "X-Api-Key": api_key,
        "Content-Type": "application/json"
    }

    payload = {
        "collection": collection
    }

    response = requests.put(url, headers=headers, json=payload)

    return response.status_code, response.json(), updated_apis


# ------------------------------
# EXCEL REPORT GENERATOR
# ------------------------------
def create_update_report(collection_id, script_type, updated_apis, status):
    report_df = pd.DataFrame({
        "Collection ID": [collection_id] * len(updated_apis),
        "API Name": updated_apis,
        "Script Type": [script_type] * len(updated_apis),
        "Status": [status] * len(updated_apis),
        "Updated At": [datetime.now().strftime("%Y-%m-%d %H:%M:%S")] * len(updated_apis)
    })

    output = BytesIO()

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        report_df.to_excel(writer, sheet_name="Update Report", index=False)

    output.seek(0)
    return output


# ------------------------------
# STREAMLIT UI
# ------------------------------
st.set_page_config(page_title="Postman Safe Script Updater", layout="wide")

st.title("Postman Safe Script Updater")

api_key = st.text_input("Enter Postman API Key", type="password")
collection_id = st.text_input("Enter Collection ID")

script_type = st.selectbox(
    "Select Script Type",
    ["Pre Request", "Post Response", "Both"]
)

if st.button("Safely Update Scripts in Postman"):
    try:
        if not api_key or not collection_id:
            st.error("Please enter API Key and Collection ID")

        else:
            with st.spinner("Updating scripts safely in Postman..."):
                status_code, result, updated_apis = update_only_script_section(
                    api_key,
                    collection_id,
                    script_type
                )

            if status_code == 200:
                st.success("Scripts updated successfully in Postman")

                st.subheader("Updated APIs")
                st.write(updated_apis)

                report_file = create_update_report(
                    collection_id,
                    script_type,
                    updated_apis,
                    "SUCCESS"
                )

                st.download_button(
                    label="Download Update Report",
                    data=report_file,
                    file_name="Postman_Update_Report.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )

            else:
                st.error(f"Failed: {result}")

    except Exception as e:
        st.error(f"Error: {str(e)}")